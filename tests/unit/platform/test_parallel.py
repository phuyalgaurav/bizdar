import threading
from types import SimpleNamespace

import psutil
import pytest

from bizdar.platform.parallel import GIB, BoundedPool, parallel_plan


@pytest.fixture
def memory(monkeypatch):
    value = SimpleNamespace(total=24 * GIB, available=12 * GIB)
    monkeypatch.setattr(psutil, "virtual_memory", lambda: value)
    return value


def test_ram_budget_and_available_memory_both_limit_threads(memory):
    assert parallel_plan(16).workers == 8
    assert parallel_plan(5).workers == 2
    memory.available = 2 * GIB
    assert parallel_plan(16).workers == 2
    memory.total = 5 * GIB
    memory.available = 12 * GIB
    assert parallel_plan(16).workers == 2
    memory.available = GIB
    with pytest.raises(RuntimeError, match="held for available memory"):
        parallel_plan(16)


@pytest.mark.parametrize("ram,workers", [(0, 8), (True, 8), (16, 0), (16, 9), (16, True)])
def test_invalid_limits_are_rejected(ram, workers):
    with pytest.raises(ValueError):
        parallel_plan(ram, workers)


def test_threads_overlap_and_all_results_are_joined_after_failure(memory):
    barrier = threading.Barrier(3)
    seen = set()
    lock = threading.Lock()

    def work(value):
        with lock:
            seen.add(threading.get_ident())
        barrier.wait(timeout=3)
        if value == 1:
            raise ValueError("failed worker")
        return value

    with BoundedPool(16, 3) as pool:
        with pytest.raises(ValueError, match="failed worker"):
            pool.window(work, range(3))
        assert len(seen) == 3
        assert pool.report()["peak_in_flight"] == 3
        assert pool.window(lambda n: n * 2, [2, 3]) == [4, 6]


def test_memory_is_rechecked_and_dispatch_has_no_unbounded_backlog(memory):
    with BoundedPool(16, 8) as pool:
        memory.available = 2 * GIB
        assert pool.window(lambda n: n, [1, 2]) == [1, 2]
        assert pool.plan.workers == 2
        with pytest.raises(ValueError, match="exceeds"):
            pool.window(lambda n: n, range(3))
        memory.available = GIB
        with pytest.raises(RuntimeError, match="held"):
            pool.window(lambda n: n, [1])


def test_macos_syscall_failure_uses_measured_fallback_and_bad_output_holds(monkeypatch):
    from bizdar.platform import parallel

    def failed():
        raise RuntimeError("Mach call failed")

    monkeypatch.setattr(psutil, "virtual_memory", failed)
    monkeypatch.setattr(parallel, "sys", SimpleNamespace(platform="darwin"))
    report = (
        "Mach Virtual Memory Statistics: (page size of 16384 bytes)\n"
        "Pages free: 65536.\nPages inactive: 327680.\n"
    )
    monkeypatch.setattr(
        parallel.subprocess,
        "run",
        lambda args, **kwargs: SimpleNamespace(
            stdout=str(24 * GIB) if args[0].endswith("sysctl") else report
        ),
    )
    plan = parallel_plan(16)
    assert plan.memory_measurement == "vm_stat" and plan.available_bytes == 6 * GIB
    report = "incomplete report"
    with pytest.raises(RuntimeError, match="cannot be verified"):
        parallel_plan(16)


def test_controller_overlaps_research_with_audit_and_model_under_one_thread_budget(
    memory, monkeypatch
):
    from bizdar.discovery import daily

    barrier = threading.Barrier(2)
    calls = []

    def identities(*args, **kwargs):
        calls.append(("research", kwargs["workers"]))
        barrier.wait(timeout=3)
        return {"processed": 1}

    def audits(*args, **kwargs):
        calls.append(("audit", kwargs["workers"]))
        barrier.wait(timeout=3)
        return {"processed": 1}

    monkeypatch.setattr(daily, "research", identities)
    monkeypatch.setattr(daily, "audit_sites", audits)
    monkeypatch.setattr(daily, "deliver_current", lambda *args: {"new_deliveries": 0})
    monkeypatch.setattr(daily, "score_sites", lambda *args, **kwargs: {"model_calls": 1})
    result = daily.run_batch(
        None, None, daily.DailyOptions(workers=6), research_size=3, audit_size=3
    )
    assert sorted(calls) == [("audit", 6), ("research", 6)]
    assert result["parallel"]["stages_overlap"]
    assert result["intelligence"]["model_calls"] == 1


def test_single_worker_controller_remains_serial(memory, monkeypatch):
    from bizdar.discovery import daily

    calls = []
    monkeypatch.setattr(daily, "research", lambda *a, **k: calls.append("research") or {})
    monkeypatch.setattr(
        daily, "audit_sites", lambda *a, **k: calls.append("audit") or {"processed": 0}
    )
    monkeypatch.setattr(
        daily, "deliver_current", lambda *a: calls.append("deliver") or {"new_deliveries": 0}
    )
    monkeypatch.setattr(daily, "score_sites", lambda *a, **k: calls.append("score") or {})
    result = daily.run_batch(
        None, None, daily.DailyOptions(workers=1), research_size=1, audit_size=1
    )
    assert calls == ["audit", "deliver", "score", "research"]
    assert not result["parallel"]["stages_overlap"]


def test_controller_continues_ready_work_without_the_idle_five_minute_pause():
    from datetime import UTC, datetime, timedelta

    from bizdar.discovery.daily import DailyOptions, cycle_delay

    options = DailyOptions()
    now = datetime.now(UTC)
    assert (
        cycle_delay(options, {"state": "batch_limit_reached", "last_researched_businesses": 12})
        == 1
    )
    assert cycle_delay(options, {"state": "waiting_for_research_inputs"}) == 300
    ready = {"research_pending_jobs": 3, "research_next_at": now.isoformat()}
    assert cycle_delay(options, ready, now=now) == 1
    ready["research_next_at"] = (now + timedelta(seconds=23)).isoformat()
    assert cycle_delay(options, ready, now=now) == 23
    ready["state"] = "budget_held"
    assert cycle_delay(options, ready, now=now) == 300


def test_fast_completion_refills_while_an_earlier_task_is_still_running(memory):
    release = threading.Event()

    def work(value):
        if value == 0:
            assert release.wait(timeout=3), "third task never got the freed slot"
        elif value == 2:
            release.set()
        return value

    with BoundedPool(16, 2) as pool:
        assert sorted(pool.imap(work, range(3))) == [0, 1, 2]
        assert pool.report()["peak_in_flight"] == 2


def test_shared_budget_lends_idle_stage_slots_without_oversubscription(memory):
    from concurrent.futures import ThreadPoolExecutor

    from bizdar.platform.parallel import WorkBudget

    first_stage_started = threading.Event()
    second_stage_started = threading.Event()
    first_stage_done = threading.Event()
    full_second_stage = threading.Event()
    lock = threading.Lock()
    active = second_active = peak = 0

    def first(_):
        nonlocal active, peak
        with lock:
            active += 1
            peak = max(peak, active)
        first_stage_started.set()
        assert second_stage_started.wait(timeout=3)
        with lock:
            active -= 1
        first_stage_done.set()

    def second(value):
        nonlocal active, second_active, peak
        with lock:
            active += 1
            second_active += 1
            peak = max(peak, active)
            if second_active == 4:
                full_second_stage.set()
        second_stage_started.set()
        assert first_stage_done.wait(timeout=3)
        assert full_second_stage.wait(timeout=3), "idle first-stage capacity was not borrowed"
        with lock:
            active -= 1
            second_active -= 1
        return value

    with WorkBudget(16, 4) as budget:
        with BoundedPool(16, 4, io_budget=budget) as a, BoundedPool(16, 4, io_budget=budget) as b:
            with ThreadPoolExecutor(max_workers=2) as callers:
                one = callers.submit(lambda: list(a.imap(first, [None])))
                assert first_stage_started.wait(timeout=3)
                two = callers.submit(lambda: list(b.imap(second, range(4))))
                one.result(timeout=5)
                assert sorted(two.result(timeout=5)) == list(range(4))
        assert peak == budget.report()["peak_in_flight"] == 4
        assert budget.report()["active"] == 0


def test_stream_stop_drains_only_accepted_work_and_releases_admission(memory):
    from bizdar.platform.parallel import WorkBudget

    stop = threading.Event()
    with WorkBudget(16, 2) as budget:
        with BoundedPool(16, 2, io_budget=budget) as pool:
            seen = []
            for value in pool.imap(lambda n: n, range(20), stop=stop.is_set):
                seen.append(value)
                stop.set()
            assert 1 <= len(seen) <= 2
        with BoundedPool(16, 2, io_budget=budget) as pool:
            assert list(pool.imap(lambda n: n, [99])) == [99]
        assert budget.report()["active"] == 0


def test_verified_capture_reaches_scoring_before_slow_research_finishes(memory, monkeypatch):
    from bizdar.discovery import daily

    captured = threading.Event()
    scored = threading.Event()
    budgets = []
    score_calls = []

    def identities(*args, **kwargs):
        budgets.append(kwargs["io_budget"])
        captured.set()
        kwargs["on_result"]({"outcome": "verified"})
        assert scored.wait(timeout=3), "model stage waited for the slower research batch"
        return {"processed": 1}

    def audits(*args, **kwargs):
        budgets.append(kwargs["io_budget"])
        return {"processed": 0, "attempted": 0, "results": []}

    def scoring(*args, **kwargs):
        score_calls.append(kwargs["businesses"])
        if captured.is_set():
            scored.set()
            return {"model_calls": 1, "claimed_score_jobs": 1}
        return {"model_calls": 0, "claimed_score_jobs": 0}

    monkeypatch.setattr(daily, "research", identities)
    monkeypatch.setattr(daily, "audit_sites", audits)
    monkeypatch.setattr(daily, "score_sites", scoring)
    monkeypatch.setattr(daily, "deliver_current", lambda *a: {"new_deliveries": 0})
    result = daily.run_batch(
        None, None, daily.DailyOptions(workers=4), research_size=2, audit_size=2
    )
    assert scored.is_set()
    assert len(set(map(id, budgets))) == 1
    assert result["intelligence"]["claimed_score_jobs"] <= 2
    assert all(1 <= n <= 2 for n in score_calls)


def test_repeated_capture_notifications_do_not_expand_model_or_audit_quotas(memory, monkeypatch):
    from bizdar.discovery import daily

    initial = threading.Event()
    consumed = threading.Event()
    audit_sizes, score_sizes = [], []

    def identities(*args, **kwargs):
        assert initial.wait(timeout=3)
        for _ in range(3):
            kwargs["on_result"]({"outcome": "verified"})
        assert consumed.wait(timeout=3)
        return {"processed": 3}

    def audits(*args, **kwargs):
        audit_sizes.append(kwargs["businesses"])
        return {"processed": 1, "attempted": 1, "results": [], "confirmed_faults": 1}

    def scoring(*args, **kwargs):
        score_sizes.append(kwargs["businesses"])
        initial.set()
        consumed.set()
        return {"model_calls": kwargs["businesses"], "claimed_score_jobs": kwargs["businesses"]}

    monkeypatch.setattr(daily, "research", identities)
    monkeypatch.setattr(daily, "audit_sites", audits)
    monkeypatch.setattr(daily, "score_sites", scoring)
    monkeypatch.setattr(daily, "deliver_current", lambda *a: {"new_deliveries": 0})
    result = daily.run_batch(
        None, None, daily.DailyOptions(workers=4), research_size=3, audit_size=1
    )
    assert audit_sizes == [1] and score_sizes == [2]
    assert result["intelligence"]["model_calls"] == 2
    assert result["audit"]["attempted"] == 1


def test_cycle_merges_actual_model_work_instead_of_overwriting_with_an_empty_last_pass():
    from bizdar.discovery.daily import merge_intelligence

    first = merge_intelligence({}, {"model_calls": 2, "claimed_score_jobs": 2, "enqueued": 2})
    batch = merge_intelligence({}, {"model_calls": 1, "claimed_score_jobs": 1, "enqueued": 1})
    batch = merge_intelligence(batch, {"model_calls": 0, "claimed_score_jobs": 0, "enqueued": 0})
    whole = merge_intelligence(first, batch)
    whole = merge_intelligence(whole, {"model_calls": 0, "score_queue": {"pending": 0}})
    assert whole["model_calls"] == whole["claimed_score_jobs"] == whole["enqueued"] == 3
    assert whole["scoring_passes"] == 4
    assert whole["score_queue"] == {"pending": 0}


def test_old_audit_wave_leaves_capacity_for_a_fresh_capture(memory, monkeypatch):
    from bizdar.discovery import daily

    first_wave = threading.Event()
    checked_fresh = threading.Event()
    sizes = []

    def research(*args, **kwargs):
        assert first_wave.wait(timeout=3)
        kwargs["on_result"]({"outcome": "verified"})
        assert checked_fresh.wait(timeout=3), "fresh capture waited behind the full audit backlog"
        return {"processed": 1}

    def audit(*args, **kwargs):
        sizes.append(kwargs["businesses"])
        if len(sizes) == 1:
            first_wave.set()
        else:
            checked_fresh.set()
        return {"processed": kwargs["businesses"], "attempted": kwargs["businesses"], "results": []}

    monkeypatch.setattr(daily, "research", research)
    monkeypatch.setattr(daily, "audit_sites", audit)
    monkeypatch.setattr(daily, "score_sites", lambda *a, **k: {"claimed_score_jobs": 0})
    monkeypatch.setattr(daily, "deliver_current", lambda *a: {"new_deliveries": 0})
    result = daily.run_batch(
        None, None, daily.DailyOptions(workers=4), research_size=2, audit_size=50
    )
    assert sizes == [4, 4]
    assert result["audit"]["attempted"] == 8
