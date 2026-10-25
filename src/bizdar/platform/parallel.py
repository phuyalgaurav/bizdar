"""Memory-aware admission for bounded I/O threads; not an OS memory reservation."""

import re
import subprocess
import sys
import threading
from collections import deque
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from dataclasses import asdict, dataclass

GIB = 1 << 30
WORKER_BYTES = 512 << 20
RUNTIME_BYTES = 4 * GIB
HOST_FLOOR = GIB


@dataclass(frozen=True)
class ParallelPlan:
    ram_gb: int
    workers: int
    available_bytes: int
    budget_bytes: int
    runtime_allowance_bytes: int = RUNTIME_BYTES
    worker_allowance_bytes: int = WORKER_BYTES
    model_workers: int = 1
    memory_measurement: str = "psutil"

    def report(self):
        return asdict(self)


def memory_snapshot():
    """Read actual host capacity; use macOS tools if its Mach binding fails."""
    import psutil

    try:
        memory = psutil.virtual_memory()
        return memory.total, memory.available, "psutil"
    except (OSError, RuntimeError, psutil.Error):
        if sys.platform != "darwin":
            raise RuntimeError("Host memory cannot be verified") from None
    try:
        total = int(
            subprocess.run(
                ["/usr/sbin/sysctl", "-n", "hw.memsize"],
                capture_output=True,
                text=True,
                check=True,
                timeout=2,
            ).stdout
        )
        raw = subprocess.run(
            ["/usr/bin/vm_stat"], capture_output=True, text=True, check=True, timeout=2
        ).stdout
        if len(raw) > 65536:
            raise ValueError("oversized memory report")
        page = int(re.search(r"page size of (\d+) bytes", raw)[1])
        free = int(re.search(r"^Pages free:\s+(\d+)\.", raw, re.M)[1])
        inactive = int(re.search(r"^Pages inactive:\s+(\d+)\.", raw, re.M)[1])
        available = (free + inactive) * page
        if page <= 0 or not 0 <= available <= total:
            raise ValueError("invalid memory report")
        return total, available, "vm_stat"
    except (OSError, ValueError, TypeError, subprocess.SubprocessError):
        raise RuntimeError("Host memory cannot be verified") from None


def parallel_plan(ram_gb=16, workers=8):
    """Leave model/runtime room, clamp to physical RAM and current free headroom.

    Allowances size the pool, not a promise about RSS of Docker or native K2.
    Recompute before each dispatch window so a busy host reduces concurrency.
    """
    if type(ram_gb) is not int or not 5 <= ram_gb <= 256:
        raise ValueError("RAM budget must be an integer between 5 and 256 GiB")
    if type(workers) is not int or not 1 <= workers <= 8:
        raise ValueError("workers must be an integer between 1 and 8")
    total, available, measurement = memory_snapshot()
    budget = min(ram_gb * GIB, total)
    count = min(
        workers,
        (budget - RUNTIME_BYTES) // WORKER_BYTES,
        (available - HOST_FLOOR) // WORKER_BYTES,
    )
    if count < 1:
        raise RuntimeError("Parallel work held for available memory")
    return ParallelPlan(ram_gb, int(count), available, budget, memory_measurement=measurement)


class WorkBudget:
    """One executor and fair admission queue shared by all I/O stages in a batch."""

    def __init__(self, ram_gb=16, workers=8):
        self.ram_gb, self.limit = ram_gb, workers
        self.plan = parallel_plan(ram_gb, workers)
        self.capacity = min(workers, (self.plan.budget_bytes - RUNTIME_BYTES) // WORKER_BYTES)
        self.executor = ThreadPoolExecutor(
            max_workers=self.capacity, thread_name_prefix="bizdar-io"
        )
        self.condition = threading.Condition(threading.RLock())
        self.waiters = deque()
        self.active = self.peak_in_flight = self.submitted_tasks = 0

    def submit(self, owner, function, value):
        with self.condition:
            if owner not in self.waiters:
                self.waiters.append(owner)
            if self.waiters[0] is not owner or self.active >= self.capacity:
                return None
        plan = parallel_plan(self.ram_gb, self.limit)
        with self.condition:
            self.plan = plan
            if self.waiters[0] is not owner or self.active >= plan.workers:
                return None
            self.waiters.popleft()
            self.active += 1
            self.peak_in_flight = max(self.active, self.peak_in_flight)
            self.submitted_tasks += 1
            try:
                future = self.executor.submit(function, value)
            except BaseException:
                self.release()
                raise
            future.add_done_callback(lambda _: self.release())
            return future

    def release(self):
        with self.condition:
            self.active -= 1
            self.condition.notify_all()

    def withdraw(self, owner):
        with self.condition:
            if owner in self.waiters:
                self.waiters.remove(owner)
            self.condition.notify_all()

    def wait_for_capacity(self):
        with self.condition:
            self.condition.wait(timeout=0.1)

    def report(self):
        with self.condition:
            return {
                **self.plan.report(),
                "peak_in_flight": self.peak_in_flight,
                "submitted_tasks": self.submitted_tasks,
                "active": self.active,
            }

    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.executor.shutdown(wait=True, cancel_futures=True)


class BoundedPool:
    """Completion-driven I/O with no executor backlog; optionally borrow one budget."""

    def __init__(self, ram_gb=16, workers=8, *, io_budget=None):
        parallel_plan(ram_gb, workers)
        if io_budget is not None and io_budget.ram_gb != ram_gb:
            raise ValueError("shared worker budget has a different RAM limit")
        self.budget = io_budget or WorkBudget(ram_gb, workers)
        self.owns_budget = io_budget is None
        self.capacity = min(workers, self.budget.capacity)
        self.owner = object()
        self.peak_in_flight = self.submitted_tasks = 0
        self.futures = set()

    @property
    def plan(self):
        return self.budget.plan

    def __enter__(self):
        return self

    def imap(self, function, items, *, stop=lambda: False, limit=None):
        """Yield completions immediately and refill freed slots before the slowest job.

        Stop prevents new dispatch; all accepted work still drains. The optional
        limit bounds this stage's outstanding tasks against a remaining quota.
        """
        iterator, pending, exhausted = iter(items), set(), False
        held_item = None
        have_item = False
        try:
            while pending or not exhausted:
                if stop():
                    exhausted = True
                    self.budget.withdraw(self.owner)
                allowed = min(self.capacity, limit() if limit else self.capacity)
                while not exhausted and len(pending) < allowed:
                    if not have_item:
                        try:
                            held_item = next(iterator)
                            have_item = True
                        except StopIteration:
                            exhausted = True
                            break
                    future = self.budget.submit(self.owner, function, held_item)
                    if future is None:
                        break
                    have_item = False
                    pending.add(future)
                    self.futures.add(future)
                    self.submitted_tasks += 1
                    self.peak_in_flight = max(self.peak_in_flight, len(pending))
                if len(pending) >= allowed:
                    self.budget.withdraw(self.owner)
                if not pending:
                    if exhausted or allowed == 0:
                        break
                    self.budget.wait_for_capacity()
                    continue
                done, _ = wait(pending, timeout=0.1, return_when=FIRST_COMPLETED)
                for future in done:
                    pending.remove(future)
                    yield future.result()
        finally:
            self.budget.withdraw(self.owner)
            if pending:
                wait(pending)

    def window(self, function, items):
        values = list(items)
        if len(values) > parallel_plan(self.budget.ram_gb, self.capacity).workers:
            raise ValueError("dispatch exceeds the admitted worker window")
        # Compatibility for callers needing input order, while sharing admission.
        results = self.imap(lambda pair: (pair[0], function(pair[1])), enumerate(values))
        return [value for _, value in sorted(results)]

    def report(self):
        return {
            **self.plan.report(),
            "peak_in_flight": self.peak_in_flight,
            "submitted_tasks": self.submitted_tasks,
            "shared_budget": not self.owns_budget,
        }

    def __exit__(self, *args):
        self.budget.withdraw(self.owner)
        if self.futures:
            wait(self.futures)
        if self.owns_budget:
            self.budget.__exit__(*args)
