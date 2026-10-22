import errno
import io
from types import SimpleNamespace

import pytest

from bizdar.platform import resources
from bizdar.platform.artifacts import ArtifactStore
from bizdar.platform.resources import StoragePolicy, StoragePressure, require_storage


@pytest.mark.parametrize("minimum,ratio", [("100", "0.1"), ("0", "0")])
def test_explicit_process_storage_policy_is_used_by_store(monkeypatch, tmp_path, minimum, ratio):
    monkeypatch.setenv("BIZDAR_STORAGE_MIN_FREE_BYTES", minimum)
    monkeypatch.setenv("BIZDAR_STORAGE_MIN_FREE_RATIO", ratio)
    policy = resources.storage_policy_from_environment()
    assert policy == StoragePolicy(int(minimum), float(ratio))
    with ArtifactStore(tmp_path) as store:
        assert store._storage_policy == policy


@pytest.mark.parametrize(
    "minimum,ratio",
    [
        (None, "0.1"),
        ("100", None),
        ("-1", "0.1"),
        ("100", "nan"),
        ("100", "1"),
        ("100", "-0.1"),
        (str(2**64), "0.1"),
    ],
)
def test_malformed_process_storage_policy_fails_before_creating_store(
    monkeypatch, tmp_path, minimum, ratio
):
    for key, value in (
        ("BIZDAR_STORAGE_MIN_FREE_BYTES", minimum),
        ("BIZDAR_STORAGE_MIN_FREE_RATIO", ratio),
    ):
        monkeypatch.delenv(key, raising=False)
        if value is not None:
            monkeypatch.setenv(key, value)
    with pytest.raises(ValueError):
        ArtifactStore(tmp_path / "must-not-create")
    assert not (tmp_path / "must-not-create").exists()


@pytest.mark.parametrize(
    "available,expected,allowed",
    [(201, 1, True), (200, 1, False), (199, 0, False), (200, 0, True)],
)
def test_disk_floor_accounts_for_the_whole_bounded_write(monkeypatch, available, expected, allowed):
    monkeypatch.setattr(
        resources.os,
        "statvfs",
        lambda _: SimpleNamespace(f_blocks=1000, f_frsize=1, f_bavail=available),
    )
    if allowed:
        assert require_storage("unused", expected_bytes=expected, policy=StoragePolicy(100, 0.2))
    else:
        with pytest.raises(StoragePressure):
            require_storage("unused", expected_bytes=expected, policy=StoragePolicy(100, 0.2))


def test_pressure_holds_new_artifacts_before_reading_input_but_keeps_old_bytes(
    tmp_path, monkeypatch
):
    with ArtifactStore(tmp_path, storage_policy=StoragePolicy(0, 0)) as writer:
        original = writer.put(io.BytesIO(b"retained committed evidence"), max_bytes=100)
    monkeypatch.setattr(
        resources.os,
        "fstatvfs",
        lambda _: SimpleNamespace(f_blocks=1000, f_frsize=1, f_bavail=199),
    )

    class Unread:
        def read(self, _):
            pytest.fail("pressure must be checked before consuming input")

    with ArtifactStore(tmp_path, storage_policy=StoragePolicy(100, 0.2)) as store:
        with pytest.raises(StoragePressure):
            store.put(Unread(), max_bytes=100)
        assert store.read(original.sha256, max_bytes=100) == b"retained committed evidence"
    assert not list(tmp_path.glob(".incoming-*"))


def test_actual_write_error_leaves_no_partial_publication(tmp_path, monkeypatch):
    class Unavailable:
        def read(self, _):
            raise OSError(errno.ENOSPC, "synthetic filesystem exhausted")

    with ArtifactStore(tmp_path, storage_policy=StoragePolicy(0, 0)) as store:
        with pytest.raises(OSError) as error:
            store.put(Unavailable(), max_bytes=100)
        assert error.value.errno == errno.ENOSPC
    assert list(tmp_path.iterdir()) == []


def test_unavailable_swap_keeps_other_resource_measurements_and_reports_unknown(
    tmp_path, monkeypatch
):
    import psutil

    def unsupported():
        raise RuntimeError("host_statistics64 syscall failed")

    monkeypatch.setattr(
        psutil, "virtual_memory", lambda: SimpleNamespace(total=1024, available=512, percent=50)
    )
    monkeypatch.setattr(
        psutil, "Process", lambda: SimpleNamespace(memory_info=lambda: SimpleNamespace(rss=256))
    )
    monkeypatch.setattr(psutil, "swap_memory", unsupported)
    result = resources.host_resources(tmp_path / "not-created")
    assert result["host_memory"]["swap_used_bytes"] is None
    assert result["host_memory"]["total_bytes"] > 0
    assert result["api_process_rss_bytes"] > 0
    assert not (tmp_path / "not-created").exists()


def test_unavailable_memory_probe_keeps_disk_and_independent_swap_measurements(
    tmp_path, monkeypatch
):
    import psutil

    def unsupported():
        raise RuntimeError("host memory syscall failed")

    monkeypatch.setattr(psutil, "virtual_memory", unsupported)
    monkeypatch.setattr(psutil, "Process", unsupported)
    monkeypatch.setattr(psutil, "swap_memory", lambda: SimpleNamespace(used=123))
    result = resources.host_resources(tmp_path)
    assert result["artifact_filesystem"]["total_bytes"] > 0
    assert result["host_memory"] == {
        "available": False,
        "total_bytes": None,
        "available_bytes": None,
        "used_percent": None,
        "swap_used_bytes": 123,
    }
    assert result["api_process_rss_bytes"] is None
