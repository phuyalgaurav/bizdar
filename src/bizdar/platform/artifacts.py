"""Bounded local artifact storage for a private, service-owned POSIX directory."""

import hashlib
import os
import re
import stat
from dataclasses import dataclass
from pathlib import Path
from typing import BinaryIO
from uuid import uuid4

from bizdar.platform.resources import (
    DEFAULT_STORAGE_POLICY,
    require_storage,
    storage_policy_from_environment,
)


class ArtifactIntegrityError(ValueError):
    """Stored content does not match its declared hash."""


@dataclass(frozen=True)
class Artifact:
    sha256: str
    byte_count: int

    @property
    def path(self) -> str:
        return f"sha256/{self.sha256[:2]}/{self.sha256}"

    @property
    def ref(self) -> str:
        return "urn:sha256:" + self.sha256


class ArtifactStore:
    """Publish complete files with create-only hard links; readers verify every hash.

    Publish bytes before committing database provenance. Never overwrite a digest.
    Keep the directory private: this is not a sandbox for untrusted local writers.
    """

    def __init__(self, root: Path, *, storage_policy=None):
        self._storage_policy = (
            storage_policy
            if storage_policy is not None
            else storage_policy_from_environment(DEFAULT_STORAGE_POLICY)
        )
        root.mkdir(parents=True, exist_ok=True, mode=0o700)
        self._root = os.open(root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)

    def close(self) -> None:
        if self._root >= 0:
            os.close(self._root)
            self._root = -1

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()

    def _directory(self, parent: int, name: str, *, create: bool) -> int:
        if create:
            try:
                os.mkdir(name, mode=0o700, dir_fd=parent)
                os.fsync(parent)
            except FileExistsError:
                pass
        return os.open(name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=parent)

    def _shard(self, digest: str, *, create: bool) -> int:
        if not re.fullmatch(r"[a-f0-9]{64}", digest):
            raise ValueError("invalid artifact digest")
        directory = self._directory(self._root, "sha256", create=create)
        try:
            return self._directory(directory, digest[:2], create=create)
        finally:
            os.close(directory)

    @staticmethod
    def _limit(max_bytes: int) -> None:
        if type(max_bytes) is not int or not 0 <= max_bytes < 2**63 - 1:
            raise ValueError("max_bytes must be a nonnegative integer")

    def read(self, digest: str, *, max_bytes: int) -> bytes:
        self._limit(max_bytes)
        shard = self._shard(digest, create=False)
        try:
            fd = os.open(digest, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=shard)
        finally:
            os.close(shard)
        with os.fdopen(fd, "rb") as stream:
            if not stat.S_ISREG(os.fstat(stream.fileno()).st_mode):
                raise ArtifactIntegrityError("artifact is not a regular file")
            if os.fstat(stream.fileno()).st_size > max_bytes:
                raise ValueError("artifact exceeds byte limit")
            content = stream.read(max_bytes + 1)
        if len(content) > max_bytes:
            raise ValueError("artifact exceeds byte limit")
        if hashlib.sha256(content).hexdigest() != digest:
            raise ArtifactIntegrityError("artifact checksum mismatch")
        return content

    def copy_to(self, digest: str, target: BinaryIO, *, max_bytes: int) -> Artifact:
        """Stream verified immutable bytes to private staging; caller publishes only on success."""
        self._limit(max_bytes)
        shard = self._shard(digest, create=False)
        try:
            fd = os.open(digest, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=shard)
        finally:
            os.close(shard)
        checksum, count = hashlib.sha256(), 0
        with os.fdopen(fd, "rb") as source:
            info = os.fstat(source.fileno())
            if not stat.S_ISREG(info.st_mode):
                raise ArtifactIntegrityError("artifact is not a regular file")
            if info.st_size > max_bytes:
                raise ValueError("artifact exceeds byte limit")
            while block := source.read(min(65536, max_bytes + 1 - count)):
                count += len(block)
                if count > max_bytes:
                    raise ValueError("artifact exceeds byte limit")
                checksum.update(block)
                target.write(block)
        if checksum.hexdigest() != digest:
            raise ArtifactIntegrityError("artifact checksum mismatch")
        return Artifact(digest, count)

    def discard(self, digest: str) -> None:
        """Remove an explicitly expired capture; a missing file makes replay idempotent."""
        try:
            shard = self._shard(digest, create=False)
        except FileNotFoundError:
            return
        try:
            try:
                info = os.stat(digest, dir_fd=shard, follow_symlinks=False)
            except FileNotFoundError:
                return
            if not stat.S_ISREG(info.st_mode):
                raise ArtifactIntegrityError("expired artifact is not a regular file")
            os.unlink(digest, dir_fd=shard)
            os.fsync(shard)
        finally:
            os.close(shard)

    def check_capacity(self, *, max_bytes: int) -> None:
        """Check before expensive acquisition/inference; not a disk-space reservation."""
        self._limit(max_bytes)
        require_storage(self._root, expected_bytes=max_bytes, policy=self._storage_policy)

    def put(self, source: BinaryIO, *, max_bytes: int) -> Artifact:
        # Recheck at write time even when a producer already checked before I/O.
        self.check_capacity(max_bytes=max_bytes)
        name = ".incoming-" + uuid4().hex
        fd = os.open(name, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600, dir_fd=self._root)
        try:
            digest = hashlib.sha256()
            count = 0
            with os.fdopen(fd, "wb") as target:
                while block := source.read(min(65536, max_bytes + 1 - count)):
                    count += len(block)
                    if count > max_bytes:
                        raise ValueError("artifact exceeds byte limit")
                    target.write(block)
                    digest.update(block)
                target.flush()
                os.fchmod(target.fileno(), 0o400)
                os.fsync(target.fileno())
            artifact = Artifact(digest.hexdigest(), count)
            shard = self._shard(artifact.sha256, create=True)
            try:
                try:
                    os.link(name, artifact.sha256, src_dir_fd=self._root, dst_dir_fd=shard)
                except FileExistsError:
                    self.read(artifact.sha256, max_bytes=count)
                os.fsync(shard)
            finally:
                os.close(shard)
            return artifact
        finally:
            os.unlink(name, dir_fd=self._root)
            os.fsync(self._root)
