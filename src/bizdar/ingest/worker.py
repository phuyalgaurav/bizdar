"""Durable ingestion jobs over immutable artifacts and the shared queue."""

import hashlib
import io
import sys
from datetime import UTC, datetime, timedelta
from importlib.metadata import version
from pathlib import Path
from typing import Literal
from uuid import UUID, uuid4

import psycopg
from pydantic import Field

from bizdar.contracts.common import Country, PayloadRef, Record, Sha256
from bizdar.contracts.jobs import JobEnvelope
from bizdar.discovery.inspect import PreviewRun
from bizdar.discovery.preview import canonical, strict_json
from bizdar.ingest.prepare import prepare_batches
from bizdar.ingest.writer import publish
from bizdar.platform.artifacts import ArtifactStore
from bizdar.platform.database import connect, require_idle
from bizdar.platform.fingerprints import job_fingerprint
from bizdar.platform.jobs import JobQueue, StaleLeaseError
from bizdar.platform.resources import StoragePressure


class IngestInput(Record):
    version: Literal["source-ingest-input-v2"] = "source-ingest-input-v2"
    preview_run_ref: PayloadRef
    policy_ref: PayloadRef
    mission_ref: PayloadRef
    candidate_id: UUID
    processing_recipe_sha256: Sha256


def processing_recipe() -> bytes:
    root = Path(__file__).resolve().parents[1]
    paths = [
        "discovery/preview.py",
        "discovery/xlsx.py",
        "discovery/inspect.py",
        "discovery/york.py",
        "discovery/rdf.py",
        "mapping/recipes.py",
        "ingest/prepare.py",
        "ingest/writer.py",
        "ingest/worker.py",
        "contracts/common.py",
        "contracts/acquisition.py",
        "contracts/intelligence.py",
        "contracts/registry.py",
        "platform/fingerprints.py",
    ]
    return canonical(
        {
            "version": "source-ingestion-processing-v1",
            "python": list(sys.version_info[:2]),
            "dependencies": {name: version(name) for name in ("pydantic", "psycopg", "jsonschema")},
            "components": {
                path: hashlib.sha256((root / path).read_bytes()).hexdigest() for path in paths
            },
        }
    )


def _read(store: ArtifactStore, ref: str, max_bytes: int) -> bytes:
    if not ref.startswith("urn:sha256:"):
        raise ValueError("ingestion_requires_content_addressed_snapshot")
    return store.read(ref.removeprefix("urn:sha256:"), max_bytes=max_bytes)


def register_mission(conn, mission_id: UUID, config_bytes: bytes) -> None:
    require_idle(conn)
    Mission.model_validate(strict_json(config_bytes.decode()))
    config_hash = hashlib.sha256(config_bytes).hexdigest()
    with conn.transaction():
        conn.execute(
            """INSERT INTO discovery_missions(id,name,config,config_hash)
                       VALUES (%s,%s,%s::jsonb,%s) ON CONFLICT(id) DO NOTHING""",
            (mission_id, "Automatic business acquisition", config_bytes.decode(), config_hash),
        )
        actual = conn.execute(
            "SELECT config_hash FROM discovery_missions WHERE id=%s", (mission_id,)
        ).fetchone()
        if actual["config_hash"] != config_hash:
            raise ValueError("mission_id_reused_with_different_config")


class Mission(Record):
    version: Literal["acquisition-mission-v1"]
    countries: list[Country] = Field(min_length=1, max_length=100)
    languages: list[str] = Field(min_length=1, max_length=20)
    services: list[
        Literal["website_creation", "website_repair", "local_search", "digital_marketing"]
    ] = Field(min_length=1, max_length=4)
    contact_enabled: Literal[False]


def enqueue_run(
    conn, store: ArtifactStore, run_bytes: bytes, policy_bytes: bytes, *, mission_config: bytes
) -> list[UUID]:
    require_idle(conn)
    if len(run_bytes) > 32 << 20 or len(policy_bytes) > 1 << 20:
        raise ValueError("ingestion_snapshot_byte_limit")
    run = PreviewRun.model_validate(strict_json(run_bytes.decode()))
    if run.policy_sha256 != hashlib.sha256(policy_bytes).hexdigest():
        raise ValueError("source_policy_hash_mismatch")
    candidate_ids = [r.admission.candidate.candidate_id for r in run.results]
    if len(set(candidate_ids)) != len(candidate_ids) or any(
        r.admission.candidate.mission_id != run.mission_id for r in run.results
    ):
        raise ValueError("duplicate_candidate_or_mission_mismatch")
    register_mission(conn, run.mission_id, mission_config)
    run_artifact = store.put(io.BytesIO(run_bytes), max_bytes=32 << 20)
    policy_artifact = store.put(io.BytesIO(policy_bytes), max_bytes=1 << 20)
    mission_artifact = store.put(io.BytesIO(mission_config), max_bytes=1 << 20)
    recipe_artifact = store.put(io.BytesIO(processing_recipe()), max_bytes=1 << 20)
    queue = JobQueue(conn)
    ids = []
    for result in run.results:
        if result.status != "captured":
            continue
        candidate = result.admission.candidate
        packet = IngestInput(
            preview_run_ref=run_artifact.ref,
            policy_ref=policy_artifact.ref,
            mission_ref=mission_artifact.ref,
            candidate_id=candidate.candidate_id,
            processing_recipe_sha256=recipe_artifact.sha256,
        )
        payload = store.put(
            io.BytesIO(canonical(packet.model_dump(mode="json"))), max_bytes=1 << 20
        )
        fingerprint = job_fingerprint(
            "ingest", payload.ref, payload.sha256, recipe_artifact.sha256, mission_id=run.mission_id
        )
        job = JobEnvelope(
            schema_version="1.0",
            job_id=uuid4(),
            job_type="ingest",
            input_fingerprint=fingerprint,
            payload_ref=payload.ref,
            mission_id=run.mission_id,
            available_at=datetime.now(UTC),
        )
        ids.append(queue.enqueue(job))
    return ids


def run_once(
    dsn: str,
    root: Path,
    policy_bytes: bytes,
    *,
    worker_id: str = "acquisition-ingest",
    lease_seconds: int = 120,
    storage_policy=None,
) -> dict | None:
    with connect(dsn) as conn, ArtifactStore(root, storage_policy=storage_policy) as store:
        try:
            # Publication writes a bounded manifest and result. Hold before a
            # claim so sustained pressure cannot consume the job's attempts.
            store.check_capacity(max_bytes=6 << 20)
        except StoragePressure:
            return None
        queue = JobQueue(conn)
        job = queue.claim(worker_id, lease_seconds=lease_seconds, job_types=["ingest"])
        if job is None:
            return None
        try:
            packet = IngestInput.model_validate(
                strict_json(_read(store, job.payload_ref, 1 << 20).decode())
            )
            expected_recipe = hashlib.sha256(processing_recipe()).hexdigest()
            if expected_recipe != packet.processing_recipe_sha256:
                raise ValueError("ingestion_processing_recipe_changed")
            payload_hash = job.payload_ref.removeprefix("urn:sha256:")
            expected = job_fingerprint(
                "ingest", job.payload_ref, payload_hash, expected_recipe, mission_id=job.mission_id
            )
            if expected != job.input_fingerprint:
                raise ValueError("ingestion_fingerprint_mismatch")
            saved_policy = _read(store, packet.policy_ref, 1 << 20)
            if saved_policy != policy_bytes:
                raise ValueError("source_policy_changed_since_capture")
            run_bytes = _read(store, packet.preview_run_ref, 32 << 20)
            snapshot = PreviewRun.model_validate(strict_json(run_bytes.decode()))
            for entry in snapshot.results:
                if (
                    entry.admission.candidate.candidate_id == packet.candidate_id
                    and entry.status == "captured"
                ):
                    store.read(entry.admission.candidate.metadata_hash, max_bytes=8 << 20)
                    store.read(entry.capture.artifact.sha256, max_bytes=8 << 20)
            # One job owns one candidate. Revalidating all other captured
            # distributions per job multiplies bounded work and can consume the
            # lease on an unrelated source. The original run hash stays bound
            # in the immutable payload; process only its selected entry here.
            selected_snapshot = snapshot.model_copy(
                update={
                    "results": [
                        entry
                        for entry in snapshot.results
                        if entry.admission.candidate.candidate_id == packet.candidate_id
                    ]
                }
            )
            run, batches, inspected = prepare_batches(
                canonical(selected_snapshot.model_dump(mode="json")),
                policy_bytes,
                store,
                now=datetime.now(UTC),
            )
            if run.mission_id != job.mission_id:
                raise ValueError("ingestion_mission_mismatch")
            selected = [
                batch
                for batch in batches
                if batch.entry.admission.candidate.candidate_id == packet.candidate_id
            ]
            if not any(
                entry.admission.candidate.candidate_id == packet.candidate_id
                for entry in run.results
            ):
                raise ValueError("ingestion_candidate_missing")
            mission_bytes = _read(store, packet.mission_ref, 1 << 20)
            mission_snapshot = strict_json(mission_bytes.decode())
            mission = Mission.model_validate(mission_snapshot)
            stored_mission = conn.execute(
                "SELECT config,config_hash FROM discovery_missions WHERE id=%s", (job.mission_id,)
            ).fetchone()
            if (
                stored_mission is None
                or stored_mission["config"] != mission_snapshot
                or stored_mission["config_hash"] != hashlib.sha256(mission_bytes).hexdigest()
            ):
                raise ValueError("frozen_mission_was_modified")
            if any(
                row.fields.get("country") not in mission.countries
                for batch in selected
                for row in batch.rows
                if row.status == "staged"
            ):
                raise ValueError("source_outside_frozen_mission")
            queue.heartbeat(job.job_id, job.lease_token, lease_seconds=lease_seconds)
            source_dispositions = [
                {"candidate_id": r["candidate_id"], "status": r["status"], "reasons": r["reasons"]}
                for r in inspected["results"]
                if r["candidate_id"] == str(packet.candidate_id)
            ]
            result = publish(
                conn,
                store,
                job,
                selected,
                processing_recipe_sha256=expected_recipe,
                mission_bytes=mission_bytes,
                source_dispositions=source_dispositions,
            )
            # Deferred inputs remain observable without invented identities or
            # scores. Later mapping/runtime revisions create a new recipe/job.
            return result
        except StaleLeaseError:
            raise
        except (ValueError, OSError, psycopg.DatabaseError) as error:
            retryable = isinstance(error, (OSError, psycopg.OperationalError)) or getattr(
                error, "sqlstate", None
            ) in {"40001", "40P01", "55P03"}
            queue.fail(
                job.job_id,
                job.lease_token,
                kind="acquisition_storage_unavailable"
                if retryable
                else "invalid_acquisition_snapshot",
                retryable=retryable,
                available_at=datetime.now(UTC) + timedelta(seconds=5),
            )
            raise
