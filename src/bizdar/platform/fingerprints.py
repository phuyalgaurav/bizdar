"""Versioned job identity over immutable snapshots, independent of JSON serializers."""

import hashlib
import re
import struct
from uuid import UUID


def job_fingerprint(
    job_type: str,
    payload_ref: str,
    snapshot_sha256: str,
    recipe_sha256: str,
    *,
    entity_id: UUID | None = None,
    mission_id: UUID | None = None,
) -> str:
    if any(value is not None and not isinstance(value, UUID) for value in (entity_id, mission_id)):
        raise ValueError("entity_id and mission_id must be UUIDs or None")
    if not re.fullmatch(r"[a-z][a-z_]{1,63}", job_type):
        raise ValueError("invalid job type")
    if not re.fullmatch(r"urn:sha256:[a-f0-9]{64}|record:[a-f0-9-]{36}", payload_ref):
        raise ValueError("invalid payload reference")
    if any(not re.fullmatch(r"[a-f0-9]{64}", value) for value in (snapshot_sha256, recipe_sha256)):
        raise ValueError("snapshot and recipe must be lowercase SHA-256 hashes")
    digest = hashlib.sha256(b"bizdar-job-fingerprint-v1\x00")
    for value in (
        job_type,
        payload_ref,
        snapshot_sha256,
        recipe_sha256,
        str(entity_id) if entity_id else "",
        str(mission_id) if mission_id else "",
    ):
        encoded = value.encode("utf-8")
        digest.update(struct.pack(">I", len(encoded)))
        digest.update(encoded)
    return digest.hexdigest()
