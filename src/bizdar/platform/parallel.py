"""Memory-aware admission for bounded I/O threads; not an OS memory reservation."""

import re
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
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


class BoundedPool:
    """At most one window of tasks is submitted; no unbounded executor backlog."""

    def __init__(self, ram_gb=16, workers=8):
        self.ram_gb = ram_gb
        self.peak_in_flight = self.submitted_tasks = 0
        self.plan = parallel_plan(ram_gb, workers)
        self.capacity = self.plan.workers
        self.executor = ThreadPoolExecutor(
            max_workers=self.capacity, thread_name_prefix="bizdar-io"
        )

    def __enter__(self):
        return self

    def window(self, function, items):
        self.plan = parallel_plan(self.ram_gb, self.capacity)
        values = list(items)
        if len(values) > self.plan.workers:
            raise ValueError("dispatch exceeds the admitted worker window")
        # Resolve all futures, including failures, before releasing worker resources.
        self.peak_in_flight = max(self.peak_in_flight, len(values))
        self.submitted_tasks += len(values)
        futures = [self.executor.submit(function, item) for item in values]
        outcomes, errors = [], []
        for future in futures:
            try:
                outcomes.append(future.result())
            except Exception as error:
                errors.append(error)
        if errors:
            raise errors[0]
        return outcomes

    def report(self):
        return {
            **self.plan.report(),
            "peak_in_flight": self.peak_in_flight,
            "submitted_tasks": self.submitted_tasks,
        }

    def __exit__(self, *args):
        self.executor.shutdown(wait=True, cancel_futures=True)
