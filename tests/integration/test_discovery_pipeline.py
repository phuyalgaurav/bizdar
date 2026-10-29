"""Real shared-budget and operator-read boundaries of automatic acquisition."""

import hashlib
import io
import json
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from types import SimpleNamespace
from uuid import uuid4

import pytest
from test_acquisition_catalogs import acquisition_binary as acquisition_binary

from bizdar.api.data import WorkbenchData
from bizdar.contracts.jobs import BudgetReservation, JobEnvelope
from bizdar.discovery import pipeline
from bizdar.discovery.pipeline import _audit, daily_budget
from bizdar.discovery.preview import canonical
from bizdar.ingest.worker import register_mission
from bizdar.platform.artifacts import ArtifactStore
from bizdar.platform.budgets import BudgetLedger
from bizdar.platform.database import connect
from bizdar.platform.jobs import JobQueue
from tests.support.paths import ROOT

pytestmark = pytest.mark.integration


def test_completed_catalog_probe_survives_interruption_before_preview(
    database, tmp_path, monkeypatch
):
    mission = uuid4()
    event = {"error": "synthetic outage", "page": {"candidates": []}}
    state = {
        "parser_version": "catalog-parser-v4",
        "mission_id": str(mission),
        "bootstrap_sha256": "a" * 64,
        "started_at": datetime.now(UTC).isoformat(),
    }
    stages = []

    def stage(*args):
        stages.append(args[4])
        return {}, None, 0

    monkeypatch.setattr(pipeline, "_stage", stage)
    with database.connect() as conn, ArtifactStore(tmp_path / "artifacts") as store:
        register_mission(conn, mission, (ROOT / "config/discovery/mission.v1.json").read_bytes())

        def save(value):
            return store.put(io.BytesIO(canonical(value)), max_bytes=4096)

        payload = save(state)
        result = save(
            {"committed_frontier_ref": payload.ref, "event_ref": save(event).ref, "pending": 4}
        )
        job = JobQueue(conn).enqueue(
            JobEnvelope(
                schema_version="1.0",
                job_id=uuid4(),
                job_type="catalog_search",
                payload_ref=payload.ref,
                input_fingerprint=payload.sha256,
                mission_id=mission,
                available_at=datetime.now(UTC),
            )
        )
        claim = JobQueue(conn).claim("test-catalog", job_types=["catalog_search"])
        JobQueue(conn).finish(claim.job_id, claim.lease_token, result_ref=result.ref)
        args = (None, ROOT, {}, tmp_path, [], mission, 24, 1, store, conn)
        # A fresh coordinator recovers the committed output without redoing I/O.
        for _ in range(2):
            report, _, _, rows = pipeline.catalog_checkpoints(*args)
            assert report["events"] == [event] and rows[0]["id"] == job
        assert stages == ["catalog-enqueue", "catalog-enqueue"]
        policy_hash = hashlib.sha256(
            (ROOT / "config/discovery/source-policy.v1.json").read_bytes()
        ).hexdigest()
        _audit(
            conn,
            job,
            "discovery.catalog_preview_enqueued",
            {"ingestion_jobs": [], "source_policy_sha256": policy_hash},
        )
        assert pipeline.catalog_checkpoints(*args)[0] is None
        assert stages[-1] == "catalog-work"
        # A changed reviewed policy replays committed metadata that was already
        # previewed under the old policy. It cannot be hidden permanently by an
        # old completion marker, and it does not refetch that metadata.
        before = len(stages)
        report, _, _, rows = pipeline.catalog_checkpoints(*args, source_policy_sha256="f" * 64)
        assert report["events"] == [event] and rows[0]["id"] == job
        assert stages[before:] == ["catalog-enqueue"]

        # A newly configured cycle must not wait for the whole retained replay
        # backlog. Its first completed probe is previewed before the old output.
        fresh_payload = save(dict(state, bootstrap_sha256="b" * 64))
        fresh_result = save(
            {
                "committed_frontier_ref": fresh_payload.ref,
                "event_ref": save(event).ref,
                "pending": 4,
            }
        )
        fresh = JobQueue(conn).enqueue(
            JobEnvelope(
                schema_version="1.0",
                job_id=uuid4(),
                job_type="catalog_search",
                payload_ref=fresh_payload.ref,
                input_fingerprint=fresh_payload.sha256,
                mission_id=mission,
                available_at=datetime.now(UTC),
            )
        )

        def fresh_stage(*args):
            if args[4] == "catalog-work":
                claim = JobQueue(conn).claim("fresh-cycle", job_types=["catalog_search"])
                assert claim.job_id == fresh
                JobQueue(conn).finish(claim.job_id, claim.lease_token, result_ref=fresh_result.ref)
            return {"job_id": str(fresh)}, None, 0

        monkeypatch.setattr(pipeline, "_stage", fresh_stage)
        report, _, _, rows = pipeline.catalog_checkpoints(*args, source_policy_sha256="f" * 64)
        assert report["events"] == [event] and rows[0]["id"] == fresh
        assert report["bootstrap_sha256"] == "b" * 64
        assert (
            conn.execute("SELECT status FROM jobs WHERE id=%s", (job,)).fetchone()["status"]
            == "succeeded"
        )


def test_permitted_partial_preview_resumes_before_untouched_metadata_without_stopping_frontier(
    database, tmp_path, monkeypatch
):
    mission = uuid4()
    policy_hash = hashlib.sha256(
        (ROOT / "config/discovery/source-policy.v1.json").read_bytes()
    ).hexdigest()
    stages = []

    def stage(*args):
        stages.append(args[4])
        return {}, None, 0

    monkeypatch.setattr(pipeline, "_stage", stage)
    with database.connect() as conn, ArtifactStore(tmp_path / "artifacts") as store:
        register_mission(conn, mission, (ROOT / "config/discovery/mission.v1.json").read_bytes())

        def save(value):
            return store.put(io.BytesIO(canonical(value)), max_bytes=4096)

        jobs = []
        # Null/boolean/string progress cannot masquerade as a numeric pending
        # count or cause a SQL cast failure. None here means no progress event.
        for number, pending in enumerate([None, "62", True, {}, -1, 0, 62]):
            state = save(
                {
                    "parser_version": "catalog-parser-v5",
                    "mission_id": str(mission),
                    "bootstrap_sha256": f"{number:064x}",
                    "started_at": datetime.now(UTC).isoformat(),
                }
            )
            event = save({"error": "synthetic old metadata", "page": {"candidates": []}})
            result = save(
                {"committed_frontier_ref": state.ref, "event_ref": event.ref, "pending": 4}
            )
            job = JobQueue(conn).enqueue(
                JobEnvelope(
                    schema_version="1.0",
                    job_id=uuid4(),
                    job_type="catalog_search",
                    payload_ref=state.ref,
                    input_fingerprint=state.sha256,
                    mission_id=mission,
                    available_at=datetime.now(UTC),
                )
            )
            claim = JobQueue(conn).claim("partial-preview-test", job_types=["catalog_search"])
            assert claim.job_id == job
            JobQueue(conn).finish(claim.job_id, claim.lease_token, result_ref=result.ref)
            if pending is not None:
                _audit(
                    conn,
                    job,
                    "discovery.catalog_preview_progress",
                    {
                        "source_policy_sha256": policy_hash,
                        "pending_candidates": pending,
                        "captured_candidate_ids": [],
                    },
                )
            jobs.append(job)
        args = (None, ROOT, {}, tmp_path, [], mission, 24, 1, store, conn)
        report, _, _, rows = pipeline.catalog_checkpoints(*args)
        assert rows[0]["id"] == jobs[-1]
        assert report["bootstrap_sha256"] == f"{6:064x}"
        assert stages == ["catalog-enqueue", "catalog-work"]
        _audit(
            conn,
            jobs[-1],
            "discovery.catalog_preview_enqueued",
            {
                "source_policy_sha256": policy_hash,
                "ingestion_jobs": [],
            },
        )
        assert pipeline.catalog_checkpoints(*args)[3][0]["id"] == jobs[0]
        # A different policy must independently re-evaluate metadata; old
        # scheduling progress neither skips candidates nor grants permission.
        assert (
            pipeline.catalog_checkpoints(*args, source_policy_sha256="f" * 64)[3][0]["id"]
            == jobs[0]
        )


def test_preview_replays_saved_bootstrap_after_configuration_changes(
    database, acquisition_binary, tmp_path, monkeypatch
):
    """Actual Go replay rejects a replacement bootstrap, with no network inputs."""
    from bizdar.platform.config import load_config

    config = load_config(ROOT / "config/runtime.toml")
    monkeypatch.setattr(
        pipeline,
        "load_config",
        lambda path: SimpleNamespace(
            storage=SimpleNamespace(min_free_bytes=0, min_free_ratio=0),
            limits=config.limits,
            data_directory="data",
        ),
    )
    monkeypatch.setattr(
        pipeline, "service_environment", lambda *args: {"BIZDAR_DATABASE_URL": database.dsn}
    )
    monkeypatch.setattr(pipeline, "crawler_binary", lambda root: acquisition_binary)
    bootstrap = json.loads((ROOT / "config/catalog-bootstrap/roots.v1.json").read_bytes())
    next(root for root in bootstrap["roots"] if root["family"] == "ckan")["publisher"] = (
        "Synthetic saved publisher"
    )
    frozen = canonical(bootstrap)

    def checkpoints(binary, root, environment, folder, common, mission, pages, count, store, conn):
        saved = store.put(io.BytesIO(frozen), max_bytes=1 << 20)
        report = {
            "version": "catalog-run-v1",
            "parser_version": "catalog-parser-v4",
            "mission_id": str(mission),
            "bootstrap_sha256": saved.sha256,
            "started_at": datetime.now(UTC).isoformat(),
            "completed_at": datetime.now(UTC).isoformat(),
            "events": [],
            "pending": 0,
            "stop_reason": "reachable_frontier_exhausted",
        }
        path = folder / "catalog.json"
        path.write_bytes(canonical(report))
        return report, path, 0, []

    monkeypatch.setattr(pipeline, "catalog_checkpoints", checkpoints)
    report = pipeline.acquire(ROOT, tmp_path, catalog_jobs=1)
    assert report["captured_distributions"] == 0
    assert report["preview_exit"] == 0
    folder = tmp_path / "data/discovery" / report["run_id"]
    assert (folder / "catalog-bootstrap.json").read_bytes() == frozen
    with database.connect() as conn:
        assert conn.execute("SELECT count(*) AS n FROM budget_reservations").fetchone()["n"] == 0


def test_daily_discovery_restart_does_not_refund_or_enlarge_allowance(database):
    limits = SimpleNamespace(
        requests_per_day=100,
        bytes_per_day=1 << 20,
        search_calls_per_day=10,
        html_per_day=50,
        catalog_per_day=20,
    )
    with database.connect() as conn:
        ident = daily_budget(conn, "automatic-discovery", limits)
        BudgetLedger(conn).reserve(
            BudgetReservation(
                schema_version="1.0",
                reservation_id=uuid4(),
                budget_id=ident,
                request_allowance=5,
                byte_allowance=1024,
                accounting="conservative",
            )
        )
        restarted = daily_budget(
            conn,
            "automatic-discovery",
            SimpleNamespace(
                requests_per_day=1000,
                bytes_per_day=2 << 20,
                search_calls_per_day=100,
                html_per_day=500,
                catalog_per_day=200,
            ),
        )
        assert ident == restarted
        row = conn.execute(
            "SELECT max_requests,max_bytes,requests_committed,bytes_committed "
            "FROM resource_budgets WHERE id=%s",
            (ident,),
        ).fetchone()
        assert row == {
            "max_requests": 100,
            "max_bytes": 1 << 20,
            "requests_committed": 5,
            "bytes_committed": 1024,
        }
        assert conn.execute(
            "SELECT kind_limits FROM resource_budgets WHERE id=%s", (ident,)
        ).fetchone()["kind_limits"] == {"search": 10, "html": 50, "catalog": 20}


def test_concurrent_startup_shares_one_daily_budget(database):
    limits = SimpleNamespace(
        requests_per_day=100,
        bytes_per_day=1 << 20,
        search_calls_per_day=10,
        html_per_day=50,
        catalog_per_day=20,
    )

    def start(_):
        with connect(database.dsn) as conn:
            return daily_budget(conn, "automatic-discovery", limits)

    with ThreadPoolExecutor(max_workers=8) as pool:
        ids = list(pool.map(start, range(8)))
    assert len(set(ids)) == 1
    with database.connect() as conn:
        assert conn.execute("SELECT count(*) AS n FROM resource_budgets").fetchone()["n"] == 1


def test_imported_registry_rows_do_not_count_as_daily_qualified_delivery(database, tmp_path):
    run_id = uuid4()
    with database.connect() as conn:
        conn.execute(
            "INSERT INTO businesses(canonical_name,country) VALUES ('Synthetic import','CA')"
        )
        _audit(conn, run_id, "discovery.acquisition_started", {"state": "acquiring"})
        _audit(
            conn,
            run_id,
            "discovery.acquisition_finished",
            {
                "state": "identity_research_pending",
                "new_business_records": 1,
            },
        )
    progress = WorkbenchData(database.dsn, database.dsn, tmp_path).discovery()
    assert progress["counts"]["business_records"] == 1
    assert progress["mode"] == "continuous" and progress["qualified_count"] == 0
    assert progress["automatic_daily_delivery_active"] is False
    assert progress["latest_acquisition"]["payload"]["state"] == "identity_research_pending"
    assert progress["research_sample"][0]["canonical_name"] == "Synthetic import"
