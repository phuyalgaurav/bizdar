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
from bizdar.platform.suppressions import suppress

pytestmark = pytest.mark.integration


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
