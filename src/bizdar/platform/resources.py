"""Read-only local resource pressure and conservative artifact-write admission."""

import os
from dataclasses import dataclass
from pathlib import Path


class StoragePressure(OSError):
    """New storage work is held; existing records remain readable."""


@dataclass(frozen=True)
class StoragePolicy:
    min_free_bytes: int = 10 * 1024**3
    min_free_ratio: float = 0.20

    def __post_init__(self):
        if (
            type(self.min_free_bytes) is not int
            or self.min_free_bytes < 0
            or self.min_free_bytes >= 2**64
            or not 0 <= self.min_free_ratio < 1
        ):
            raise ValueError("invalid storage pressure thresholds")


DEFAULT_STORAGE_POLICY = StoragePolicy()


def storage_policy_from_environment(default=DEFAULT_STORAGE_POLICY):
    """Explicit process policy shared with Go; malformed settings fail closed."""
    minimum = os.environ.get("BIZDAR_STORAGE_MIN_FREE_BYTES")
    ratio = os.environ.get("BIZDAR_STORAGE_MIN_FREE_RATIO")
    if minimum is None and ratio is None:
        return default
    if minimum is None or ratio is None or not minimum.isascii() or not minimum.isdecimal():
        raise ValueError("set both storage thresholds to valid nonnegative numbers")
    return StoragePolicy(int(minimum), float(ratio))


def storage_snapshot(target: Path | int, *, policy=None):
    policy = policy if policy is not None else storage_policy_from_environment()
    values = os.fstatvfs(target) if isinstance(target, int) else os.statvfs(target)
    total = values.f_blocks * values.f_frsize
    available = values.f_bavail * values.f_frsize
    if total <= 0 or available < 0:
        raise StoragePressure("Storage availability cannot be verified")
    required = max(policy.min_free_bytes, int(total * policy.min_free_ratio))
    return {
        "total_bytes": total,
        "available_bytes": available,
        "free_percent": round(100 * available / total, 2),
        "minimum_free_bytes": required,
        "new_artifact_writes_held": available < required,
    }


def require_storage(target: Path | int, *, expected_bytes=0, policy=None):
    if type(expected_bytes) is not int or expected_bytes < 0:
        raise ValueError("expected storage bytes must be nonnegative")
    state = storage_snapshot(target, policy=policy)
    if state["available_bytes"] - expected_bytes < state["minimum_free_bytes"]:
        raise StoragePressure(
            "New artifact work paused: storage headroom is below the required floor"
        )
    return state


def host_resources(artifacts: Path):
    import psutil

    try:
        memory = psutil.virtual_memory()
    except (OSError, RuntimeError, psutil.Error):
        memory = None
    try:
        rss = psutil.Process().memory_info().rss
    except (OSError, RuntimeError, psutil.Error):
        rss = None
    try:
        swap_used = psutil.swap_memory().used
    except (OSError, RuntimeError, psutil.Error):
        # Some macOS kernels reject HOST_VM_INFO64. Keep the other measured
        # fields useful and show this missing measurement as unknown, never zero.
        swap_used = None
    # Observe the nearest existing ancestor; never create a directory while monitoring.
    target = artifacts
    while not target.exists() and target != target.parent:
        target = target.parent
    return {
        "artifact_filesystem": storage_snapshot(target),
        "host_memory": {
            "available": memory is not None,
            "total_bytes": memory.total if memory is not None else None,
            "available_bytes": memory.available if memory is not None else None,
            "used_percent": memory.percent if memory is not None else None,
            "swap_used_bytes": swap_used,
        },
        "api_process_rss_bytes": rss,
        "memory_admission_enforced": False,
        "database_volume_measured": False,
    }
