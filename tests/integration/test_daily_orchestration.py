import pytest
from test_daily_delivery import ingest_snapshot as ingest_snapshot
from test_daily_delivery import publish
from test_daily_delivery import repair_prospects as repair_prospects

from bizdar.discovery import daily
from bizdar.platform.config import load_config
from tests.support.paths import ROOT

pytestmark = pytest.mark.integration


@pytest.fixture
def cycle(monkeypatch, database, tmp_path):
    calls = []
    monkeypatch.setattr(daily, "admit_resources", lambda *args: None)
    monkeypatch.setattr(daily, "deliver_current", lambda *args: {"new_deliveries": 0})
    monkeypatch.setattr(daily, "score_sites", lambda *args, **kwargs: {"model_calls": 0})

    def forbidden(*args, **kwargs):
        raise AssertionError("network stages must remain idle")

    for name in ("acquire", "research", "audit_sites"):
        monkeypatch.setattr(daily, name, forbidden)

    def run():
        with database.connect() as conn:
            return daily.run_cycle(
                conn,
                ROOT,
                tmp_path,
                load_config(ROOT / "config/runtime.toml"),
                daily.DailyOptions(),
                lambda **value: calls.append(value.copy()),
            )

    return run, calls


def test_three_existing_prospects_do_not_stop_continuous_research(
    database, runtime_roles, repair_prospects, cycle, monkeypatch
):
    _, entries = repair_prospects
    with runtime_roles.connect("worker") as conn:
        for entry in entries[:3]:
            assert publish(conn, entry)["new_delivery"]
    calls = []
    monkeypatch.setattr(daily, "acquire", lambda *args, **kwargs: None)
    monkeypatch.setattr(daily, "audit_sites", lambda *args, **kwargs: {"processed": 0})

    def research(*args, **kwargs):
        assert kwargs["wait"] is False
        calls.append("research")
        return {"processed": 0, "enqueued": 0}

    monkeypatch.setattr(daily, "research", research)
    run, _ = cycle
    for _ in range(2):
        result = run()
        assert result["state"] == "waiting_for_research_inputs"
        assert result["qualified_today"] == 3
    assert calls == ["research", "research"]


@pytest.mark.parametrize(
    ("lock", "state"),
    [
        ("bizdar.daily_controller", "waiting_for_controller"),
        ("bizdar.identity_research", "waiting_for_existing_work"),
        ("bizdar.site_intelligence", "waiting_for_existing_work"),
    ],
)
def test_controller_waits_for_a_live_database_owner_without_starting_duplicate_work(
    database, cycle, lock, state
):
    run, _ = cycle
    with database.connect() as owner:
        owner.execute("SELECT pg_advisory_lock(hashtext(%s),hashtext(current_database()))", (lock,))
        assert run()["state"] == state


def test_exhausted_shared_budget_holds_before_source_or_network_work(database, cycle):
    run, _ = cycle
    with database.connect() as conn:
        ident = daily.daily_budget(
            conn, "automatic-discovery", load_config(ROOT / "config/runtime.toml").limits
        )
        conn.execute("UPDATE resource_budgets SET max_requests=0 WHERE id=%s", (ident,))
    result = run()
    assert result["state"] == "budget_held"
    assert result["budget"]["requests_remaining"] == 0


def test_stage_failure_retains_audited_hold_and_releases_controller_lock(
    database, cycle, monkeypatch
):
    def unavailable(*args, **kwargs):
        raise OSError("private failure detail")

    monkeypatch.setattr(daily, "score_sites", unavailable)
    run, _ = cycle
    result = run()
    assert result["state"] == "held" and result["error_type"] == "OSError"
    assert "private failure detail" not in str(result)
    with database.connect() as conn:
        assert conn.execute(
            "SELECT pg_try_advisory_lock(hashtext('bizdar.daily_controller'),"
            "hashtext(current_database())) AS acquired"
        ).fetchone()["acquired"]
        assert (
            conn.execute(
                "SELECT payload->>'state' AS state FROM audit_events "
                "WHERE action='discovery.daily_cycle_finished' ORDER BY recorded_at DESC LIMIT 1"
            ).fetchone()["state"]
            == "held"
        )


def test_catalog_failure_does_not_starve_retained_site_work(database, cycle, monkeypatch):
    stages = []

    def unavailable(*args, **kwargs):
        raise OSError("private upstream detail")

    def audit(*args, **kwargs):
        stages.append("audit")
        return {"processed": 0}

    def research(*args, **kwargs):
        assert kwargs["wait"] is False
        stages.append("research")
        return {"processed": 0, "enqueued": 0}

    monkeypatch.setattr(daily, "acquire", unavailable)
    monkeypatch.setattr(daily, "audit_sites", audit)
    monkeypatch.setattr(daily, "research", research)
    run, _ = cycle
    result = run()
    assert result["state"] == "waiting_for_research_inputs"
    assert result["acquisition_held"] == {"error_type": "OSError"}
    assert sorted(stages) == ["audit", "research"]
    assert "private upstream detail" not in str(result)


def test_ready_research_backlog_is_not_reported_as_missing_input(
    database, runtime_roles, repair_prospects, cycle, monkeypatch
):
    from datetime import UTC, datetime, timedelta

    retry = (datetime.now(UTC) + timedelta(seconds=30)).isoformat()
    monkeypatch.setattr(daily, "acquire", lambda *args, **kwargs: None)
    monkeypatch.setattr(daily, "audit_sites", lambda *args, **kwargs: {"processed": 0})
    monkeypatch.setattr(
        daily,
        "research",
        lambda *args, **kwargs: {
            "processed": 0,
            "enqueued": 0,
            "pending_jobs": 12,
            "deferred_searches": 1,
            "next_search_at": retry,
        },
    )
    run, _ = cycle
    result = run()
    assert result["state"] == "batch_limit_reached" and result["batches_completed"] == 2
    assert result["research_pending_jobs"] == 12 and result["research_next_at"] == retry
    assert 15 <= daily.cycle_delay(daily.DailyOptions(), result) <= 30


def test_controller_keeps_model_counts_from_earlier_passes(database, cycle, monkeypatch):
    monkeypatch.setattr(daily, "acquire", lambda *a, **k: None)
    monkeypatch.setattr(daily, "audit_sites", lambda *a, **k: {"processed": 0})
    monkeypatch.setattr(daily, "research", lambda *a, **k: {"processed": 1, "enqueued": 1})
    monkeypatch.setattr(
        daily,
        "score_sites",
        lambda *a, **k: {
            "model_calls": 1,
            "claimed_score_jobs": 1,
            "enqueued": 1,
        },
    )
    run, _ = cycle
    result = run()
    assert result["batches_completed"] == 2
    assert result["intelligence"]["model_calls"] == 4
    assert result["intelligence"]["claimed_score_jobs"] == 4
    assert result["intelligence"]["scoring_passes"] == 4
