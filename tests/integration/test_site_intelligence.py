"""Real queue, captured fixtures and restricted rank publication; no quality claims."""

from datetime import UTC, datetime
from uuid import uuid4

import pytest
from psycopg.conninfo import make_conninfo
from test_daily_delivery import ingest_snapshot as ingest_snapshot
from test_daily_delivery import repair_prospects as repair_prospects
from test_score_worker import BoundaryBackend

from bizdar.contracts.api import SuppressionCommand
from bizdar.discovery.intelligence import CAMPAIGN_ID, enqueue_sites, publish_sites
from bizdar.features.worker import run_once
from bizdar.platform.jobs import JobQueue
from bizdar.platform.suppressions import suppress
from tests.support.paths import ROOT

pytestmark = pytest.mark.integration

SHARED_SITE = {
    "html_language": "en",
    "shared_name": True,
    "shared_phone": True,
    "shared_domain": True,
}


@pytest.mark.parametrize("repair_prospects", [SHARED_SITE], indirect=True)
def test_same_company_page_is_scored_once_without_copying_assessments(
    database, repair_prospects, tmp_path
):
    store, _ = repair_prospects
    signature = "e" * 64
    with database.connect() as conn:
        first = enqueue_sites(conn, store, signature, limit=5)
        assert first == {"enqueued": 1, "identity_held": 0, "duplicate_site_inputs": 4}
        assert enqueue_sites(conn, store, signature, limit=5)["enqueued"] == 0
    backend = BoundaryBackend()
    assert run_once(database.dsn, tmp_path / "artifacts", backend)
    assert backend.calls == 1
    with database.connect() as conn:
        assert enqueue_sites(conn, store, signature, limit=5)["enqueued"] == 0
        rows = conn.execute("SELECT entity_id,status FROM jobs WHERE job_type='score'").fetchall()
        assert len(rows) == 1 and rows[0]["status"] == "succeeded"
        assert conn.execute("SELECT count(*) n FROM businesses").fetchone()["n"] == 5
        assert conn.execute("SELECT count(*) n FROM predictions").fetchone()["n"] == 0


@pytest.mark.parametrize("repair_prospects", [SHARED_SITE], indirect=True)
@pytest.mark.parametrize("case", ["running", "dead", "expired_owner", "suppressed_owner"])
def test_duplicate_scope_requires_a_live_owner_and_usable_job(database, repair_prospects, case):
    from datetime import timedelta

    store, entries = repair_prospects
    signature = "e" * 64
    with database.connect() as conn:
        assert enqueue_sites(conn, store, signature, limit=1)["enqueued"] == 1
        claim = JobQueue(conn).claim("scope-test", job_types=["score"])
        if case == "dead":
            JobQueue(conn).fail(
                claim.job_id,
                claim.lease_token,
                kind="synthetic-failure",
                retryable=False,
                available_at=datetime.now(UTC),
            )
        elif case == "expired_owner":
            owner = next(
                e["identity"] for e in entries if e["identity"].business_id == claim.entity_id
            )
            conn.execute(
                "UPDATE evidence_artifacts SET expires_at=%s WHERE id=%s",
                (datetime.now(UTC) - timedelta(seconds=1), owner.artifact.artifact_id),
            )
        elif case == "suppressed_owner":
            suppress(
                conn,
                SuppressionCommand(
                    schema_version="1.0",
                    suppression_id=uuid4(),
                    scope="business",
                    target_key=str(claim.entity_id),
                    reason="Synthetic opt-out",
                    effective_at=datetime.now(UTC),
                ),
                actor="test",
            )
        result = enqueue_sites(conn, store, signature, limit=1)
        assert result["enqueued"] == (0 if case == "running" else 1)


@pytest.mark.parametrize(
    "repair_prospects",
    [
        {**SHARED_SITE, "shared_domain": False},
        {**SHARED_SITE, "unique_content": True},
    ],
    indirect=True,
)
def test_same_brand_with_distinct_pages_remains_independently_eligible(database, repair_prospects):
    store, _ = repair_prospects
    with database.connect() as conn:
        assert enqueue_sites(conn, store, "e" * 64, limit=5)["enqueued"] == 5


@pytest.mark.parametrize("repair_prospects", [SHARED_SITE], indirect=True)
def test_new_processing_recipe_can_assess_the_same_page_again(database, repair_prospects):
    store, _ = repair_prospects
    with database.connect() as conn:
        assert enqueue_sites(conn, store, "e" * 64, limit=5)["enqueued"] == 1
        assert enqueue_sites(conn, store, "f" * 64, limit=5)["enqueued"] == 1


@pytest.mark.parametrize(
    "repair_prospects", [{**SHARED_SITE, "record_count": 51, "unique_first": True}], indirect=True
)
def test_duplicate_page_does_not_strand_a_distinct_page_beyond_the_admission_window(
    database, repair_prospects
):
    store, _ = repair_prospects
    with database.connect() as conn:
        # The fifty newest identities all share one page. Rotation must expose
        # the older distinct page instead of inspecting these clones forever.
        assert enqueue_sites(conn, store, "e" * 64, limit=5)["enqueued"] == 1
        assert enqueue_sites(conn, store, "e" * 64, limit=5)["enqueued"] == 1
        assert (
            conn.execute("SELECT count(*) n FROM jobs WHERE job_type='score'").fetchone()["n"] == 2
        )


@pytest.mark.parametrize("repair_prospects", [{"html_language": "en"}], indirect=True)
def test_model_outage_preserves_attempts_then_resumes_real_score_queue(
    database, repair_prospects, tmp_path, monkeypatch
):
    from types import SimpleNamespace

    from bizdar.discovery import intelligence
    from bizdar.platform.config import load_config

    config = load_config(ROOT / "config/runtime.toml")
    monkeypatch.setattr(
        intelligence,
        "load_config",
        lambda root: SimpleNamespace(
            data_directory=".",
            storage=config.storage,
            model=config.model,
        ),
    )
    monkeypatch.setattr(
        intelligence,
        "service_environment",
        lambda *args, **kwargs: {
            "BIZDAR_DATABASE_URL": database.dsn,
        },
    )
    monkeypatch.setattr(
        intelligence,
        "model_readiness",
        lambda config: {
            "ready": False,
            "reason": "model_unavailable",
        },
    )
    first = intelligence.score_sites(ROOT, tmp_path, businesses=2)
    assert first["state"] == "waiting_for_model"
    assert first["enqueued"] == 2
    assert first["model_calls"] == first["claimed_score_jobs"] == 0
    with database.connect() as conn:
        rows = conn.execute(
            "SELECT status,attempt_count FROM jobs WHERE job_type='score'"
        ).fetchall()
        assert len(rows) == 2
        assert all(row == {"status": "pending", "attempt_count": 0} for row in rows)
    backend = BoundaryBackend()
    monkeypatch.setattr(intelligence, "model_readiness", lambda config: {"ready": True})
    monkeypatch.setattr(intelligence, "LocalDecisionClient", lambda *args, **kwargs: backend)
    recovered = intelligence.score_sites(ROOT, tmp_path, businesses=2)
    assert recovered["claimed_score_jobs"] == recovered["model_calls"] == backend.calls == 2
    with database.connect() as conn:
        assert (
            conn.execute(
                "SELECT count(*) AS n FROM jobs WHERE job_type='score' AND status='succeeded'"
            ).fetchone()["n"]
            == 2
        )


@pytest.mark.parametrize(
    ("repair_prospects", "expected"),
    [
        ({"html_language": "en-CA"}, 2),
        ({"html_language": "en", "counterevidence": "working_contact"}, 0),
    ],
    indirect=["repair_prospects"],
)
def test_discovery_score_rank_handoff_keeps_counterevidence_and_deduplicates(
    database, runtime_roles, repair_prospects, tmp_path, expected
):
    store, _ = repair_prospects
    signature = "e" * 64
    with database.connect() as conn:
        assert enqueue_sites(conn, store, signature, limit=2)["enqueued"] == 2
        # Repeated scheduling progresses to other businesses instead of duplicating inputs.
        assert enqueue_sites(conn, store, signature, limit=3)["enqueued"] == 3
        assert enqueue_sites(conn, store, signature, limit=2)["enqueued"] == 0
    backend = BoundaryBackend()
    worker_dsn = make_conninfo(
        database.dsn, user=runtime_roles.names["worker"], password=runtime_roles.passwords["worker"]
    )
    for _ in range(2):
        assert run_once(worker_dsn, tmp_path / "artifacts", backend)
    assert backend.calls == 2
    with database.connect() as conn, runtime_roles.connect("worker") as worker:
        report = publish_sites(conn, worker, store, signature)
        assert report["published"] and report["assessed"] == 2
        assert report["ranked_entries"] == expected
        rows = conn.execute(
            "SELECT snapshot FROM ranking_runs WHERE campaign_id=%s", (CAMPAIGN_ID,)
        ).fetchall()
        assert len(rows) == 1
        assert len(rows[0]["snapshot"]["entries"]) == expected
        assert rows[0]["snapshot"]["extensions"]["measured_need_excluded"] == 2 - expected
        assert not publish_sites(conn, worker, store, signature)["published"]
        assert (
            conn.execute("SELECT count(*) n FROM campaigns WHERE offer_id IS NOT NULL").fetchone()[
                "n"
            ]
            == 0
        )
        assert (
            conn.execute(
                "SELECT count(*) n FROM audit_events WHERE action='discovery.service_assessed'"
            ).fetchone()["n"]
            == 2
        )
        if expected:
            # Removing current eligibility clears the current head, without erasing history.
            for row in conn.execute("SELECT id FROM businesses").fetchall():
                suppress(
                    conn,
                    SuppressionCommand(
                        schema_version="1.0",
                        suppression_id=uuid4(),
                        scope="business",
                        target_key=str(row["id"]),
                        reason="Synthetic opt-out",
                        effective_at=datetime.now(UTC),
                    ),
                    actor="test",
                )
            cleared = publish_sites(conn, worker, store, signature)
            assert cleared["published"] and cleared["ranked_entries"] == 0


@pytest.mark.parametrize("repair_prospects", [{"html_language": "fr-CA"}], indirect=True)
def test_french_evidence_is_retained_without_english_inference(
    database, repair_prospects, tmp_path
):
    store, _ = repair_prospects
    with database.connect() as conn:
        assert enqueue_sites(conn, store, "e" * 64, limit=1)["enqueued"] == 1
    backend = BoundaryBackend()
    assert run_once(database.dsn, tmp_path / "artifacts", backend)
    assert backend.calls == 0


@pytest.mark.parametrize(
    "repair_prospects", [{"html_language": "en", "html_padding": True}], indirect=True
)
def test_context_overflow_is_held_before_queueing_and_does_not_starve_next_candidates(
    database, repair_prospects
):
    store, _ = repair_prospects
    with database.connect() as conn:
        report = enqueue_sites(conn, store, "e" * 64, limit=2)
        assert report == {"enqueued": 0, "identity_held": 5}
        assert (
            conn.execute("SELECT count(*) n FROM jobs WHERE job_type='score'").fetchone()["n"] == 0
        )
        assert enqueue_sites(conn, store, "e" * 64, limit=2) == {"enqueued": 0, "identity_held": 0}
        assert (
            conn.execute(
                "SELECT count(*) n FROM audit_events WHERE action='discovery.score_input_held' "
                "AND payload->>'reason'='incomplete_evidence_packet'"
            ).fetchone()["n"]
            == 5
        )
