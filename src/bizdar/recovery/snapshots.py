"""Consistent PostgreSQL snapshot + reachable verified artifacts in a sealed archive."""

import hashlib
import json
import os
import re
import tarfile
import tempfile
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

from psycopg import sql
from psycopg.types.json import Jsonb

from bizdar.platform.artifacts import ArtifactStore
from bizdar.platform.database import connect
from bizdar.recovery.postgres import PgTools
from bizdar.recovery.sealed import publish_sealed, unseal

DIGEST = re.compile(r"^[a-f0-9]{64}$")
REF = re.compile(r"^urn:sha256:([a-f0-9]{64})$")
ARTIFACT = re.compile(r"^sha256/([a-f0-9]{2})/([a-f0-9]{64})$")


@dataclass(frozen=True)
class Limits:
    max_bytes: int = 64 * 1024**3
    max_files: int = 100000
    max_json_bytes: int = 32 * 1024**2

    def __post_init__(self):
        if any(
            type(v) is not int or v < 1
            for v in (self.max_bytes, self.max_files, self.max_json_bytes)
        ):
            raise ValueError("recovery limits must be positive integers")


DEFAULT_LIMITS = Limits()


def file_hash(path):
    result = hashlib.sha256()
    with path.open("rb") as stream:
        while block := stream.read(65536):
            result.update(block)
    return result.hexdigest()


def references(value, *, only_urn=False):
    found = set()
    if isinstance(value, str):
        match = REF.fullmatch(value) or (None if only_urn else ARTIFACT.fullmatch(value))
        if match:
            digest = match[1] if value.startswith("urn:") else match[2]
            if value.startswith("sha256/") and match[1] != digest[:2]:
                raise ValueError("invalid content-addressed reference")
            found.add(digest)
    elif isinstance(value, dict):
        for child in value.values():
            found.update(references(child, only_urn=only_urn))
    elif isinstance(value, list):
        for child in value:
            found.update(references(child, only_urn=only_urn))
    return found


def inventory(conn, schema, *, limits=DEFAULT_LIMITS):
    tables = conn.execute(
        "SELECT tablename FROM pg_tables WHERE schemaname=%s ORDER BY tablename", (schema,)
    ).fetchall()
    result, roots = {}, set()
    for table in tables:
        name, digest, count = table["tablename"], hashlib.sha256(), 0
        with conn.cursor(name="recovery_" + uuid4().hex) as cursor:
            cursor.itersize = 16
            cursor.execute(
                sql.SQL(
                    "SELECT CASE WHEN octet_length(value)<=%s THEN value END AS row "
                    "FROM (SELECT to_jsonb(t)::text AS value FROM {} t) records "
                    'ORDER BY value COLLATE "C"'
                ).format(sql.Identifier(schema, name)),
                (limits.max_json_bytes,),
            )
            for row in cursor:
                if row["row"] is None:
                    raise ValueError("database row exceeds recovery JSON limit")
                body = row["row"].encode()
                digest.update(len(body).to_bytes(8, "big"))
                digest.update(body)
                roots.update(references(json.loads(body)))
                if len(roots) > limits.max_files:
                    raise ValueError("database artifact references exceed recovery file limit")
                count += 1
        result[name] = {"rows": count, "sha256": digest.hexdigest()}
    return result, roots


def source_identity(conn, schema):
    return {
        "cluster": conn.execute(
            "SELECT system_identifier::text AS id FROM pg_control_system()"
        ).fetchone()["id"],
        "database": conn.info.dbname,
        "schema": schema,
    }


def create_backup(
    dsn,
    artifacts: Path,
    destination: Path,
    key: bytes,
    tools: PgTools,
    *,
    limits=DEFAULT_LIMITS,
    snapshot_hook=None,
):
    """Never overwrite a generation; snapshot_hook exists only for concurrent-write acceptance."""
    if destination.parent.stat().st_mode & 0o077:
        raise ValueError("backup directory must be private")
    if not artifacts.is_dir():
        raise ValueError("source artifact directory is unavailable")
    if destination.exists() or destination.is_symlink():
        raise FileExistsError("backup generation already exists")
    with tempfile.TemporaryDirectory(prefix=".backup-stage-", dir=artifacts.parent) as temporary:
        staging = Path(temporary)
        with connect(dsn) as conn:
            tools.check(conn.info.server_version)
            schema = conn.execute("SELECT current_schema() AS name").fetchone()["name"]
            if not schema or not re.fullmatch(r"[a-z_][a-z0-9_]*", schema):
                raise ValueError("invalid application schema")
            with conn.transaction():
                conn.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
                conn.execute("SET LOCAL timezone='UTC'")
                conn.execute("SET LOCAL statement_timeout='120s'")
                snapshot = conn.execute(
                    "SELECT pg_export_snapshot() AS id,clock_timestamp() AS at"
                ).fetchone()
                if snapshot_hook:
                    snapshot_hook()
                tables, roots = inventory(conn, schema, limits=limits)
                if "bizdar_schema_migrations" not in tables:
                    raise ValueError("backup requires a migrated Bizdar schema")
                opaque = {
                    r["sha256"] for r in conn.execute("SELECT sha256 FROM evidence_artifacts")
                }
                omitted = {
                    r["sha256"]
                    for r in conn.execute(
                        "SELECT sha256 FROM evidence_artifacts GROUP BY sha256 HAVING "
                        "bool_and(expires_at IS NOT NULL AND expires_at<=%s)",
                        (snapshot["at"],),
                    )
                }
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
                omitted -= protected
                tools.dump(
                    dsn,
                    schema,
                    snapshot["id"],
                    staging / "database.dump",
                    max_bytes=limits.max_bytes,
                )
                manifest = {
                    "format": "bizdar-backup-v1",
                    "source": source_identity(conn, schema),
                    "snapshot_at": snapshot["at"].isoformat(),
                    "schema": schema,
                    "postgres_version": conn.info.server_version,
                    "tables": tables,
                    "omitted_expired_captures": sorted(omitted),
                }
        files = {
            "database.dump": {
                "bytes": (staging / "database.dump").stat().st_size,
                "sha256": file_hash(staging / "database.dump"),
            }
        }
        copied, total = set(), files["database.dump"]["bytes"]
        with ArtifactStore(artifacts) as store:
            pending = list(roots - omitted)
            while pending:
                digest = pending.pop()
                if digest in copied:
                    continue
                if len(files) >= limits.max_files:
                    raise ValueError("backup artifact graph exceeds file limit")
                relative = "artifacts/sha256/" + digest[:2] + "/" + digest
                target = staging / relative
                target.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
                with target.open("xb") as output:
                    target.chmod(0o600)
                    item = store.copy_to(digest, output, max_bytes=limits.max_bytes - total)
                copied.add(digest)
                total += item.byte_count
                files[relative] = {"bytes": item.byte_count, "sha256": digest}
                if digest not in opaque or digest in protected:
                    if item.byte_count > limits.max_json_bytes:
                        raise ValueError("structured artifact exceeds recovery JSON limit")
                    try:
                        value = json.loads(target.read_bytes())
                    except (UnicodeDecodeError, json.JSONDecodeError):
                        continue
                    explicit = references(value, only_urn=True)
                    protected.update(explicit)
                    omitted -= explicit
                    pending.extend(references(value) - copied - omitted)
        manifest.update(
            files=files,
            created_at=datetime.now(UTC).isoformat(),
            omitted_expired_captures=sorted(omitted),
        )
        body = json.dumps(manifest, sort_keys=True, separators=(",", ":")).encode()
        if len(body) > limits.max_json_bytes:
            raise ValueError("backup manifest exceeds limit")
        (staging / "manifest.json").write_bytes(body)
        (staging / "manifest.json").chmod(0o600)
        archive = staging / "archive.tar"
        with tarfile.open(archive, "w") as tar:
            for name in ["manifest.json", *sorted(files)]:
                info = tarfile.TarInfo(name)
                info.size = (staging / name).stat().st_size
                info.mode = 0o600
                with (staging / name).open("rb") as content:
                    tar.addfile(info, content)
        archive.chmod(0o600)
        if archive.stat().st_size > limits.max_bytes:
            raise ValueError("backup archive exceeds byte limit")
        with archive.open("rb") as stream:
            publish_sealed(stream, destination, key)
    return {
        "backup_sha256": file_hash(destination),
        "snapshot_at": manifest["snapshot_at"],
        "artifacts": len(copied),
        "bytes": destination.stat().st_size,
        "same_disk_is_pilot_only": True,
    }


def unpack_backup(source, staging, key, limits):
    archive = staging / "archive.tar"
    with source.open("rb") as encrypted, archive.open("xb") as clear:
        archive.chmod(0o600)
        for block in unseal(encrypted, key, max_bytes=limits.max_bytes):
            clear.write(block)
    expected, seen, total = None, set(), 0
    with tarfile.open(archive, "r|") as tar:
        for member in tar:
            name = member.name
            if not member.isfile() or member.sparse or name in seen:
                raise ValueError("backup contains non-regular or duplicate members")
            if expected is None:
                if name != "manifest.json" or member.size > limits.max_json_bytes:
                    raise ValueError("backup must begin with a bounded manifest")
                manifest = json.load(tar.extractfile(member))
                if manifest.get("format") != "bizdar-backup-v1":
                    raise ValueError("unsupported backup format")
                expected = manifest["files"]
                if not 1 <= len(expected) <= limits.max_files or "database.dump" not in expected:
                    raise ValueError("invalid recovery file inventory")
                for path, entry in expected.items():
                    if path.startswith("artifacts/"):
                        match = ARTIFACT.fullmatch(path[10:])
                        if not match or match[1] != match[2][:2] or match[2] != entry["sha256"]:
                            raise ValueError("invalid artifact inventory path")
                    allowed = path == "database.dump" or (
                        path.startswith("artifacts/") and ARTIFACT.fullmatch(path[10:])
                    )
                    if (
                        not allowed
                        or type(entry["bytes"]) is not int
                        or entry["bytes"] < 0
                        or not DIGEST.fullmatch(entry["sha256"])
                    ):
                        raise ValueError("invalid backup file entry")
                seen.add(name)
                continue
            if name not in expected or member.size != expected[name]["bytes"]:
                raise ValueError("backup member differs from manifest")
            total += member.size
            if total > limits.max_bytes:
                raise ValueError("backup members exceed byte limit")
            target = staging / name
            target.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            with target.open("xb") as output:
                target.chmod(0o600)
                stream = tar.extractfile(member)
                while block := stream.read(65536):
                    output.write(block)
                output.flush()
                if name.startswith("artifacts/"):
                    os.fchmod(output.fileno(), 0o400)
                os.fsync(output.fileno())
            if file_hash(target) != expected[name]["sha256"]:
                raise ValueError("backup member checksum mismatch")
            seen.add(name)
    if expected is None or seen != {"manifest.json", *expected}:
        raise ValueError("backup inventory incomplete")
    archive.unlink()
    return manifest


def _sync_directory(path):
    fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        os.fchmod(fd, 0o700)
        os.fsync(fd)
    finally:
        os.close(fd)


def require_empty(conn):
    # An empty dedicated database may retain the default public schema and plpgsql.
    if conn.execute(
        "SELECT EXISTS(SELECT 1 FROM pg_class c JOIN pg_namespace n "
        "ON n.oid=c.relnamespace WHERE n.nspname !~ '^pg_' "
        "AND n.nspname<>'information_schema') OR EXISTS(SELECT 1 FROM pg_proc p "
        "JOIN pg_namespace n ON n.oid=p.pronamespace WHERE n.nspname !~ '^pg_' "
        "AND n.nspname<>'information_schema') AS occupied"
    ).fetchone()["occupied"]:
        raise ValueError("restore requires a fresh empty dedicated database")


def quarantine(conn):
    context = conn.execute(
        "SELECT d.datname,d.datdba=(SELECT oid FROM pg_roles WHERE rolname=current_user) AS owned,"
        "EXISTS(SELECT 1 FROM aclexplode(d.datacl) a WHERE a.grantee NOT IN (0,d.datdba) "
        "AND a.privilege_type='CONNECT') AS shared FROM pg_database d "
        "WHERE d.datname=current_database()"
    ).fetchone()
    if not context["owned"] or context["shared"]:
        raise ValueError("restore target must be owned exclusively by its recovery administrator")
    if conn.execute(
        "SELECT EXISTS(SELECT 1 FROM pg_stat_activity WHERE datname=current_database() "
        "AND usename<>current_user) AS active"
    ).fetchone()["active"]:
        raise ValueError("restore target has other active users")
    conn.execute(
        sql.SQL("REVOKE CONNECT ON DATABASE {} FROM PUBLIC").format(
            sql.Identifier(context["datname"])
        )
    )


def restore_backup(
    source: Path, dsn, artifacts: Path, key: bytes, tools: PgTools, *, limits=DEFAULT_LIMITS
):
    """Restore to empty storage and verify it. Result is quarantined, never activated."""
    if artifacts.exists() or artifacts.is_symlink():
        raise FileExistsError("restore artifact destination must not exist")
    with connect(dsn) as conn:
        require_empty(conn)
        tools.check(conn.info.server_version)
    with tempfile.TemporaryDirectory(prefix=".restore-stage-", dir=artifacts.parent) as temporary:
        staging = Path(temporary)
        manifest = unpack_backup(source, staging, key, limits)
        with connect(dsn) as conn:
            require_empty(conn)
            quarantine(conn)
            if conn.info.server_version // 10000 != manifest["postgres_version"] // 10000:
                raise ValueError("restore requires the original PostgreSQL major version")
        tools.restore(dsn, staging / "database.dump")
        with connect(dsn) as conn:
            conn.execute(
                sql.SQL("REVOKE ALL ON ALL FUNCTIONS IN SCHEMA {} FROM PUBLIC").format(
                    sql.Identifier(manifest["schema"])
                )
            )
        with connect(dsn) as conn, conn.transaction():
            conn.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
            conn.execute("SET LOCAL timezone='UTC'")
            conn.execute("SET LOCAL statement_timeout='120s'")
            target_identity = source_identity(conn, manifest["schema"])
            tables, _ = inventory(conn, manifest["schema"], limits=limits)
            if tables != manifest["tables"]:
                raise ValueError(
                    "restored database counts or logical hashes differ; keep quarantined"
                )
        # Tokens captured from the old deployment must never authorize a restored write,
        # even when their original lease deadline has not elapsed yet.
        with connect(dsn) as conn, conn.transaction():
            conn.execute(
                sql.SQL("SET LOCAL search_path TO pg_catalog,{},pg_temp").format(
                    sql.Identifier(manifest["schema"])
                )
            )
            conn.execute("SET LOCAL lock_timeout='5s'")
            conn.execute("SET LOCAL statement_timeout='120s'")
            conn.execute(
                "UPDATE jobs SET lease_until=clock_timestamp()-interval '1 second' "
                "WHERE status='running'"
            )
            fenced_jobs = conn.execute("SELECT bizdar_reap_jobs() AS n").fetchone()["n"]
            held_budgets = conn.execute(
                "SELECT count(*) AS n FROM budget_reservations WHERE state='held'"
            ).fetchone()["n"]
            # A snapshot cannot establish today's source/contact policy. Keep
            # history but invalidate its action approvals before role provisioning.
            source_holds = conn.execute(
                "UPDATE source_registry SET policy_status='unknown' WHERE policy_status='allowed'"
            ).rowcount
            route_holds = conn.execute(
                "UPDATE contact_routes SET status='unresolved' WHERE status='verified'"
            ).rowcount
            policy_holds = conn.execute("DELETE FROM campaign_policy_heads").rowcount
            restore_id = uuid4()
            audit_body = {
                "source": manifest["source"],
                "snapshot_at": manifest["snapshot_at"],
                "fenced_jobs": fenced_jobs,
                "held_budget_reservations": held_budgets,
                "source_approvals_held": source_holds,
                "contact_approvals_held": route_holds,
                "policy_heads_invalidated": policy_holds,
                "action_approvals_invalidated": True,
            }
            conn.execute(
                "INSERT INTO audit_events(actor,action,entity_id,payload,payload_sha256,reason) "
                "SELECT 'recovery_admin','recovery.snapshot_restored',%s,payload,"
                "encode(sha256(convert_to(payload::text,'UTF8')),'hex'),"
                "'Verified snapshot restored into administrator-only quarantine' "
                "FROM (SELECT %s::jsonb AS payload) body",
                (restore_id, Jsonb(audit_body)),
            )
        restored = staging / "artifacts"
        restored.mkdir(mode=0o700, exist_ok=True)
        for directory, _, _ in os.walk(restored, topdown=False, followlinks=False):
            _sync_directory(Path(directory))
        os.rename(restored, artifacts)
        # Persist the published name without changing the parent directory permissions.
        parent = os.open(artifacts.parent, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            os.fsync(parent)
        finally:
            os.close(parent)
    return {
        "verified": True,
        "restore_id": str(restore_id),
        "quarantined": True,
        "snapshot_at": manifest["snapshot_at"],
        "tables": tables,
        "artifacts": len(manifest["files"]) - 1,
        "current_privacy_replay_required": True,
        "source": manifest["source"],
        "target": target_identity,
        "artifact_root": str(artifacts.resolve()),
        "fenced_jobs": fenced_jobs,
        "held_budget_reservations": held_budgets,
        "source_approvals_held": source_holds,
        "contact_approvals_held": route_holds,
        "policy_heads_invalidated": policy_holds,
        "action_approvals_invalidated": True,
    }
