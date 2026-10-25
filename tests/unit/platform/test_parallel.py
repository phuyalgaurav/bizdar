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
    assert sorted(calls) == [("audit", 3), ("research", 3)]
    assert result["parallel"]["stages_overlap"]
    assert result["intelligence"]["model_calls"] == 1


def test_single_worker_controller_remains_serial(memory, monkeypatch):
    from bizdar.discovery import daily

    calls = []
    monkeypatch.setattr(daily, "research", lambda *a, **k: calls.append("research") or {})
    monkeypatch.setattr(daily, "audit_sites", lambda *a, **k: calls.append("audit") or {})
    monkeypatch.setattr(daily, "deliver_current", lambda *a: calls.append("deliver") or {})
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
