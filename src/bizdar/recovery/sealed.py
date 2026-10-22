"""Bounded authenticated stream encryption with mandatory authenticated end-of-stream.

Each backup derives a separate AES-256 key using HKDF and a random 256-bit salt.
Chunk nonces use an archive-specific prefix and a sequential 32-bit counter.
The final empty AEAD record detects truncation even at an otherwise valid chunk boundary.
"""

import os
import secrets
import struct
from collections.abc import Iterator
from pathlib import Path
from typing import BinaryIO
from uuid import uuid4

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

from bizdar.platform.services import _private_file

MAGIC = b"BIZDAR-SEALED\x00\x01"
CHUNK = 1024 * 1024
HEADER_BYTES = len(MAGIC) + 40


def _cipher(key: bytes, salt: bytes) -> AESGCM:
    if len(key) != 32:
        raise ValueError("sealed stream requires a 256-bit key")
    derived = HKDF(
        algorithm=hashes.SHA256(), length=32, salt=salt, info=b"bizdar-sealed-v1"
    ).derive(key)
    return AESGCM(derived)


def initialize_key(path: Path) -> None:
    """Create once; explicit parent directory must already exist and be private."""
    if path.parent.stat().st_mode & 0o077:
        raise ValueError("key directory must be private")
    _private_file(path, secrets.token_hex(32))
    read_key(path)


def read_key(path: Path) -> bytes:
    value = _private_file(path)
    try:
        key = bytes.fromhex(value)
    except ValueError:
        raise ValueError("invalid recovery key") from None
    if len(key) != 32 or len(value) != 64 or value != value.lower():
        raise ValueError("recovery key must be 32 random bytes encoded as lowercase hex")
    return key


def seal(source: BinaryIO, target: BinaryIO, key: bytes) -> None:
    salt, prefix = secrets.token_bytes(32), secrets.token_bytes(8)
    cipher = _cipher(key, salt)
    header = MAGIC + salt + prefix
    target.write(header)
    counter = 0
    while True:
        block = source.read(CHUNK)
        final = not block
        if counter >= 2**32:
            raise ValueError("sealed stream exceeds nonce limit")
        nonce = prefix + struct.pack(">I", counter)
        frame = struct.pack(">BI", int(final), len(block) + 16)
        target.write(frame)
        target.write(cipher.encrypt(nonce, block, header + nonce + frame))
        counter += 1
        if final:
            break


def unseal(source: BinaryIO, key: bytes, *, max_bytes: int) -> Iterator[bytes]:
    if type(max_bytes) is not int or max_bytes < 0:
        raise ValueError("invalid unsealed byte limit")
    header = source.read(HEADER_BYTES)
    if len(header) != HEADER_BYTES or not header.startswith(MAGIC):
        raise ValueError("invalid sealed stream header")
    prefix, cipher, counter, total = header[-8:], _cipher(key, header[-40:-8]), 0, 0
    while True:
        frame = source.read(5)
        if len(frame) != 5 or counter >= 2**32:
            raise ValueError("sealed stream truncated or exceeds nonce limit")
        final, size = struct.unpack(">BI", frame)
        if final not in (0, 1) or not 16 <= size <= CHUNK + 16 or final and size != 16:
            raise ValueError("invalid sealed frame")
        if total + size - 16 > max_bytes:
            raise ValueError("sealed stream exceeds unsealed byte limit")
        ciphertext = source.read(size)
        if len(ciphertext) != size:
            raise ValueError("sealed frame truncated")
        nonce = prefix + struct.pack(">I", counter)
        try:
            plaintext = cipher.decrypt(nonce, ciphertext, header + nonce + frame)
        except InvalidTag:
            raise ValueError("sealed stream authentication failed") from None
        if not final and not plaintext:
            raise ValueError("empty non-final sealed frame")
        total += len(plaintext)
        counter += 1
        if final:
            if source.read(1):
                raise ValueError("unexpected data after authenticated end")
            return
        yield plaintext


def publish_sealed(source: BinaryIO, path: Path, key: bytes) -> None:
    """Publish only a complete encrypted file; never overwrite a generation."""
    if path.parent.stat().st_mode & 0o077:
        raise ValueError("backup directory must be private")
    temporary = path.parent / (".sealing-" + uuid4().hex)
    try:
        fd = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "wb") as stream:
            seal(source, stream, key)
            stream.flush()
            os.fsync(stream.fileno())
        os.link(temporary, path, follow_symlinks=False)
        parent = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            os.fsync(parent)
        finally:
            os.close(parent)
    finally:
        temporary.unlink(missing_ok=True)
