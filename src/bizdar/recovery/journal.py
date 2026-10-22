"""Authenticated replay of current suppression and expiration/deletion holds.

This is a recovery hold journal, not a general personal-data erasure implementation.
Restored data remains administrator-only after replay; no deployment switch occurs.
"""

import io
import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import NAMESPACE_URL, UUID, uuid4, uuid5

from psycopg import sql
from psycopg.types.json import Jsonb
from pydantic import Field

from bizdar.contracts.api import SuppressionCommand
from bizdar.contracts.common import Record, Sha256, Timestamp
from bizdar.platform.artifacts import ArtifactStore
from bizdar.platform.database import connect
from bizdar.recovery.sealed import publish_sealed, unseal
from bizdar.recovery.snapshots import DEFAULT_LIMITS, file_hash, references, source_identity


class Source(Record):
    cluster: str = Field(pattern=r"^[0-9]+$")
    database: str = Field(min_length=1, max_length=63)
    schema_name: str = Field(alias="schema", pattern=r"^[a-z_][a-z0-9_]*$")


class HoldJournal(Record):
    format: str = Field(pattern=r"^bizdar-hold-journal-v1$")
    id: UUID
    source: Source
    captured_at: Timestamp
    suppressions: list[SuppressionCommand] = Field(max_length=100000)
    expired_capture_hashes: list[Sha256] = Field(max_length=100000)
    deleted_route_ids: list[UUID] = Field(max_length=100000)


def export_journal(dsn, destination: Path, key: bytes, *, limits=DEFAULT_LIMITS):
    with connect(dsn) as conn, conn.transaction():
        conn.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
        conn.execute("SET LOCAL timezone='UTC'")
        conn.execute("SET LOCAL statement_timeout='120s'")
        schema = conn.execute("SELECT current_schema() AS name").fetchone()["name"]
        source = source_identity(conn, schema)
        captured = conn.execute("SELECT clock_timestamp() AS at").fetchone()["at"]
        exclusions = conn.execute(
            "SELECT id,scope,target_key,reason,effective_at FROM suppressions "
            "ORDER BY scope,target_key "
            "LIMIT 100001"
        ).fetchall()
        commands = []
        for row in exclusions:
            identity = json.dumps(
                {
                    "source": source,
                    "id": str(row["id"]),
                    "scope": row["scope"],
                    "target_key": row["target_key"],
                    "reason": row["reason"],
                    "effective_at": row["effective_at"].isoformat(),
                },
                sort_keys=True,
            )
            commands.append(
                SuppressionCommand(
                    schema_version="1.0",
                    suppression_id=uuid5(NAMESPACE_URL, identity),
                    scope=row["scope"],
                    target_key=row["target_key"],
                    reason=row["reason"],
                    effective_at=row["effective_at"],
                )
            )
        expired = [
            r["sha256"]
            for r in conn.execute(
                "SELECT sha256 FROM evidence_artifacts GROUP BY sha256 HAVING "
                "bool_and(expires_at IS NOT NULL AND expires_at<=%s) ORDER BY sha256 LIMIT 100001",
                (captured,),
            )
        ]
        deleted = [
            r["id"]
            for r in conn.execute(
                "SELECT id FROM contact_routes WHERE status='deleted' ORDER BY id LIMIT 100001"
            )
        ]
        journal = HoldJournal(
            format="bizdar-hold-journal-v1",
            id=uuid4(),
            source=source,
            captured_at=captured,
            suppressions=commands,
            expired_capture_hashes=expired,
            deleted_route_ids=deleted,
        )
    body = journal.model_dump_json(by_alias=True).encode()
    if len(body) > limits.max_json_bytes:
        raise ValueError("hold journal exceeds byte limit")
    publish_sealed(io.BytesIO(body), destination, key)
    return {
        "journal_sha256": file_hash(destination),
        "captured_at": captured.isoformat(),
        "suppressions": len(commands),
        "expired_captures": len(expired),
        "deleted_routes": len(deleted),
    }


def read_journal(path, key, *, limits=DEFAULT_LIMITS):
    with path.open("rb") as stream:
        body = b"".join(unseal(stream, key, max_bytes=limits.max_json_bytes))
    return HoldJournal.model_validate_json(body)


def _protected_artifacts(conn, store, limits):
    """Keep bytes also referenced by structured model/job records when raw capture expires."""
    protected = set()
    for table, column in (
        ("feature_snapshots", "payload_ref"),
        ("prediction_assessments", "assessment_ref"),
        ("jobs", "payload_ref"),
        ("jobs", "result_ref"),
    ):
        for row in conn.execute(
            sql.SQL("SELECT {} AS ref FROM {}").format(
                sql.Identifier(column), sql.Identifier(table)
            )
        ):
            protected.update(references(row["ref"], only_urn=True))
    pending, visited = list(protected), set()
    while pending:
        digest = pending.pop()
        if digest in visited:
            continue
        if len(visited) >= limits.max_files:
            raise ValueError("protected artifact graph exceeds file limit")
        visited.add(digest)
        body = store.read(digest, max_bytes=limits.max_json_bytes)
        try:
            child = references(json.loads(body), only_urn=True)
        except (UnicodeDecodeError, json.JSONDecodeError):
            continue
        protected.update(child)
        pending.extend(child - visited)
    return protected


def replay_journal(
    path: Path,
    dsn,
    artifacts: Path,
    key: bytes,
    *,
    restore_receipt,
    expected_sha256: str,
    max_age_hours=24,
    limits=DEFAULT_LIMITS,
):
    """Require the latest authoritative journal hash separately from the old archive."""
    if (
        not isinstance(expected_sha256, str)
        or len(expected_sha256) != 64
        or file_hash(path) != expected_sha256
    ):
        raise ValueError("hold journal differs from the required current generation")
    if type(max_age_hours) is not int or not 1 <= max_age_hours <= 24:
        raise ValueError("hold journal freshness must be within 24 hours")
    if str(artifacts.resolve()) != restore_receipt.get("artifact_root"):
        raise ValueError("hold replay artifacts do not match the verified restore")
    journal = read_journal(path, key, limits=limits)
    snapshot_at = datetime.fromisoformat(restore_receipt["snapshot_at"]).astimezone(UTC)
    if journal.source.model_dump(by_alias=True) != restore_receipt["source"]:
        raise ValueError("hold journal belongs to a different source database")
    if journal.captured_at < snapshot_at:
        raise ValueError("hold journal is older than the backup snapshot")
    with connect(dsn) as conn:
        if not restore_receipt.get("verified") or source_identity(
            conn, journal.source.schema_name
        ) != restore_receipt.get("target"):
            raise ValueError("hold replay target does not match the verified restore")
        now = conn.execute("SELECT clock_timestamp() AS at").fetchone()["at"]
        if (
            not now - timedelta(hours=max_age_hours)
            <= journal.captured_at
            <= now + timedelta(seconds=60)
        ):
            raise ValueError("hold journal is stale or in the future")
        # Runtime credentials must remain denied throughout replay.
        if conn.execute(
            "SELECT EXISTS(SELECT 1 FROM pg_database d,"
            "aclexplode(coalesce(d.datacl,acldefault('d',d.datdba))) a "
            "WHERE d.datname=current_database() AND a.privilege_type='CONNECT' "
            "AND a.grantee<>d.datdba) AS shared"
        ).fetchone()["shared"]:
            raise ValueError("hold replay requires an administrator-only quarantined database")
        with conn.transaction():
            conn.execute(
                sql.SQL("SET LOCAL search_path TO pg_catalog,{},pg_temp").format(
                    sql.Identifier(journal.source.schema_name)
                )
            )
            conn.execute("SET LOCAL lock_timeout='5s'")
            conn.execute("SET LOCAL statement_timeout='120s'")
            for command in journal.suppressions:
                conn.execute(
                    "SELECT bizdar_suppress_command(%s,'recovery_replay')",
                    (Jsonb(command.model_dump(mode="json")),),
                )
            conn.execute(
                "UPDATE evidence_artifacts SET expires_at=least(coalesce(expires_at,%s),%s) "
                "WHERE sha256=ANY(%s::text[])",
                (journal.captured_at, journal.captured_at, journal.expired_capture_hashes),
            )
            conn.execute(
                "UPDATE contact_routes SET status='deleted' WHERE id=ANY(%s::uuid[])",
                (journal.deleted_route_ids,),
            )
        conn.execute(
            sql.SQL("SET search_path TO pg_catalog,{},pg_temp").format(
                sql.Identifier(journal.source.schema_name)
            )
        )
        removed, retained = [], []
        with ArtifactStore(artifacts) as store:
            protected = _protected_artifacts(conn, store, limits)
            for digest in journal.expired_capture_hashes:
                if digest in protected:
                    retained.append(digest)
                    continue
                store.discard(digest)
                removed.append(digest)
        audit_body = {
            "journal_id": str(journal.id),
            "journal_captured_at": journal.captured_at.isoformat(),
            "journal_sha256": expected_sha256,
            "suppression_commands": len(journal.suppressions),
            "expired_captures_removed": len(removed),
            "structured_objects_retained": len(retained),
            "deleted_routes_held": len(journal.deleted_route_ids),
        }
        conn.execute(
            "INSERT INTO audit_events(actor,action,entity_id,payload,payload_sha256,reason) "
            "SELECT 'recovery_admin','recovery.holds_replayed',%s,payload,"
            "encode(sha256(convert_to(payload::text,'UTF8')),'hex'),"
            "'Current authenticated hold journal replayed; quarantine retained' "
            "FROM (SELECT %s::jsonb AS payload) body",
            (UUID(restore_receipt["restore_id"]), Jsonb(audit_body)),
        )
        # The receipt is deliberately not an activation permission.
        return {
            "replayed": True,
            "quarantined": True,
            "journal_sha256": expected_sha256,
            "journal_id": str(journal.id),
            "suppression_commands": len(journal.suppressions),
            "expired_captures_removed": len(removed),
            "structured_objects_retained": len(retained),
            "deleted_routes_held": len(journal.deleted_route_ids),
            "full_personal_data_erasure_proven": False,
            "policy_identity_and_runtime_role_revalidation_required": True,
        }
