"""Real PostgreSQL, real B validators and source replay; synthetic model decisions only."""

import io
import json
import math
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import psycopg
import pytest
from psycopg.pq import TransactionStatus

from bizdar.contracts.acquisition import BusinessEvidence, EvidenceArtifact
from bizdar.evidence.extract import extract_capture
from bizdar.evidence.packets import build_packet
from bizdar.features.assess import assess_service
from bizdar.models.decisions import DecisionAnswer, DecisionResponse
from bizdar.platform import ranks
from bizdar.platform.artifacts import ArtifactStore
from bizdar.platform.jobs import InputConflictError, JobQueue, StaleLeaseError
from bizdar.ranking.provisional import RankCandidate, rank_provisional

pytestmark = pytest.mark.integration


class SyntheticBackend:
    """Scripted boundary fixture. Not model-quality or customer evidence."""

    def decide(self, request):
        selected = {
            "support": "supported",
            "severity": "3",
            "intent": "explicit_request",
            "evidence": "obs_0",
        }
        answers = {}
        for key, question in request.questions.items():
            options = question.option_keys()
            probabilities = {
                k: 0.99 if k == selected[key] else 0.01 / (len(options) - 1) for k in options
            }
            answers[key] = DecisionAnswer(
                probabilities=probabilities,
                selected=selected[key],
                temperature_scaled_logits=[math.log(p) for p in probabilities.values()],
            )
        return DecisionResponse(
            answers=answers, input_tokens=100, latency_ms=1, device="cpu", dtype="float32"
        )


def saved(store, value):
    # Raw decision logits are ordered alongside their probability map; preserve B's serialization.
    body = json.dumps(value, separators=(",", ":"), ensure_ascii=False).encode()
    return store.put(io.BytesIO(body), max_bytes=8 * 1024 * 1024).ref


@pytest.fixture
def cohort(database, tmp_path, request):
    with database.connect() as conn, ArtifactStore(tmp_path / "artifacts") as store:
        campaign = uuid4()
        settings = getattr(request, "param", {})
        cutoff = datetime.now(UTC) - timedelta(seconds=5, days=settings.get("cutoff_days", 0))
        conn.execute("INSERT INTO campaigns(id,name) VALUES (%s,'Synthetic campaign')", (campaign,))
        assessments = []
        for _ in range(3):
            business_id, opportunity_id = uuid4(), uuid4()
            body = (
                b"Synthetic owner: our website form is broken "
                b"and we want to hire a repair provider."
            )
            artifact = store.put(io.BytesIO(body), max_bytes=len(body))
            capture = EvidenceArtifact(
                artifact_id=uuid4(),
                sha256=artifact.sha256,
                path=artifact.path,
                source_url="https://example.org/contact",
                mime_type="text/plain",
                byte_count=len(body),
                captured_at=cutoff - timedelta(minutes=1, microseconds=_),
            )
            business = BusinessEvidence(
                schema_version="1.0",
                business_id=business_id,
                canonical_name="Synthetic Business",
                country="US",
                identity_state="verified",
                official_url="https://example.org",
                identity_evidence_refs=[uuid4(), uuid4()],
                artifacts=[capture],
                missing_fields=[],
            )
            document = extract_capture(business_id, capture, body).document
            packet = build_packet(
                business,
                [document],
                language="en",
                cutoff_at=cutoff,
                max_age_days=settings.get("max_age_days", 30),
            )
            assessment = assess_service(
                packet,
                service="website_repair",
                opportunity_id=opportunity_id,
                backend=SyntheticBackend(),
            )
            assert assessment.outcome == "supported"
            conn.execute(
                "INSERT INTO businesses(id,canonical_name,country) VALUES (%s,%s,%s)",
                (business_id, business.canonical_name, business.country),
            )
            conn.execute(
                "INSERT INTO opportunities(id,business_id,service) VALUES (%s,%s,%s)",
                (opportunity_id, business_id, "website_repair"),
            )
            conn.execute(
                "INSERT INTO evidence_artifacts(id,sha256,path,source_url,mime_type,"
                "byte_count,captured_at) VALUES (%s,%s,%s,%s,%s,%s,%s)",
                (
                    capture.artifact_id,
                    capture.sha256,
                    capture.path,
                    str(capture.source_url),
                    capture.mime_type,
                    capture.byte_count,
                    capture.captured_at,
                ),
            )
            assessments.append(assessment)
        yield conn, store, campaign, cutoff, assessments


def queued(cohort, *, assessments=None, cutoff=None, campaign=None, mode="need", alter=None):
    conn, store, campaign_id, original_cutoff, original = cohort
    assessments = original if assessments is None else assessments
    snapshot = rank_provisional(
        [
            RankCandidate(assessment=a, research_allowed=True, contact_eligible=True)
            for a in assessments
        ],
        run_id=uuid4(),
        campaign_id=campaign or campaign_id,
        cutoff_at=cutoff or original_cutoff,
        mode=mode,
    )
    if alter:
        alter(snapshot)
    refs = [saved(store, a.model_dump(mode="json")) for a in assessments]
    ranks.enqueue_rank_publication(conn, store, snapshot, refs, recipe_sha256="a" * 64)
    claim = JobQueue(conn).claim("rank-test", job_types=["rank_refresh"])
    return snapshot, claim


def test_atomic_publication_completion_and_stable_pages_across_head_changes(cohort):
    conn, store, campaign, cutoff, assessments = cohort
    snapshot, claim = queued(cohort)
    assert ranks.publish_rank(conn, claim, store) == snapshot.run_id
    assert conn.info.transaction_status == TransactionStatus.IDLE
    assert ranks.current_rank_id(conn, campaign) == snapshot.run_id
    job = conn.execute("SELECT status,result_ref FROM jobs WHERE id=%s", (claim.job_id,)).fetchone()
    assert job == {"status": "succeeded", "result_ref": "record:" + str(snapshot.run_id)}
    first = ranks.rank_page(conn, snapshot.run_id, limit=2)
    assert [e["rank_position"] for e in first["entries"]] == [1, 2]
    assert first["next_after"] == 2
    newer, new_claim = queued(
        cohort, cutoff=cutoff + timedelta(seconds=1), assessments=assessments[:1]
    )
    ranks.publish_rank(conn, new_claim, store)
    assert ranks.current_rank_id(conn, campaign) == newer.run_id
    second = ranks.rank_page(conn, snapshot.run_id, after=first["next_after"], limit=2)
    assert [e["rank_position"] for e in second["entries"]] == [3]
    assert second["next_after"] is None
    assert second["eligibility_recheck_required"] is True
    assert conn.execute("SELECT count(*) AS n FROM predictions").fetchone()["n"] == 3
    with pytest.raises(StaleLeaseError):
        ranks.publish_rank(conn, claim, store)


def test_dead_or_reclaimed_worker_cannot_publish_any_domain_rows(cohort):
    conn, store, campaign, *_ = cohort
    snapshot, claim = queued(cohort)
    conn.execute("UPDATE jobs SET lease_until=clock_timestamp()-interval '1 second'")
    with pytest.raises(StaleLeaseError):
        ranks.publish_rank(conn, claim, store)
    queue = JobQueue(conn)
    assert queue.reap_expired() == 1
    fresh = queue.claim("replacement", job_types=["rank_refresh"])
    with pytest.raises(StaleLeaseError):
        ranks.publish_rank(conn, claim, store)
    assert conn.execute("SELECT count(*) AS n FROM predictions").fetchone()["n"] == 0
    assert ranks.current_rank_id(conn, campaign) is None
    ranks.publish_rank(conn, fresh, store)
    assert ranks.current_rank_id(conn, campaign) == snapshot.run_id


def test_partial_entry_failure_rolls_back_results_head_and_job(cohort, monkeypatch):
    conn, store, campaign, cutoff, _ = cohort
    previous, previous_claim = queued(cohort, assessments=cohort[4][:1])
    ranks.publish_rank(conn, previous_claim, store)
    snapshot, claim = queued(cohort, cutoff=cutoff + timedelta(seconds=1))
    original = ranks.validate_rank_snapshot

    def broken(snapshot, *args, **kwargs):
        original(snapshot, *args, **kwargs)
        snapshot.entries[1].rank_position = 1  # Simulated producer bug after validation.
        return snapshot

    monkeypatch.setattr(ranks, "validate_rank_snapshot", broken)
    with pytest.raises(psycopg.errors.UniqueViolation):
        ranks.publish_rank(conn, claim, store)
    assert ranks.current_rank_id(conn, campaign) == previous.run_id
    assert conn.execute("SELECT count(*) AS n FROM ranking_runs").fetchone()["n"] == 1
    assert conn.execute("SELECT count(*) AS n FROM predictions").fetchone()["n"] == 1
    assert (
        conn.execute("SELECT status FROM jobs WHERE id=%s", (claim.job_id,)).fetchone()["status"]
        == "running"
    )


def test_cutoff_regression_and_wrong_ownership_preserve_current_run(cohort):
    conn, store, campaign, cutoff, _ = cohort
    latest, claim = queued(cohort, cutoff=cutoff + timedelta(seconds=2))
    ranks.publish_rank(conn, claim, store)
    _, old = queued(cohort)
    with pytest.raises(ValueError, match="cutoff/input invalid"):
        ranks.publish_rank(conn, old, store)
    assert ranks.current_rank_id(conn, campaign) == latest.run_id
    JobQueue(conn).fail(
        old.job_id, old.lease_token, kind="test", retryable=False, available_at=datetime.now(UTC)
    )
    _, invalid = queued(
        cohort,
        cutoff=cutoff + timedelta(seconds=3),
        alter=lambda s: setattr(s.entries[0], "business_id", uuid4()),
    )
    with pytest.raises(ValueError, match="mismatch"):
        ranks.publish_rank(conn, invalid, store)
    assert ranks.current_rank_id(conn, campaign) == latest.run_id


@pytest.mark.parametrize("failure", ["metadata", "bytes"])
def test_capture_provenance_and_raw_bytes_are_required(cohort, tmp_path, failure):
    conn, store, _, _, _ = cohort
    _, claim = queued(cohort)
    if failure == "metadata":
        conn.execute("UPDATE evidence_artifacts SET source_url='https://other.example/'")
    else:
        capture = cohort[4][0].packet.captures[0]
        path = tmp_path / "artifacts" / capture.path
        path.chmod(0o600)
        path.write_bytes(b"Corrupted synthetic capture")
    with pytest.raises(ValueError, match="provenance|checksum"):
        ranks.publish_rank(conn, claim, store)
    assert conn.execute("SELECT count(*) AS n FROM predictions").fetchone()["n"] == 0


def test_need_and_sales_heads_are_independent_and_empty_runs_are_valid(cohort):
    conn, store, campaign, _, _ = cohort
    need, claim = queued(cohort)
    ranks.publish_rank(conn, claim, store)
    sales, sales_claim = queued(cohort, mode="sales")
    ranks.publish_rank(conn, sales_claim, store)
    assert ranks.current_rank_id(conn, campaign) == need.run_id
    assert ranks.current_rank_id(conn, campaign, mode="sales") == sales.run_id
    empty, empty_claim = queued(cohort, assessments=[], cutoff=cohort[3] + timedelta(seconds=1))
    ranks.publish_rank(conn, empty_claim, store)
    assert ranks.rank_page(conn, empty.run_id)["entries"] == []


def test_changed_assessment_cannot_rebind_a_saved_prediction(cohort):
    conn, store, campaign, cutoff, assessments = cohort
    previous, claim = queued(cohort)
    ranks.publish_rank(conn, claim, store)
    changed = [a.model_copy(deep=True) for a in assessments]
    changed[0].raw_decision.latency_ms += 1
    _, new_claim = queued(cohort, assessments=changed, cutoff=cutoff + timedelta(seconds=1))
    with pytest.raises(InputConflictError, match="publication inputs conflict"):
        ranks.publish_rank(conn, new_claim, store)
    assert ranks.current_rank_id(conn, campaign) == previous.run_id


def test_enqueue_replay_ignores_assessment_reference_input_order(cohort):
    conn, store, _, _, assessments = cohort
    snapshot, claim = queued(cohort)
    refs = [saved(store, a.model_dump(mode="json")) for a in assessments]
    assert (
        ranks.enqueue_rank_publication(
            conn, store, snapshot, list(reversed(refs)), recipe_sha256="a" * 64
        )
        == claim.job_id
    )
    assert conn.execute("SELECT count(*) AS n FROM jobs").fetchone()["n"] == 1


def test_restricted_worker_can_publish_and_reader_can_page(cohort, runtime_roles):
    conn, store, campaign, _, _ = cohort
    snapshot, claim = queued(cohort)
    with runtime_roles.connect("worker") as worker:
        ranks.publish_rank(worker, claim, store)
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            worker.execute("UPDATE campaign_rank_heads SET run_id=run_id")
    with runtime_roles.connect("reader") as reader:
        assert ranks.current_rank_id(reader, campaign) == snapshot.run_id
        assert len(ranks.rank_page(reader, snapshot.run_id)["entries"]) == 3


def test_lease_expiring_during_validation_cannot_publish(cohort, monkeypatch):
    conn, store, campaign, _, _ = cohort
    _, claim = queued(cohort)
    original = ranks.validate_rank_snapshot

    def expire(*args, **kwargs):
        result = original(*args, **kwargs)
        conn.execute(
            "UPDATE jobs SET lease_until=clock_timestamp()-interval '1 second' WHERE id=%s",
            (claim.job_id,),
        )
        return result

    monkeypatch.setattr(ranks, "validate_rank_snapshot", expire)
    with pytest.raises(StaleLeaseError):
        ranks.publish_rank(conn, claim, store)
    assert ranks.current_rank_id(conn, campaign) is None
    assert conn.execute("SELECT count(*) AS n FROM ranking_runs").fetchone()["n"] == 0
    assert conn.execute("SELECT count(*) AS n FROM feature_snapshots").fetchone()["n"] == 0


def test_expired_lease_after_campaign_lock_wait_cannot_publish(cohort, database):
    conn, store, campaign, _, _ = cohort
    _, claim = queued(cohort)
    conn.execute(
        "UPDATE jobs SET lease_until=clock_timestamp()+interval '2 seconds' WHERE id=%s",
        (claim.job_id,),
    )
    started = threading.Event()
    worker_pid = []

    def worker():
        with database.connect() as worker_conn:
            worker_pid.append(worker_conn.info.backend_pid)
            started.set()
            return ranks.publish_rank(worker_conn, claim, store)

    with ThreadPoolExecutor(max_workers=1) as pool:
        with conn.transaction():
            conn.execute("SELECT id FROM campaigns WHERE id=%s FOR UPDATE", (campaign,))
            future = pool.submit(worker)
            assert started.wait(3)
            deadline = time.monotonic() + 3
            while not conn.execute(
                "SELECT EXISTS(SELECT 1 FROM pg_locks WHERE pid=%s AND NOT granted) AS waiting",
                (worker_pid[0],),
            ).fetchone()["waiting"]:
                if future.done():
                    future.result()
                    pytest.fail("publication did not reach the campaign lock")
                assert time.monotonic() < deadline
                time.sleep(0.01)
            # The publisher owns the job lock while waiting for the campaign lock.
            # Let server time pass its real deadline before releasing the campaign.
            conn.execute(
                "SELECT pg_sleep(greatest(0,extract(epoch FROM "
                "(lease_until-clock_timestamp())))+0.1) FROM jobs WHERE id=%s",
                (claim.job_id,),
            )
        with pytest.raises(StaleLeaseError):
            future.result(timeout=5)
    assert ranks.current_rank_id(conn, campaign) is None
    assert conn.execute("SELECT count(*) AS n FROM predictions").fetchone()["n"] == 0


@pytest.mark.parametrize("after,limit", [(-1, 1), (0, 0), (0, 201), (True, 5), (0, False)])
def test_bad_pagination_rejected_before_query(cohort, after, limit):
    with pytest.raises(ValueError):
        ranks.rank_page(cohort[0], uuid4(), after=after, limit=limit)
