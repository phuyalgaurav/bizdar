import io
import os

import pytest

from bizdar.recovery.sealed import (
    CHUNK,
    HEADER_BYTES,
    MAGIC,
    initialize_key,
    publish_sealed,
    read_key,
    seal,
    unseal,
)


@pytest.mark.parametrize(
    "body", [b"", b"a", os.urandom(CHUNK * 2 + 333)], ids=["empty", "one-byte", "multi-chunk"]
)
def test_authenticated_stream_roundtrip_and_limits(body):
    key = os.urandom(32)
    output = io.BytesIO()
    seal(io.BytesIO(body), output, key)
    encrypted = output.getvalue()
    assert b"".join(unseal(io.BytesIO(encrypted), key, max_bytes=len(body))) == body
    with pytest.raises(ValueError, match="authentication"):
        list(unseal(io.BytesIO(encrypted), os.urandom(32), max_bytes=len(body)))
    for truncated in (encrypted[:-1], encrypted[:HEADER_BYTES], encrypted[:-21]):
        with pytest.raises(ValueError):
            list(unseal(io.BytesIO(truncated), key, max_bytes=len(body)))
    with pytest.raises(ValueError, match="after authenticated end"):
        list(unseal(io.BytesIO(encrypted + b"extra"), key, max_bytes=len(body)))
    if body:
        with pytest.raises(ValueError, match="byte limit"):
            list(unseal(io.BytesIO(encrypted), key, max_bytes=len(body) - 1))
        corrupted = bytearray(encrypted)
        corrupted[HEADER_BYTES + 6] ^= 1
        with pytest.raises(ValueError):
            list(unseal(io.BytesIO(corrupted), key, max_bytes=len(body)))


def test_private_key_and_create_only_publication(tmp_path):
    tmp_path.chmod(0o700)
    key_file = tmp_path / "key"
    initialize_key(key_file)
    key = read_key(key_file)
    initialize_key(key_file)
    assert read_key(key_file) == key
    target = tmp_path / "backup.sealed"
    publish_sealed(io.BytesIO(b"private test record"), target, key)
    assert target.stat().st_mode & 0o777 == 0o600
    original = target.read_bytes()
    with pytest.raises(FileExistsError):
        publish_sealed(io.BytesIO(b"new data"), target, key)
    assert target.read_bytes() == original
    assert not list(tmp_path.glob(".sealing-*"))
    key_file.chmod(0o644)
    with pytest.raises(ValueError, match="private"):
        read_key(key_file)


def test_short_header_and_invalid_frame_are_rejected():
    key = os.urandom(32)
    for data in (b"", b"invalid", MAGIC + b"0" * 8 + b"\x02\x00\x00\x00\x10"):
        with pytest.raises(ValueError):
            list(unseal(io.BytesIO(data), key, max_bytes=10))


def test_chunk_reordering_and_impossible_frame_length_are_rejected():
    import struct

    key, encrypted = os.urandom(32), io.BytesIO()
    seal(io.BytesIO(os.urandom(CHUNK + 1)), encrypted, key)
    body = encrypted.getvalue()
    first_end = HEADER_BYTES + 5 + CHUNK + 16
    second_end = first_end + 5 + 1 + 16
    reordered = (
        body[:HEADER_BYTES]
        + body[first_end:second_end]
        + body[HEADER_BYTES:first_end]
        + body[second_end:]
    )
    with pytest.raises(ValueError, match="authentication"):
        list(unseal(io.BytesIO(reordered), key, max_bytes=CHUNK + 1))
    impossible = body[:HEADER_BYTES] + struct.pack(">BI", 0, CHUNK + 17)
    with pytest.raises(ValueError, match="frame"):
        list(unseal(io.BytesIO(impossible), key, max_bytes=CHUNK * 100))


def test_streamed_artifact_copy_checks_hash_and_byte_budget(tmp_path):
    import hashlib

    from bizdar.platform.artifacts import ArtifactIntegrityError, ArtifactStore

    body = os.urandom(CHUNK + 11)
    with ArtifactStore(tmp_path) as store:
        artifact = store.put(io.BytesIO(body), max_bytes=len(body))
        target = io.BytesIO()
        assert store.copy_to(artifact.sha256, target, max_bytes=len(body)) == artifact
        assert hashlib.sha256(target.getvalue()).hexdigest() == artifact.sha256
        with pytest.raises(ValueError, match="byte limit"):
            store.copy_to(artifact.sha256, io.BytesIO(), max_bytes=10)
        path = tmp_path / artifact.path
        path.chmod(0o600)
        path.write_bytes(b"corrupt")
        with pytest.raises(ArtifactIntegrityError, match="checksum"):
            store.copy_to(artifact.sha256, io.BytesIO(), max_bytes=len(body))
