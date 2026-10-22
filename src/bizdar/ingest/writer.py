"""Atomic source/business writes fenced by the platform's existing SQL lifecycle.

No replacement queue transitions or migrations are defined here. Heartbeat locks
and validates the current job before domain writes; finish rechecks server time
inside the same short transaction. A rollback also rolls back queue completion.
"""

import hashlib
import io
import unicodedata
from collections import Counter
from datetime import datetime
from urllib.parse import urlsplit
from uuid import NAMESPACE_URL, UUID, uuid5

import psycopg
from psycopg.types.json import Jsonb

from bizdar.contracts.jobs import ClaimedJob
from bizdar.discovery.preview import canonical, digest, strict_json
from bizdar.ingest.prepare import Batch, business_id
from bizdar.platform.artifacts import ArtifactStore
from bizdar.platform.database import require_idle
from bizdar.platform.jobs import InputConflictError, StaleLeaseError


def _same_name(left: str, right: str) -> bool:
    def normalized(value):
        return " ".join(unicodedata.normalize("NFKC", value).casefold().split())

    return normalized(left) == normalized(right)


def _source(conn: psycopg.Connection, batch: Batch, now: datetime) -> bool:
    candidate, rule = batch.entry.admission.candidate, batch.rule
    if now >= rule.valid_until:
        return False
    conn.execute(
        """INSERT INTO source_registry
           (id,name,base_url,policy_status,policy_rule,license_evidence_ref,policy_valid_until)
           VALUES (%s,%s,%s,'allowed',%s,%s,%s) ON CONFLICT(id) DO NOTHING""",
        (
            batch.source_id,
            candidate.publisher + ": " + candidate.title,
            str(candidate.catalog_url),
            candidate.policy_rule,
            candidate.license_evidence_ref,
            rule.valid_until,
        ),
    )
    source = conn.execute(
        "SELECT * FROM source_registry WHERE id=%s FOR UPDATE", (batch.source_id,)
    ).fetchone()
    # An operator's hold/denial is authoritative. An import cannot clear it.
    if source["policy_status"] != "allowed":
        return False
    conn.execute(
        """UPDATE source_registry SET policy_rule=%s,license_evidence_ref=%s,policy_valid_until=%s
           WHERE id=%s""",
        (candidate.policy_rule, candidate.license_evidence_ref, rule.valid_until, batch.source_id),
    )
    return True


def _capture(conn, batch: Batch) -> UUID:
    capture = batch.entry.capture
    artifact = capture.artifact
    ident = uuid5(
        NAMESPACE_URL,
        digest(
            [
                "source-capture-v1",
                capture.source_url,
                artifact.sha256,
                capture.captured_at.isoformat(),
            ]
        ),
    )
    conn.execute(
        """INSERT INTO evidence_artifacts
           (id,sha256,path,source_url,mime_type,byte_count,captured_at)
           VALUES (%s,%s,%s,%s,%s,%s,%s) ON CONFLICT(sha256,source_url,captured_at) DO NOTHING""",
        (
            ident,
            artifact.sha256,
            f"sha256/{artifact.sha256[:2]}/{artifact.sha256}",
            capture.source_url,
            capture.mime_type,
            artifact.byte_count,
            capture.captured_at,
        ),
    )
    return conn.execute(
        "SELECT id FROM evidence_artifacts WHERE sha256=%s AND source_url=%s AND captured_at=%s",
        (artifact.sha256, capture.source_url, capture.captured_at),
    ).fetchone()["id"]


def publish(
    conn: psycopg.Connection,
    store: ArtifactStore,
    job: ClaimedJob,
    batches: list[Batch],
    *,
    processing_recipe_sha256: str,
    mission_bytes: bytes,
    source_dispositions: list[dict] | None = None,
) -> dict:
    require_idle(conn)
    counts = Counter()
    published = set()
    dispositions = []
    authorized = []
    try:
        with conn.transaction():
            conn.execute("SET LOCAL lock_timeout='5s'")
            conn.execute("SET LOCAL statement_timeout='30s'")
            conn.execute("SELECT bizdar_heartbeat_job(%s,%s,120)", (job.job_id, job.lease_token))
            authoritative = conn.execute(
                "SELECT job_type,mission_id,payload_ref,input_fingerprint FROM jobs WHERE id=%s",
                (job.job_id,),
            ).fetchone()
            if (
                authoritative["job_type"] != "ingest"
                or authoritative["mission_id"] != job.mission_id
                or authoritative["payload_ref"] != job.payload_ref
                or authoritative["input_fingerprint"] != job.input_fingerprint
            ):
                raise ValueError("ingestion_claim_metadata_mismatch")
            # Hold the frozen mission through commit, not merely during the
            # earlier CPU parse. Concurrent edits cannot expand this transaction.
            mission = conn.execute(
                "SELECT config,config_hash FROM discovery_missions WHERE id=%s FOR SHARE",
                (job.mission_id,),
            ).fetchone()
            if (
                mission is None
                or mission["config"] != strict_json(mission_bytes.decode())
                or mission["config_hash"] != hashlib.sha256(mission_bytes).hexdigest()
            ):
                raise ValueError("frozen_mission_was_modified")
            now = conn.execute("SELECT clock_timestamp() AS now").fetchone()["now"]
            for batch in sorted(batches, key=lambda item: str(item.source_id)):
                if not _source(conn, batch, now):
                    counts["source_policy_blocked"] += 1
                    continue
                authorized.append(batch)
                candidate, capture = batch.entry.admission.candidate, batch.entry.capture
                # A source release is an immutable acquired/processed view. Keep
                # exact inputs, capture time, policy and mapping for later replay.
                manifest = {
                    "version": "acquired-source-view-v1",
                    "source_id": str(batch.source_id),
                    "dataset_id": batch.dataset_id,
                    "metadata_sha256": candidate.metadata_hash,
                    "capture": capture.model_dump(mode="json"),
                    "mapping": batch.recipe.model_dump(mode="json"),
                    "source_rule": batch.rule.model_dump(mode="json"),
                    "processing_recipe_sha256": processing_recipe_sha256,
                }
                manifest_artifact = store.put(io.BytesIO(canonical(manifest)), max_bytes=2 << 20)
                release_key = "acquired-view:" + manifest_artifact.sha256
                release_id = uuid5(batch.source_id, release_key)
                conn.execute(
                    """INSERT INTO source_releases
                       (id,source_id,release_key,manifest_hash,schema_hash,captured_at)
                       VALUES (%s,%s,%s,%s,%s,%s) ON CONFLICT(source_id,release_key) DO NOTHING""",
                    (
                        release_id,
                        batch.source_id,
                        release_key,
                        manifest_artifact.sha256,
                        batch.preview.schema_hash,
                        capture.captured_at,
                    ),
                )
                capture_id = _capture(conn, batch)
                for row in batch.rows:
                    if row.status != "staged":
                        counts["quarantined_rows"] += 1
                        dispositions.append(
                            {
                                "source_id": str(batch.source_id),
                                "ordinal": row.ordinal,
                                "reasons": row.reasons,
                            }
                        )
                        continue
                    fields = row.fields
                    if fields["country"] not in mission["config"]["countries"]:
                        raise ValueError("source_outside_frozen_mission")
                    ident = business_id(batch.source_id, fields["external_id"])
                    domain = urlsplit(fields.get("website", "")).hostname
                    suppressed = conn.execute(
                        "SELECT bizdar_is_suppressed(%s,NULL,%s,NULL) AS blocked", (ident, domain)
                    ).fetchone()["blocked"]
                    if suppressed:
                        counts["suppressed_rows"] += 1
                        continue
                    existing = conn.execute(
                        "SELECT canonical_name,country FROM businesses WHERE id=%s FOR UPDATE",
                        (ident,),
                    ).fetchone()
                    conflict = existing and (
                        existing["country"] != fields["country"]
                        or not _same_name(existing["canonical_name"], fields["name"])
                    )
                    if conflict:
                        counts["identity_conflicts"] += 1
                        dispositions.append(
                            {
                                "source_id": str(batch.source_id),
                                "ordinal": row.ordinal,
                                "reasons": ["changed_source_identity"],
                            }
                        )
                    else:
                        created = conn.execute(
                            """INSERT INTO businesses(id,canonical_name,country) VALUES (%s,%s,%s)
                               ON CONFLICT(id) DO NOTHING RETURNING id""",
                            (ident, fields["name"], fields["country"]),
                        ).fetchone()
                        if created is not None:
                            counts["new_businesses"] += 1
                        published.add(str(ident))
                    location_id = None
                    if not conflict and (fields.get("address") or "latitude" in fields):
                        location_id = uuid5(
                            ident,
                            digest(
                                [
                                    "observed-source-location-v1",
                                    fields.get("address"),
                                    fields.get("latitude"),
                                    fields.get("longitude"),
                                ]
                            ),
                        )
                        conn.execute(
                            """INSERT INTO locations(id,business_id,address,latitude,longitude)
                                      VALUES (%s,%s,%s,%s,%s) ON CONFLICT(id) DO NOTHING""",
                            (
                                location_id,
                                ident,
                                fields.get("address"),
                                fields.get("latitude"),
                                fields.get("longitude"),
                            ),
                        )
                    record_fields = {
                        "version": "acquired-business-record-v1",
                        "normalized": fields,
                        "derived_fields": row.derived_fields,
                        "source_assertions": row.source_assertions,
                        "missing_fields": row.missing_fields,
                        "identity_state": "contradicted" if conflict else "unresolved",
                        "location_id": str(location_id) if location_id else None,
                        "evidence_artifact_id": str(capture_id),
                        "ordinal": row.ordinal,
                        "raw_artifact_sha256": batch.preview.artifact_sha256,
                        "metadata_sha256": candidate.metadata_hash,
                        "mapping_sha256": batch.recipe.sha256,
                        "source_manifest_ref": manifest_artifact.ref,
                        "license_evidence_ref": candidate.license_evidence_ref,
                        "attribution_notice": batch.rule.attribution_notice,
                    }
                    record_id = uuid5(release_id, fields["external_id"])
                    row_id = conn.execute(
                        """INSERT INTO source_records
                           (id,source_release_id,external_id,raw_hash,fields,business_id)
                           VALUES (%s,%s,%s,%s,%s,%s) ON CONFLICT(source_release_id,external_id)
                           DO UPDATE SET id=source_records.id
                           WHERE source_records.raw_hash=EXCLUDED.raw_hash
                             AND source_records.fields=EXCLUDED.fields
                             AND source_records.business_id IS NOT DISTINCT FROM
                                 EXCLUDED.business_id
                           RETURNING id""",
                        (
                            record_id,
                            release_id,
                            fields["external_id"],
                            row.decoded_row_hash,
                            Jsonb(record_fields),
                            None if conflict else ident,
                        ),
                    ).fetchone()
                    if row_id is None:
                        raise InputConflictError(
                            "source record replay disagrees with immutable stored fields"
                        )
                    counts["source_records"] += 1
            final_now = conn.execute("SELECT clock_timestamp() AS now").fetchone()["now"]
            if any(final_now >= batch.rule.valid_until for batch in authorized):
                raise ValueError("source_policy_expired_during_ingestion")
            result = {
                "version": "source-ingestion-result-v1",
                "job_id": str(job.job_id),
                "mission_id": str(job.mission_id) if job.mission_id else None,
                "counts": dict(sorted(counts.items())),
                "business_ids": sorted(published),
                "dispositions": dispositions,
                "identity_state": "unresolved",
                "source_dispositions": source_dispositions or [],
            }
            artifact = store.put(io.BytesIO(canonical(result)), max_bytes=4 << 20)
            conn.execute(
                "SELECT bizdar_finish_job(%s,%s,%s)", (job.job_id, job.lease_token, artifact.ref)
            )
        return result
    except psycopg.DatabaseError as error:
        if error.sqlstate == "BZ002":
            raise StaleLeaseError("ingestion lease is no longer current") from error
        raise
