"""Threaded production coordinators against isolated real PostgreSQL and evidence."""

import threading
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import psutil
import pytest
from test_acquisition_catalogs import acquisition_binary as acquisition_binary
from test_daily_delivery import ingest_snapshot as ingest_snapshot
from test_daily_delivery import repair_prospects as repair_prospects

from bizdar.discovery import research, site_audit
from bizdar.platform.config import load_config
from bizdar.platform.jobs import JobQueue
from bizdar.platform.parallel import GIB
from tests.support.paths import ROOT

pytestmark = pytest.mark.integration


@pytest.fixture
def parallel_runtime(database, tmp_path, acquisition_binary, monkeypatch):
    config = load_config(ROOT / "config/runtime.toml")
    local = SimpleNamespace(
        data_directory=".", storage=config.storage, limits=config.limits, search=config.search
    )
    monkeypatch.setattr(
        psutil, "virtual_memory", lambda: SimpleNamespace(total=24 * GIB, available=12 * GIB)
    )
    for module in (research, site_audit):
        monkeypatch.setattr(module, "load_config", lambda *args: local)
        monkeypatch.setattr(module, "crawler_binary", lambda *args: acquisition_binary)
        monkeypatch.setattr(
            module, "service_environment", lambda *args: {"BIZDAR_DATABASE_URL": database.dsn}
        )
    return tmp_path


def test_parallel_research_claims_distinct_jobs_and_replays_without_transport(
    database, repair_prospects, parallel_runtime, monkeypatch
):
    barrier = threading.Barrier(3)
    original = research.research_once
    threads, handles = set(), set()
    lock = threading.Lock()
    calls = 0

    def work(*args):
        nonlocal calls
        with lock:
            calls += 1
            first_window = calls <= 3
            threads.add(threading.get_ident())
            handles.add(id(args[4]))
        if first_window:
            barrier.wait(timeout=5)
        return original(*args)

    def forbidden(*args, **kwargs):
        pytest.fail("retained identity reuse dispatched transport")

    monkeypatch.setattr(research, "recipe", lambda *args: "b" * 64)
    monkeypatch.setattr(research, "research_once", work)
    monkeypatch.setattr(research, "_stage", forbidden)
    monkeypatch.setattr(research, "capture_site", forbidden)
    result = research.research(ROOT, parallel_runtime, businesses=5, ram_gb=16, workers=3)
    assert result["processed"] == result["reused_sites"] == 5
    assert len({r["business_id"] for r in result["results"]}) == 5
    assert len(threads) == 3 and len(handles) >= 3
    assert result["parallel"]["peak_in_flight"] == 3
    with database.connect() as conn:
        jobs = conn.execute(
            "SELECT status,count(*) AS n FROM jobs WHERE job_type='identity_resolve' "
            "AND extensions->>'identity.recipe_sha256'=%s GROUP BY status",
            ("b" * 64,),
        ).fetchall()
        assert jobs == [{"status": "succeeded", "n": 5}]


def test_parallel_audits_publish_with_separate_connections_and_artifact_handles(
    database, repair_prospects, parallel_runtime, monkeypatch
):
    _, entries = repair_prospects
    measurements = {e["identity"].business_id: e["measurements"] for e in entries}
    barrier = threading.Barrier(3)
    handles, threads = set(), set()
    lock = threading.Lock()

    def collect(store, identity, capture, **kwargs):
        with lock:
            handles.add(id(store))
            threads.add(threading.get_ident())
        barrier.wait(timeout=5)
        return measurements[identity.business_id]

    monkeypatch.setattr(site_audit, "collect_measurements", collect)
    result = site_audit.audit_sites(ROOT, parallel_runtime, businesses=3, ram_gb=16, workers=3)
    assert result["processed"] == 3 and not result["budget_held"]
    assert len(handles) == len(threads) == 3
    assert result["parallel"]["peak_in_flight"] == 3
    with database.connect() as conn:
        assert (
            conn.execute(
                "SELECT count(*) AS n FROM audit_events WHERE action='discovery.site_audited' "
                "AND payload->>'recipe_sha256'<>%s",
                ("a" * 64,),
            ).fetchone()["n"]
            == 3
        )


def test_pending_research_reports_real_queue_deadline_instead_of_idle_sleep(
    database, repair_prospects, parallel_runtime, monkeypatch
):
    store, _ = repair_prospects
    monkeypatch.setattr(research, "recipe", lambda *args: "b" * 64)
    with database.connect() as conn:
        jobs = research.enqueue_research(conn, store, "b" * 64, ["CA"], 2)
        deadlines = conn.execute(
            "UPDATE jobs SET available_at=clock_timestamp()+interval '23 seconds' "
            "WHERE id=ANY(%s::uuid[]) RETURNING available_at",
            (jobs,),
        ).fetchall()
        deadline = min(row["available_at"] for row in deadlines)
    result = research.research(ROOT, parallel_runtime, businesses=1, wait=False, workers=1)
    assert result["processed"] == 0 and result["pending_jobs"] == 2
    assert result["next_work_at"] == deadline.isoformat()


def test_cooldown_does_not_strand_ready_work_behind_the_first_search(
    database, repair_prospects, parallel_runtime, monkeypatch
):
    store, _ = repair_prospects
    monkeypatch.setattr(research, "recipe", lambda *args: "b" * 64)
    with database.connect() as conn:
        jobs = research.enqueue_research(conn, store, "b" * 64, ["CA"], 2)
    original = research.research_once
    deferred = []
    deadline = datetime.now(UTC) + timedelta(minutes=5)

    def work(*args):
        if not deferred:
            with database.connect() as conn:
                queue = JobQueue(conn)
                claim = queue.claim("delayed-search", job_types=["identity_resolve"])
                deferred.append(claim.job_id)
                queue.fail(
                    claim.job_id,
                    claim.lease_token,
                    kind="search_egress_cooldown",
                    retryable=True,
                    available_at=deadline,
                )
            return {"outcome": "deferred", "available_at": deadline.isoformat()}
        return original(*args)

    monkeypatch.setattr(research, "research_once", work)
    result = research.research(ROOT, parallel_runtime, businesses=1, wait=False, workers=1)
    assert result["processed"] == result["reused_sites"] == result["deferred_searches"] == 1
    assert datetime.fromisoformat(result["next_work_at"]) == deadline
    with database.connect() as conn:
        delayed = conn.execute(
            "SELECT status,attempt_count,available_at FROM jobs WHERE id=%s", (deferred[0],)
        ).fetchone()
        assert delayed == {"status": "pending", "attempt_count": 1, "available_at": deadline}
        assert (
            conn.execute(
                "SELECT count(*) n FROM jobs WHERE id=ANY(%s::uuid[]) AND status='succeeded'",
                (jobs,),
            ).fetchone()["n"]
            == 1
        )


def test_research_bounds_repeated_deferrals_even_if_a_worker_keeps_returning_them(
    database, repair_prospects, parallel_runtime, monkeypatch
):
    calls = []
    monkeypatch.setattr(research, "recipe", lambda *args: "b" * 64)

    def deferred(*args):
        calls.append(1)
        return {
            "outcome": "deferred",
            "available_at": (datetime.now(UTC) + timedelta(seconds=30)).isoformat(),
        }

    monkeypatch.setattr(research, "research_once", deferred)
    result = research.research(ROOT, parallel_runtime, businesses=1, wait=False, workers=1)
    assert result["processed"] == 0 and result["deferred_searches"] == len(calls) == 3


def test_research_completion_callback_does_not_wait_for_slowest_worker(
    database, repair_prospects, parallel_runtime, monkeypatch
):
    first = threading.Event()
    release = threading.Event()
    lock = threading.Lock()
    calls = 0
    completed = []
    original = research.research_once

    def work(*args):
        nonlocal calls
        with lock:
            calls += 1
            slow = calls == 1
        if slow:
            first.set()
            assert release.wait(timeout=5), "completed identity was hidden behind a slow worker"
        return original(*args)

    def published(outcome):
        assert first.wait(timeout=5)
        completed.append(outcome["business_id"])
        release.set()

    monkeypatch.setattr(research, "recipe", lambda *args: "b" * 64)
    monkeypatch.setattr(research, "research_once", work)
    result = research.research(ROOT, parallel_runtime, businesses=2, workers=2, on_result=published)
    assert result["processed"] == 2
    assert len(set(completed)) == 2
