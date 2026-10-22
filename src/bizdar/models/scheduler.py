"""One inference thread, bounded FIFO queues, alternating schema/service turns."""

import math
import threading
import time
from collections import deque
from concurrent.futures import Future, TimeoutError

from bizdar.models.decisions import DecisionRequest, validate_response
from bizdar.models.k2 import ModelBusyError
from bizdar.models.schema import DecisionBackend

CLASSES = ("schema", "service")


class InferenceScheduler:
    def __init__(self, backend: DecisionBackend, *, per_class: int = 4, timeout: float = 10):
        if type(per_class) is not int or not 1 <= per_class <= 16:
            raise ValueError("per-class queue bound must be 1..16")
        if type(timeout) not in {int, float} or not math.isfinite(timeout) or not 0 < timeout <= 30:
            raise ValueError("inference wait timeout must be finite and 0..30 seconds")
        self.backend, self.per_class, self.timeout = backend, per_class, timeout
        self._condition = threading.Condition()
        self._queues = {name: deque() for name in CLASSES}
        self._next, self._active, self._closed = 0, None, False
        self._counts = {"completed": 0, "failed": 0, "rejected": 0, "expired": 0}
        self._thread = threading.Thread(target=self._run, name="bizdar-inference", daemon=True)
        self._thread.start()

    def _wait_budget(self, timeout):
        if timeout is not None and (
            type(timeout) not in {int, float} or not math.isfinite(timeout) or timeout <= 0
        ):
            raise ValueError("response timeout must be finite and positive")
        return self.timeout if timeout is None else min(timeout, self.timeout)

    def submit(
        self, request: DecisionRequest, *, task_class: str = "service", timeout: float | None = None
    ) -> Future:
        wait = self._wait_budget(timeout)
        # Snapshot mutable caller models before handing work to another thread.
        request = DecisionRequest.model_validate(request.model_dump(mode="json"))
        if task_class not in CLASSES:
            raise ValueError("unknown inference task class")
        with self._condition:
            if self._closed:
                raise RuntimeError("inference scheduler closed")
            queue = self._queues[task_class]
            self._queues[task_class] = queue = deque(item for item in queue if not item[0].done())
            if len(queue) >= self.per_class:
                self._counts["rejected"] += 1
                raise ModelBusyError("inference task-class queue full")
            future = Future()
            queue.append((future, request, time.monotonic() + wait))
            self._condition.notify()
            return future

    def decide(
        self, request: DecisionRequest, *, task_class: str = "service", timeout: float | None = None
    ):
        wait = self._wait_budget(timeout)
        deadline = time.monotonic() + wait
        future = self.submit(request, task_class=task_class, timeout=wait)
        try:
            response = future.result(timeout=max(0, deadline - time.monotonic()))
        except TimeoutError:
            # A backend TimeoutError is a real inference failure, not a queue deadline.
            if future.done():
                response = future.result()
            else:
                with self._condition:
                    if future.cancel():
                        self._queues[task_class] = deque(
                            item for item in self._queues[task_class] if item[0] is not future
                        )
                    # Running inference cannot be preempted; retain its only active slot.
                    self._counts["expired"] += 1
                raise ModelBusyError("inference response deadline exceeded") from None
        # A waiting thread may only resume after both the timeout and a late
        # completion. Future.result can then return success despite its timeout.
        # Enforce the actual response deadline even in that scheduling race.
        if time.monotonic() >= deadline:
            with self._condition:
                self._counts["expired"] += 1
            raise ModelBusyError("inference response deadline exceeded") from None
        return response

    def snapshot(self) -> dict:
        with self._condition:
            return {
                "policy_version": "alternating-inference-v1",
                "closed": self._closed,
                "worker_alive": self._thread.is_alive(),
                "active_class": self._active,
                "queued": {
                    key: sum(not item[0].done() for item in q) for key, q in self._queues.items()
                },
                "per_class_limit": self.per_class,
                "response_timeout_seconds": self.timeout,
                **self._counts,
            }

    def close(self, *, timeout: float = 5) -> bool:
        if not math.isfinite(timeout) or not 0 <= timeout <= 5:
            raise ValueError("shutdown join timeout must be 0..5 seconds")
        with self._condition:
            self._closed = True
            for queue in self._queues.values():
                while queue:
                    future, _, _ = queue.popleft()
                    if not future.done() and future.set_running_or_notify_cancel():
                        future.set_exception(RuntimeError("inference scheduler closed"))
            self._condition.notify_all()
        self._thread.join(timeout=timeout)
        return not self._thread.is_alive()

    def _take(self):
        for offset in range(len(CLASSES)):
            index = (self._next + offset) % len(CLASSES)
            name = CLASSES[index]
            queue = self._queues[name]
            while queue:
                future, request, deadline = queue.popleft()
                if future.done():
                    continue
                if time.monotonic() >= deadline:
                    self._counts["expired"] += 1
                    if future.set_running_or_notify_cancel():
                        future.set_exception(ModelBusyError("queued inference deadline exceeded"))
                    continue
                if not future.set_running_or_notify_cancel():
                    continue
                self._active, self._next = name, (index + 1) % len(CLASSES)
                return future, request
        return None

    def _run(self):
        while True:
            with self._condition:
                if self._closed:
                    return
                item = self._take()
                if item is None:
                    self._condition.wait()
                    continue
            future, request = item
            try:
                response = validate_response(request, self.backend.decide(request))
            except Exception as error:
                future.set_exception(error)
                counter = "failed"
            else:
                future.set_result(response)
                counter = "completed"
            finally:
                with self._condition:
                    self._active = None
                    self._counts[counter] += 1

    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.close()
