import threading
from concurrent.futures import ThreadPoolExecutor

import pytest

from bizdar.models.decisions import DecisionQuestion, DecisionRequest
from bizdar.models.k2 import ModelBusyError
from bizdar.models.scheduler import InferenceScheduler


def request(name):
    return DecisionRequest(
        state=name,
        questions={
            "field": DecisionQuestion(
                type="choice",
                instructions="Choose",
                criteria={"website": "Website", "unknown": "Unknown"},
            )
        },
    )


class BlockFirst:
    def __init__(self, backend):
        self.backend = backend
        self.started, self.release = threading.Event(), threading.Event()
        self.order, self.active, self.max_active = [], 0, 0

    def decide(self, value):
        self.active += 1
        self.max_active = max(self.max_active, self.active)
        self.order.append(value.state)
        if len(self.order) == 1:
            self.started.set()
            if not self.release.wait(3):
                raise RuntimeError("test failed to release first inference")
        try:
            return self.backend.decide(value)
        finally:
            self.active -= 1


def test_fifo_alternating_classes_and_one_active_model_call(backend):
    blocked = BlockFirst(backend)
    with InferenceScheduler(blocked) as scheduler:
        first = scheduler.submit(request("service-0"))
        assert blocked.started.wait(1)
        pending = [scheduler.submit(request(f"service-{i}")) for i in (1, 2)]
        pending += [scheduler.submit(request(f"schema-{i}"), task_class="schema") for i in (1, 2)]
        blocked.release.set()
        for future in [first, *pending]:
            future.result(timeout=2)
        assert blocked.order == ["service-0", "schema-1", "service-1", "schema-2", "service-2"]
        assert blocked.max_active == 1
    assert not scheduler.snapshot()["worker_alive"]


def test_each_task_class_has_reserved_bounded_capacity(backend):
    blocked = BlockFirst(backend)
    with InferenceScheduler(blocked, per_class=1) as scheduler:
        first = scheduler.submit(request("active"))
        assert blocked.started.wait(1)
        queued = scheduler.submit(request("service"))
        with pytest.raises(ModelBusyError, match="queue full"):
            scheduler.submit(request("excess"))
        other = scheduler.submit(request("schema"), task_class="schema")
        assert scheduler.snapshot()["queued"] == {"schema": 1, "service": 1}
        blocked.release.set()
        for future in (first, queued, other):
            future.result(timeout=2)


def test_expired_waiting_call_is_removed_without_execution(backend):
    blocked = BlockFirst(backend)
    with InferenceScheduler(blocked, timeout=0.05) as scheduler:
        first = scheduler.submit(request("active"))
        assert blocked.started.wait(1)
        with pytest.raises(ModelBusyError, match="deadline"):
            scheduler.decide(request("abandoned"))
        assert scheduler.snapshot()["queued"]["service"] == 0
        assert scheduler.snapshot()["expired"] == 1
        blocked.release.set()
        first.result(timeout=1)
        assert blocked.order == ["active"]


def test_late_completed_future_cannot_bypass_absolute_response_deadline(backend, monkeypatch):
    import bizdar.models.scheduler as module

    now = [100.0]
    value = request("late completion")
    response = backend.decide(value)

    class LateFuture:
        def result(self, timeout):
            now[0] += timeout + 0.1  # caller resumes after its wait and a late result
            return response

    with InferenceScheduler(backend, timeout=0.03) as scheduler:
        monkeypatch.setattr(module.time, "monotonic", lambda: now[0])
        monkeypatch.setattr(scheduler, "submit", lambda *args, **kwargs: LateFuture())
        with pytest.raises(ModelBusyError, match="response deadline"):
            scheduler.decide(value)
        assert scheduler.snapshot()["expired"] == 1


def test_queued_future_expiration_is_checked_before_running_model(backend):
    blocked = BlockFirst(backend)
    with InferenceScheduler(blocked, timeout=0.02) as scheduler:
        first = scheduler.submit(request("active"))
        assert blocked.started.wait(1)
        waiting = scheduler.submit(request("expired"))
        threading.Event().wait(0.03)
        blocked.release.set()
        first.result(timeout=1)
        with pytest.raises(ModelBusyError, match="queued inference deadline"):
            waiting.result(timeout=1)
        assert blocked.order == ["active"]


def test_queued_request_is_a_snapshot_and_cancelled_work_is_skipped(backend):
    blocked = BlockFirst(backend)
    with InferenceScheduler(blocked, per_class=1) as scheduler:
        first = scheduler.submit(request("active"))
        assert blocked.started.wait(1)
        cancelled = scheduler.submit(request("cancelled"))
        assert cancelled.cancel()
        value = request("original")
        waiting = scheduler.submit(value)
        value.state = "changed by caller"
        blocked.release.set()
        first.result(timeout=1)
        waiting.result(timeout=1)
        assert blocked.order == ["active", "original"]


def test_invalid_backend_revision_is_rejected_before_delivering_result(backend):
    class WrongRevision:
        def decide(self, value):
            return backend.decide(value).model_copy(update={"model_revision": "0" * 40})

    with InferenceScheduler(WrongRevision()) as scheduler:
        with pytest.raises(ValueError, match="revision"):
            scheduler.decide(request("invalid"))


def test_timed_out_running_inference_retains_slot_until_it_finishes(backend):
    blocked = BlockFirst(backend)
    with InferenceScheduler(blocked, timeout=0.05) as scheduler:
        with ThreadPoolExecutor() as pool:
            running = pool.submit(scheduler.decide, request("active"))
            assert blocked.started.wait(1)
            with pytest.raises(ModelBusyError):
                running.result(timeout=1)
            assert scheduler.snapshot()["active_class"] == "service"
            queued = scheduler.submit(request("next"), task_class="schema")
            blocked.release.set()
            queued.result(timeout=1)
        assert blocked.max_active == 1


@pytest.mark.parametrize("timeout", [0.01, 5])
def test_per_request_deadline_can_shorten_but_cannot_extend_service_limit(backend, timeout):
    blocked = BlockFirst(backend)
    with InferenceScheduler(blocked, timeout=0.05) as scheduler, ThreadPoolExecutor() as pool:
        active = scheduler.submit(request("active"))
        assert blocked.started.wait(1)
        waiting = pool.submit(scheduler.decide, request("expire"), timeout=timeout)
        with pytest.raises(ModelBusyError, match="deadline"):
            waiting.result(timeout=1)
        blocked.release.set()
        active.result(timeout=1)
        assert blocked.order == ["active"]


def test_shutdown_rejects_pending_and_never_starts_another_inference(backend):
    blocked = BlockFirst(backend)
    scheduler = InferenceScheduler(blocked)
    first = scheduler.submit(request("active"))
    assert blocked.started.wait(1)
    waiting = scheduler.submit(request("pending"))
    assert not scheduler.close(timeout=0)
    with pytest.raises(RuntimeError, match="closed"):
        waiting.result(timeout=1)
    with pytest.raises(RuntimeError, match="closed"):
        scheduler.submit(request("after-shutdown"))
    blocked.release.set()
    first.result(timeout=1)
    assert scheduler.close(timeout=1)
    assert blocked.order == ["active"]


@pytest.mark.parametrize(
    "error", [ValueError("bad response"), RuntimeError("outage"), TimeoutError("backend timeout")]
)
def test_failure_is_returned_and_scheduler_recovers(backend, error):
    class FailOnce:
        def decide(self, value):
            if value.state == "fail":
                raise error
            return backend.decide(value)

    with InferenceScheduler(FailOnce()) as scheduler:
        with pytest.raises(type(error), match=str(error)):
            scheduler.decide(request("fail"))
        assert scheduler.decide(request("recover")).answers["field"].selected == "website"


@pytest.mark.parametrize(
    "kwargs", [{"per_class": 0}, {"per_class": True}, {"timeout": float("nan")}, {"timeout": 31}]
)
def test_invalid_scheduler_limits_rejected(backend, kwargs):
    with pytest.raises(ValueError):
        InferenceScheduler(backend, **kwargs)
