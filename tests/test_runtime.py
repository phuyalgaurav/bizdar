import hashlib
import io
import json
import os
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from uuid import UUID

import pytest
from bizdar.platform.artifacts import ArtifactIntegrityError, ArtifactStore
from bizdar.platform.fingerprints import job_fingerprint

ROOT = Path(__file__).resolve().parents[1]


def test_fingerprint_vectors_and_snapshot_recipe_sensitivity():
    vectors = json.loads((ROOT / "contracts/runtime/fingerprint-vectors.json").read_text())
    for vector in vectors:
        values = {k: v for k, v in vector.items() if k != "expected"}
        for key in ("entity_id", "mission_id"):
            values[key] = UUID(values[key]) if values[key] else None
        assert job_fingerprint(**values) == vector["expected"]
        values["recipe_sha256"] = "0" * 64
        assert job_fingerprint(**values) != vector["expected"]
        values["snapshot_sha256"] = "1" * 64
        assert job_fingerprint(**values) != vector["expected"]


def test_artifact_stream_limits_empty_content_and_cleanup(tmp_path):
    with ArtifactStore(tmp_path) as store:
        empty = store.put(io.BytesIO(b""), max_bytes=0)
        assert store.read(empty.sha256, max_bytes=0) == b""
        with pytest.raises(ValueError, match="byte limit"):
            store.put(io.BytesIO(b"too big"), max_bytes=2)
        assert list(tmp_path.glob(".incoming-*")) == []
        with pytest.raises(ValueError):
            store.read("../outside", max_bytes=10)


def test_artifact_concurrent_publication_and_corruption_detection(tmp_path):
    content = b"same synthetic evidence" * 5000

    def publish(_):
        with ArtifactStore(tmp_path) as store:
            return store.put(io.BytesIO(content), max_bytes=len(content))

    with ThreadPoolExecutor(max_workers=8) as pool:
        artifacts = list(pool.map(publish, range(24)))
    assert len({a.sha256 for a in artifacts}) == 1
    artifact = artifacts[0]
    with ArtifactStore(tmp_path) as store:
        assert store.read(artifact.sha256, max_bytes=len(content)) == content
        with pytest.raises(ValueError, match="byte limit"):
            store.read(artifact.sha256, max_bytes=len(content) - 1)
        path = tmp_path / artifact.path
        path.chmod(0o600)
        path.write_bytes(b"x" * len(content))
        with pytest.raises(ArtifactIntegrityError):
            store.read(artifact.sha256, max_bytes=len(content))
        with pytest.raises(ArtifactIntegrityError):
            store.put(io.BytesIO(content), max_bytes=len(content))
        assert path.read_bytes() == b"x" * len(content)
        assert list(tmp_path.glob(".incoming-*")) == []


def test_artifact_stream_error_does_not_publish(tmp_path):
    class Broken:
        def read(self, _):
            raise OSError("synthetic interrupted stream")

    with ArtifactStore(tmp_path) as store, pytest.raises(OSError, match="interrupted"):
        store.put(Broken(), max_bytes=100)
    assert list(tmp_path.iterdir()) == []


@pytest.mark.parametrize("component", ["sha256", "shard", "file"])
def test_artifact_rejects_symlink_components(tmp_path, component):
    content = b"test"
    digest = hashlib.sha256(content).hexdigest()
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "content").write_bytes(content)
    root = tmp_path / "store"
    root.mkdir()
    if component == "sha256":
        (root / "sha256").symlink_to(outside, target_is_directory=True)
    elif component == "shard":
        (root / "sha256").mkdir()
        (root / "sha256" / digest[:2]).symlink_to(outside, target_is_directory=True)
    else:
        shard = root / "sha256" / digest[:2]
        shard.mkdir(parents=True)
        (shard / digest).symlink_to(outside / "content")
    with ArtifactStore(root) as store:
        with pytest.raises(OSError):
            store.put(io.BytesIO(content), max_bytes=10)
    assert (outside / "content").read_bytes() == content
    assert list(root.glob(".incoming-*")) == []


def test_artifact_rejects_fifo_without_blocking(tmp_path):
    digest = "a" * 64
    shard = tmp_path / "sha256" / digest[:2]
    shard.mkdir(parents=True)
    os.mkfifo(shard / digest)
    with ArtifactStore(tmp_path) as store, pytest.raises(ArtifactIntegrityError):
        store.read(digest, max_bytes=10)
