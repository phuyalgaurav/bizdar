"""Identity publication replays retained registry/site evidence under shared lease fencing."""

import hashlib
import io
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import psycopg
import pytest
from test_acquisition_ingest import ingest_snapshot as ingest_snapshot
from test_acquisition_ingest import queued

from bizdar.api.data import WorkbenchData
from bizdar.contracts.acquisition import EvidenceArtifact
from bizdar.contracts.api import SuppressionCommand
from bizdar.discovery.identity import verify_site_identity
from bizdar.discovery.pipeline import daily_budget
from bizdar.discovery.preview import canonical
from bizdar.discovery.research import (
    IdentityInput,
    enqueue_research,
    publish_identity,
    registry_record,
    research_once,
    reuse_identity,
)
from bizdar.ingest.worker import run_once
from bizdar.platform.artifacts import ArtifactStore
from bizdar.platform.config import load_config
from bizdar.platform.jobs import JobQueue
from bizdar.platform.suppressions import suppress
from tests.support.paths import ROOT

pytestmark = pytest.mark.integration


@pytest.fixture
def identity_candidate(database, ingest_snapshot, tmp_path):
    run, policy, store = ingest_snapshot
    raw = (
        b"business_name,business_id,country_code,business_phone\n"
        b"Synthetic Cafe,001,CA,(519) 217-2389\n"
    )
    source = store.put(io.BytesIO(raw), max_bytes=4096)
    run["results"][0]["capture"]["artifact"] = {
        "sha256": source.sha256,
        "byte_count": source.byte_count,
    }
    run["results"][0]["capture"]["hops"][0]["body_bytes"] = source.byte_count
    queued(database, (run, policy, store))
    assert run_once(database.dsn, tmp_path / "artifacts", policy)["counts"]["new_businesses"] == 1
    with database.connect() as conn:
        ids = enqueue_research(conn, store, "a" * 64, ["CA"], 2)
        assert len(ids) == 1
        claim = JobQueue(conn).claim(
            "identity-boundary", lease_seconds=180, job_types=["identity_resolve"]
        )
        packet = IdentityInput.model_validate_json(
            store.read(claim.payload_ref.removeprefix("urn:sha256:"), max_bytes=64 << 10)
        )
        row = registry_record(conn, packet.source_record_id)
    body = b'<meta property="og:site_name" content="Synthetic Cafe"><p>Phone 519-217-2389</p>'
    captured = store.put(io.BytesIO(body), max_bytes=4096)
    artifact = EvidenceArtifact(
        artifact_id=uuid4(),
        sha256=captured.sha256,
        path=captured.path,
        source_url="https://example.com/",
        captured_at=datetime.now(UTC) - timedelta(seconds=1),
        mime_type="text/html",
        byte_count=captured.byte_count,
    )
    check = verify_site_identity(
        business_id=packet.business_id,
        source_record_id=packet.source_record_id,
        registry_artifact_id=row["fields"]["evidence_artifact_id"],
        name=row["canonical_name"],
        country=row["country"],
        phone=row["fields"]["normalized"]["business_phone"],
        artifact=artifact,
        body=body,
    )
    assert check.outcome == "verified"
    result = {"outcome": "verified", "identity": check.model_dump(mode="json")}
    return store, claim, packet, row, result, [artifact]


def test_worker_can_corroborate_a_site_from_one_ready_engine_without_an_absence_claim(
    database, identity_candidate, tmp_path, monkeypatch
):
    from bizdar.discovery import research as module

    store, claim, _, _, _, artifacts = identity_candidate
    with database.connect() as conn:
        JobQueue(conn).fail(
            claim.job_id,
            claim.lease_token,
            kind="test_requeue",
            retryable=True,
            available_at=datetime.now(UTC),
        )
        budget = daily_budget(
            conn, "fallback-test", load_config(ROOT / "config/runtime.toml").limits
        )
    raw = store.put(
        io.BytesIO(
            canonical(
                {
                    "results": [{"url": "https://example.com/", "title": "Synthetic Cafe"}],
                    "unresponsive_engines": [],
                }
            )
        ),
        max_bytes=4096,
    )
    requests = []

    def search(*args):
        request = args[6]
        requests.append(request)
        if len(request["engines"]) == 2:
            return {
                "status": "deferred",
                "available_at": (datetime.now(UTC) + timedelta(minutes=15)).isoformat(),
            }, False
        return {
            "status": "captured",
            "candidates": [{"url": "https://example.com/", "title": "Synthetic Cafe"}],
            "artifact": {"sha256": raw.sha256, "byte_count": raw.byte_count},
            "input_ref": "urn:sha256:" + hashlib.sha256(canonical(request)).hexdigest(),
            "unresponsive_engines": [],
        }, False

    monkeypatch.setattr(module, "search_query", search)
    monkeypatch.setattr(
        module, "capture_site", lambda *args: ({"status": "captured"}, artifacts[0])
    )
    result = research_once(
        database.dsn,
        ROOT,
        None,
        {
            "BIZDAR_RESEARCH_ARTIFACTS": str(tmp_path / "artifacts"),
            "BIZDAR_SEARCH_ORIGIN": "http://127.0.0.1:8888",
        },
        store,
        budget,
        "a" * 64,
    )
    assert result["outcome"] == "verified" and result["search_engines"] == ["duckduckgo"]
    assert "presence" not in result and "directory_website_gap" not in result
    assert [r["engines"] for r in requests] == [["brave", "duckduckgo"], ["duckduckgo"]]
    with database.connect() as conn:
        assert (
            conn.execute("SELECT status FROM jobs WHERE id=%s", (claim.job_id,)).fetchone()[
                "status"
            ]
            == "succeeded"
        )
        assert conn.execute("SELECT count(*) n FROM daily_deliveries").fetchone()["n"] == 0


def test_identity_publication_is_fenced_and_attaches_replayable_evidence(
    database, identity_candidate
):
    store, claim, packet, row, result, artifacts = identity_candidate
    with database.connect() as conn:
        publish_identity(conn, store, claim, packet, row, result, artifacts)
        assert (
            conn.execute("SELECT status FROM jobs WHERE id=%s", (claim.job_id,)).fetchone()[
                "status"
            ]
            == "succeeded"
        )
        audit = conn.execute(
            "SELECT payload FROM audit_events WHERE entity_id=%s "
            "AND action='discovery.identity_checked'",
            (packet.business_id,),
        ).fetchone()["payload"]
        assert audit["outcome"] == "verified"
        assert store.read(audit["result_ref"].removeprefix("urn:sha256:"), max_bytes=256 << 10)
        assert conn.execute(
            "SELECT id FROM evidence_artifacts WHERE id=%s", (artifacts[0].artifact_id,)
        ).fetchone()


@pytest.fixture
def reusable_identity(database, identity_candidate):
    store, claim, packet, row, result, artifacts = identity_candidate
    with database.connect() as conn:
        publish_identity(conn, store, claim, packet, row, result, artifacts)
        reference = conn.execute(
            "SELECT result_ref FROM jobs WHERE id=%s", (claim.job_id,)
        ).fetchone()["result_ref"]
        assert len(enqueue_research(conn, store, "b" * 64, ["CA"], 1)) == 1
        refresh = JobQueue(conn).claim("reuse-test", job_types=["identity_resolve"])
        payload = IdentityInput.model_validate_json(
            store.read(refresh.payload_ref[11:], max_bytes=65536)
        )
    return store, refresh, payload, row, artifacts[0], reference


def test_new_recipe_reuses_proof_without_changing_identity_head_capture_or_expiry(
    database, reusable_identity
):
    store, claim, packet, _, artifact, reference = reusable_identity
    with database.connect() as conn:
        before = conn.execute(
            "SELECT * FROM evidence_artifacts WHERE id=%s", (artifact.artifact_id,)
        ).fetchone()
        result = reuse_identity(conn, store, claim, packet)
        assert result["reused_identity_ref"] == reference
        assert conn.execute(
            "SELECT status,result_ref FROM jobs WHERE id=%s", (claim.job_id,)
        ).fetchone() == {"status": "succeeded", "result_ref": reference}
        assert (
            conn.execute(
                "SELECT count(*) AS n FROM audit_events WHERE action='discovery.identity_checked'"
            ).fetchone()["n"]
            == 1
        )
        assert (
            conn.execute(
                "SELECT * FROM evidence_artifacts WHERE id=%s", (artifact.artifact_id,)
            ).fetchone()
            == before
        )


@pytest.mark.parametrize(
    "failure",
    [
        "expired_claim",
        "reclaimed_claim",
        "expired_evidence",
        "source_hold",
        "domain_hold",
        "changed_source",
        "changed_revision",
    ],
)
def test_reuse_rejects_stale_or_changed_proof_and_preserves_lease_fencing(
    database, reusable_identity, failure
):
    store, claim, packet, row, artifact, _ = reusable_identity
    with database.connect() as conn:
        if failure in {"expired_claim", "reclaimed_claim"}:
            conn.execute(
                "UPDATE jobs SET lease_until=clock_timestamp()-interval '1 second' WHERE id=%s",
                (claim.job_id,),
            )
            if failure == "reclaimed_claim":
                queue = JobQueue(conn)
                queue.reap_expired()
                replacement = queue.claim("replacement", job_types=["identity_resolve"])
                assert replacement.job_id == claim.job_id
                assert replacement.lease_token != claim.lease_token
            with pytest.raises(psycopg.DatabaseError):
                reuse_identity(conn, store, claim, packet)
        else:
            if failure == "expired_evidence":
                conn.execute(
                    "UPDATE evidence_artifacts SET "
                    "expires_at=clock_timestamp()-interval '1 second' "
                    "WHERE id=%s",
                    (artifact.artifact_id,),
                )
            elif failure == "source_hold":
                conn.execute(
                    "UPDATE source_registry SET policy_status='denied' WHERE id=%s",
                    (row["source_id"],),
                )
            elif failure == "domain_hold":
                suppress(
                    conn,
                    SuppressionCommand(
                        schema_version="1.0",
                        suppression_id=uuid4(),
                        scope="domain",
                        target_key="example.com",
                        reason="Synthetic opt-out before proof reuse",
                        effective_at=datetime.now(UTC),
                    ),
                )
            elif failure == "changed_source":
                conn.execute(
                    "UPDATE source_records SET fields=fields||'{\"changed\":true}'::jsonb "
                    "WHERE id=%s",
                    (packet.source_record_id,),
                )
            else:
                conn.execute(
                    "UPDATE businesses SET canonical_name='Changed Brand' WHERE id=%s",
                    (packet.business_id,),
                )
            assert reuse_identity(conn, store, claim, packet) is None
        assert (
            conn.execute("SELECT status FROM jobs WHERE id=%s", (claim.job_id,)).fetchone()[
                "status"
            ]
            == "running"
        )
        assert (
            conn.execute(
                "SELECT count(*) AS n FROM audit_events WHERE action='discovery.identity_reused'"
            ).fetchone()["n"]
            == 0
        )


def test_research_worker_short_circuits_all_transport_for_a_replayable_identity(
    database, identity_candidate, monkeypatch
):
    from pathlib import Path

    from bizdar.discovery import research as module

    store, old_claim, packet, row, result, artifacts = identity_candidate
    with database.connect() as conn:
        publish_identity(conn, store, old_claim, packet, row, result, artifacts)
        assert len(enqueue_research(conn, store, "b" * 64, ["CA"], 1)) == 1

    def forbidden(*args, **kwargs):
        pytest.fail("identity reuse dispatched transport")

    monkeypatch.setattr(module, "_stage", forbidden)
    monkeypatch.setattr(module, "capture_site", forbidden)
    reused = research_once(database.dsn, Path("unused"), None, {}, store, None, "b" * 64)
    assert reused["outcome"] == "verified" and reused["reused_identity_ref"]
    with database.connect() as conn:
        assert conn.execute("SELECT count(*) AS n FROM budget_reservations").fetchone()["n"] == 0
        assert (
            conn.execute(
                "SELECT count(*) AS n FROM jobs WHERE status='succeeded' "
                "AND job_type='identity_resolve'"
            ).fetchone()["n"]
            == 2
        )


def test_obsolete_recipe_job_is_fenced_and_retired_before_current_work_without_transport(
    database, identity_candidate, monkeypatch, tmp_path
):
    from pathlib import Path

    from bizdar.discovery import research as module

    store, original, packet, row, result, artifacts = identity_candidate
    with database.connect() as conn:
        publish_identity(conn, store, original, packet, row, result, artifacts)
        old = enqueue_research(conn, store, "b" * 64, ["CA"], 1)[0]
        new = enqueue_research(conn, store, "c" * 64, ["CA"], 1)[0]

    def forbidden(*args, **kwargs):
        pytest.fail("obsolete/cached work dispatched transport")

    monkeypatch.setattr(module, "_stage", forbidden)
    monkeypatch.setattr(module, "capture_site", forbidden)
    monkeypatch.setattr(
        module, "service_environment", lambda *args: {"BIZDAR_DATABASE_URL": database.dsn}
    )
    monkeypatch.setattr(module, "crawler_binary", lambda *args: Path("unused"))
    monkeypatch.setattr(module, "recipe", lambda *args: "c" * 64)
    monkeypatch.setattr(
        module,
        "ArtifactStore",
        lambda *args, **kwargs: ArtifactStore(tmp_path / "artifacts", **kwargs),
    )
    batch = module.research(ROOT, tmp_path, businesses=1)
    assert batch["processed"] == 1 and batch["superseded_jobs"] == 1
    assert batch["reused_sites"] == 1 and batch["newly_corroborated_sites"] == 0
    with database.connect() as conn:
        assert conn.execute(
            "SELECT status,last_error->>'kind' AS kind FROM jobs WHERE id=%s", (old,)
        ).fetchone() == {"status": "dead", "kind": "identity_recipe_superseded"}
        assert (
            conn.execute("SELECT status FROM jobs WHERE id=%s", (new,)).fetchone()["status"]
            == "succeeded"
        )
        assert conn.execute("SELECT count(*) AS n FROM budget_reservations").fetchone()["n"] == 0


def test_workbench_excludes_identity_checks_after_source_policy_hold(
    database, identity_candidate, tmp_path
):
    store, claim, packet, row, result, artifacts = identity_candidate
    with database.connect() as conn:
        publish_identity(conn, store, claim, packet, row, result, artifacts)
    data = WorkbenchData(database.dsn, database.dsn, tmp_path / "artifacts")
    assert data.discovery()["corroborated_sites"] == 1
    with database.connect() as conn:
        conn.execute(
            "UPDATE source_registry SET policy_status='denied' WHERE id=%s", (row["source_id"],)
        )
    progress = data.discovery()
    assert progress["corroborated_sites"] == 0
    assert progress["identity_checks"][0]["outcome"] == "needs_refresh"
    assert progress["qualified_today"] == 0


def test_new_current_source_record_is_researched_after_an_older_job(database, identity_candidate):
    store, claim, packet, row, _, _ = identity_candidate
    with database.connect() as conn:
        assert enqueue_research(conn, store, "a" * 64, ["CA"], 2) == []
        release, record = uuid4(), uuid4()
        conn.execute(
            "INSERT INTO source_releases(id,source_id,release_key,manifest_hash,"
            "schema_hash,captured_at) VALUES (%s,%s,'refreshed-view',%s,%s,clock_timestamp())",
            (release, row["source_id"], "c" * 64, "b" * 64),
        )
        conn.execute(
            "INSERT INTO source_records(id,source_release_id,external_id,raw_hash,fields,"
            "business_id) SELECT %s,%s,external_id,raw_hash,fields,business_id "
            "FROM source_records WHERE id=%s",
            (record, release, packet.source_record_id),
        )
        ids = enqueue_research(conn, store, "a" * 64, ["CA"], 2)
        assert len(ids) == 1 and ids[0] != claim.job_id
        ref = conn.execute("SELECT payload_ref FROM jobs WHERE id=%s", (ids[0],)).fetchone()[
            "payload_ref"
        ]
        refreshed = IdentityInput.model_validate_json(
            store.read(ref.removeprefix("urn:sha256:"), max_bytes=64 << 10)
        )
        assert refreshed.source_record_id == record
        assert enqueue_research(conn, store, "a" * 64, ["CA"], 2) == []


@pytest.mark.parametrize(
    "failure",
    ["forged_name", "expired_claim", "source_hold", "source_mutated", "superseded_source"],
)
def test_identity_publication_cannot_bypass_replay_lease_or_current_source(
    database, identity_candidate, failure
):
    store, claim, packet, row, result, artifacts = identity_candidate
    with database.connect() as conn:
        if failure == "forged_name":
            result["identity"]["matched_name"] = "Unrelated Company"
        elif failure == "expired_claim":
            conn.execute(
                "UPDATE jobs SET lease_until=clock_timestamp()-interval '1 second' WHERE id=%s",
                (claim.job_id,),
            )
        elif failure == "source_hold":
            conn.execute(
                "UPDATE source_registry SET policy_status='denied' WHERE id=%s", (row["source_id"],)
            )
        elif failure == "source_mutated":
            conn.execute(
                "UPDATE source_records SET fields=fields||'{\"changed\":true}'::jsonb WHERE id=%s",
                (packet.source_record_id,),
            )
        else:
            conn.execute(
                "INSERT INTO source_releases(id,source_id,release_key,manifest_hash,"
                "schema_hash,captured_at) VALUES (%s,%s,'new-current-view',%s,%s,"
                "clock_timestamp())",
                (uuid4(), row["source_id"], "c" * 64, "b" * 64),
            )
        expected = psycopg.DatabaseError if failure == "expired_claim" else ValueError
        with pytest.raises(expected):
            publish_identity(conn, store, claim, packet, row, result, artifacts)
        assert (
            conn.execute(
                "SELECT count(*) AS n FROM audit_events WHERE action='discovery.identity_checked'"
            ).fetchone()["n"]
            == 0
        )
        assert not conn.execute(
            "SELECT id FROM evidence_artifacts WHERE id=%s", (artifacts[0].artifact_id,)
        ).fetchone()


def test_unchanged_source_is_researched_again_after_one_day_but_live_retry_is_not_duplicated(
    database, identity_candidate
):
    store, claim, packet, row, result, artifacts = identity_candidate
    with database.connect() as conn:
        publish_identity(conn, store, claim, packet, row, result, artifacts)
        assert enqueue_research(conn, store, "a" * 64, ["CA"], 1) == []
        later = datetime.now(UTC) + timedelta(days=1, minutes=1)
        refreshed = enqueue_research(conn, store, "a" * 64, ["CA"], 1, now=later)
        assert len(refreshed) == 1 and refreshed[0] != claim.job_id
        job = conn.execute("SELECT payload_ref FROM jobs WHERE id=%s", (refreshed[0],)).fetchone()
        new = IdentityInput.model_validate_json(
            store.read(job["payload_ref"][11:], max_bytes=65536)
        )
        assert new.refresh_day == later.date()
        assert new.source_record_id == packet.source_record_id
        assert new.recipe_sha256 == packet.recipe_sha256
        # An active job retains its retry deadline and spending even across days.
        assert (
            enqueue_research(conn, store, "a" * 64, ["CA"], 1, now=later + timedelta(days=1)) == []
        )


def test_legacy_identity_input_still_serializes_without_a_refresh_field(identity_candidate):
    _, _, packet, _, _, _ = identity_candidate
    old = packet.model_dump(mode="json")
    old.pop("refresh_day", None)
    assert IdentityInput.model_validate(old).model_dump(mode="json") == old


def test_elapsed_licence_expiry_blocks_identity_replay_and_new_research(
    database, identity_candidate
):
    store, _, packet, _, _, _ = identity_candidate
    expired = (datetime.now(UTC) - timedelta(days=1)).date().isoformat()
    with database.connect() as conn:
        conn.execute(
            "UPDATE source_records SET fields=jsonb_set(fields,'{source_assertions}',"
            "jsonb_build_object('licence_expiry_date',%s::text)) WHERE id=%s",
            (expired, packet.source_record_id),
        )
        with pytest.raises(ValueError, match="licence has expired"):
            registry_record(conn, packet.source_record_id)
        assert enqueue_research(conn, store, "b" * 64, ["CA"], 1) == []


def test_unusable_capture_report_retries_one_job_and_keeps_other_research_ready(
    database, ingest_snapshot, tmp_path, monkeypatch
):
    from bizdar.contracts.jobs import BudgetReservation
    from bizdar.discovery import research as module
    from bizdar.discovery.pipeline import AcquisitionReportUnavailable
    from bizdar.platform.budgets import BudgetLedger

    run, policy, store = ingest_snapshot
    raw = (
        b"business_name,business_id,country_code,business_phone\n"
        b"Broken Cafe,001,CA,(519) 217-2389\n"
        b"Synthetic Cafe,002,CA,(519) 217-2390\n"
    )
    saved = store.put(io.BytesIO(raw), max_bytes=4096)
    run["results"][0]["capture"]["artifact"] = {
        "sha256": saved.sha256,
        "byte_count": saved.byte_count,
    }
    run["results"][0]["capture"]["hops"][0]["body_bytes"] = saved.byte_count
    queued(database, (run, policy, store))
    assert run_once(database.dsn, tmp_path / "artifacts", policy)["counts"]["new_businesses"] == 2
    with database.connect() as conn:
        assert len(enqueue_research(conn, store, "a" * 64, ["CA"], 2)) == 2
        budget = daily_budget(
            conn, "capture-report-retry", load_config(ROOT / "config/runtime.toml").limits
        )
    body = b'<meta property="og:site_name" content="Synthetic Cafe"><p>519-217-2390</p>'
    saved = store.put(io.BytesIO(body), max_bytes=4096)
    artifact = EvidenceArtifact(
        artifact_id=uuid4(),
        sha256=saved.sha256,
        path=saved.path,
        source_url="https://example.com/",
        captured_at=datetime.now(UTC),
        mime_type="text/html",
        byte_count=saved.byte_count,
    )
    reservation_id = uuid4()

    def searched(*args):
        request = args[6]
        bad = "broken cafe" in request["query"]
        hits = [
            {
                "url": "https://broken.example.com/" if bad else "https://example.com/",
                "title": "Broken Cafe" if bad else "Synthetic Cafe",
            }
        ]
        raw = store.put(
            io.BytesIO(canonical({"results": hits, "unresponsive_engines": []})), max_bytes=4096
        )
        return {
            "status": "captured",
            "candidates": hits,
            "artifact": {"sha256": raw.sha256, "byte_count": raw.byte_count},
            "input_ref": "urn:sha256:" + hashlib.sha256(canonical(request)).hexdigest(),
            "unresponsive_engines": [],
        }, False

    def captured(*args):
        if "broken.example.com" in args[4]:
            # Simulate a dispatched capture whose response was lost. Its
            # uncertain reservation must survive the job's retry transition.
            with database.connect() as conn:
                BudgetLedger(conn).reserve(
                    BudgetReservation(
                        schema_version="1.0",
                        reservation_id=reservation_id,
                        budget_id=budget,
                        request_allowance=1,
                        byte_allowance=(2 << 20) + 1,
                        accounting="conservative",
                        extensions={"acquisition.kind": "html"},
                    )
                )
            raise AcquisitionReportUnavailable("web-0 did not return an acquisition report")
        return {"status": "captured"}, artifact

    monkeypatch.setattr(module, "search_query", searched)
    monkeypatch.setattr(module, "capture_site", captured)
    environment = {
        "BIZDAR_RESEARCH_ARTIFACTS": str(tmp_path / "artifacts"),
        "BIZDAR_SEARCH_ORIGIN": "http://127.0.0.1:8888",
    }
    first = research_once(database.dsn, ROOT, None, environment, store, budget, "a" * 64)
    second = research_once(database.dsn, ROOT, None, environment, store, budget, "a" * 64)
    assert first["outcome"] == "retry" and first["error_type"] == "AcquisitionReportUnavailable"
    assert second["outcome"] == "verified"
    with database.connect() as conn:
        jobs = conn.execute(
            "SELECT b.canonical_name,j.status,j.available_at FROM jobs j "
            "JOIN businesses b ON b.id=j.entity_id WHERE j.job_type='identity_resolve' "
            "ORDER BY b.canonical_name"
        ).fetchall()
        assert jobs[0]["status"] == "pending" and jobs[0]["available_at"] > datetime.now(UTC)
        assert jobs[1]["status"] == "succeeded"
        state = conn.execute(
            "SELECT state FROM budget_reservations WHERE id=%s", (reservation_id,)
        ).fetchone()["state"]
        assert state == "held"
        remaining = conn.execute(
            "SELECT requests_committed,bytes_committed FROM resource_budgets WHERE id=%s", (budget,)
        ).fetchone()
        assert remaining == {"requests_committed": 1, "bytes_committed": (2 << 20) + 1}
        assert (
            conn.execute(
                "SELECT count(*) n FROM audit_events WHERE action='discovery.identity_checked'"
            ).fetchone()["n"]
            == 1
        )


@pytest.mark.parametrize("owned_site", [False, True])
def test_capture_selection_skips_directory_recursion_and_limits_unrelated_hosts(
    database, identity_candidate, tmp_path, monkeypatch, owned_site
):
    from bizdar.discovery import research as module

    store, claim, _, _, _, _ = identity_candidate
    with database.connect() as conn:
        JobQueue(conn).fail(
            claim.job_id,
            claim.lease_token,
            kind="test_requeue",
            retryable=True,
            available_at=datetime.now(UTC),
        )
        budget = daily_budget(
            conn, "selection-test", load_config(ROOT / "config/runtime.toml").limits
        )
    hits = [
        {
            "url": "https://canadianbusinessphonebook.com/on/Synthetic_Cafe.html",
            "title": "Synthetic Cafe",
        },
        {
            "url": "https://thelocalbusinessdirectory.ca/on/Synthetic_Cafe.html",
            "title": "Synthetic Cafe",
        },
        {
            "url": "https://citybusinesslisting.com/company/Synthetic_Cafe/",
            "title": "Synthetic Cafe",
        },
        {"url": "https://unrelated.example/", "title": "Other Company"},
        {"url": "https://another.example/", "title": "Another Company"},
    ]
    raw = store.put(
        io.BytesIO(canonical({"results": hits, "unresponsive_engines": []})), max_bytes=4096
    )

    def searched(*args):
        request = args[6]
        return {
            "status": "captured",
            "candidates": hits,
            "artifact": {"sha256": raw.sha256, "byte_count": raw.byte_count},
            "input_ref": "urn:sha256:" + hashlib.sha256(canonical(request)).hexdigest(),
            "unresponsive_engines": [],
        }, False

    calls = []

    def capture(*args):
        url = args[4]
        calls.append(url)
        name = b"Synthetic Cafe" if owned_site else b"Other Company"
        body = (
            b'<meta property="og:site_name" content="' + name + b'">'
            b'<a href="/about">About</a><a href="/contact">Contact</a>'
        )
        if owned_site and url.endswith("/contact"):
            body += b"<p>519-217-2389</p>"
        saved = store.put(io.BytesIO(body), max_bytes=4096)
        artifact = EvidenceArtifact(
            artifact_id=uuid4(),
            sha256=saved.sha256,
            path=saved.path,
            source_url=url,
            captured_at=datetime.now(UTC),
            mime_type="text/html",
            byte_count=saved.byte_count,
        )
        return {"status": "captured"}, artifact

    monkeypatch.setattr(module, "search_query", searched)
    monkeypatch.setattr(module, "capture_site", capture)
    result = research_once(
        database.dsn,
        ROOT,
        None,
        {
            "BIZDAR_RESEARCH_ARTIFACTS": str(tmp_path / "artifacts"),
            "BIZDAR_SEARCH_ORIGIN": "http://127.0.0.1:8888",
        },
        store,
        budget,
        "a" * 64,
    )
    expected = [
        "https://unrelated.example/",
        "https://unrelated.example/about",
        "https://unrelated.example/contact",
    ]
    assert calls == (expected if owned_site else expected[:1])
    assert result["outcome"] == ("verified" if owned_site else "unresolved")
    assert not result.get("presence")
    assert not result.get("directory_website_gap")
    assert result["search_ref"] == {"sha256": raw.sha256, "byte_count": raw.byte_count}
    with database.connect() as conn:
        assert (
            conn.execute("SELECT status FROM jobs WHERE id=%s", (claim.job_id,)).fetchone()[
                "status"
            ]
            == "succeeded"
        )
        assert (
            conn.execute(
                "SELECT count(*) n FROM audit_events "
                "WHERE action='discovery.directory_presence_checked' "
                "AND payload->>'outcome'='no_website_listed'"
            ).fetchone()["n"]
            == 0
        )
