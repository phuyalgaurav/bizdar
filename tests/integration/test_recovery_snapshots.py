"""Actual pg_dump/pg_restore plus verified artifacts on fresh database/storage."""

import os
from pathlib import Path
from uuid import UUID, uuid4

import psycopg
import pytest
from psycopg import sql
from psycopg.conninfo import conninfo_to_dict, make_conninfo
from psycopg.types.json import Jsonb
from test_rank_publication import cohort as cohort
from test_workflow import workflow as workflow

from bizdar.platform.database import connect
from bizdar.platform.ranks import rank_page
from bizdar.recovery.postgres import PgTools
from bizdar.recovery.snapshots import Limits, create_backup, restore_backup

pytestmark = pytest.mark.integration


@pytest.fixture
def tools():
    path = Path(os.environ.get("BIZDAR_PG_BIN", "/opt/homebrew/opt/libpq/bin"))
    if not (path / "pg_dump").is_file():
        pytest.skip(
            "set BIZDAR_PG_BIN to matching native pg_dump/pg_restore for recovery acceptance"
        )
    return PgTools(path)


@pytest.fixture
def fresh_database(workflow):
    database = workflow["roles"].database
    name = "bizdar_restore_" + uuid4().hex
    peer = os.environ.get("BIZDAR_RESTORE_TEST_DSN", database.dsn)
    with connect(peer) as conn:
        conn.execute(sql.SQL("CREATE DATABASE {} TEMPLATE template0").format(sql.Identifier(name)))
        try:
            yield make_conninfo(
                peer, dbname=name, options=conninfo_to_dict(database.dsn).get("options", "")
            )
        finally:
            conn.execute(sql.SQL("DROP DATABASE {} WITH (FORCE)").format(sql.Identifier(name)))


def test_consistent_encrypted_backup_restore_with_concurrent_write(
    workflow, fresh_database, tools, tmp_path
):
    tmp_path.chmod(0o700)
    key, target, artifacts = os.urandom(32), tmp_path / "snapshot.sealed", tmp_path / "restored"
    source = workflow["roles"].database.dsn
    added = uuid4()
    unicode_name = "सिंथेटिक व्यवसाय 🧪"
    workflow["cohort"][0].execute(
        "UPDATE businesses SET canonical_name=%s WHERE id=%s",
        (unicode_name, workflow["review"].business_id),
    )

    def after_snapshot():
        workflow["cohort"][0].execute(
            "INSERT INTO businesses(id,canonical_name,country) "
            "VALUES (%s,'After exported snapshot','US')",
            (added,),
        )

    receipt = create_backup(
        source, tmp_path / "artifacts", target, key, tools, snapshot_hook=after_snapshot
    )
    assert receipt["artifacts"] >= 6 and target.stat().st_mode & 0o777 == 0o600
    assert b"Synthetic Business" not in target.read_bytes()
    restored = restore_backup(target, fresh_database, artifacts, key, tools)
    assert restored["verified"] and restored["quarantined"]
    assert restored["current_privacy_replay_required"] is True
    assert artifacts.stat().st_mode & 0o777 == 0o700
    for path in artifacts.rglob("*"):
        assert path.stat().st_mode & 0o777 == (0o700 if path.is_dir() else 0o400)
    assert restored["tables"]["businesses"]["rows"] == 3
    assert restored["source_approvals_held"] == 1
    assert restored["contact_approvals_held"] == 1
    assert restored["policy_heads_invalidated"] == 1
    probe, password = "bizdar_probe_" + uuid4().hex[:12], os.urandom(32).hex()
    with connect(fresh_database) as admin:
        verifier = admin.pgconn.encrypt_password(
            password.encode(), probe.encode(), b"scram-sha-256"
        )
        admin.execute(
            sql.SQL("CREATE ROLE {} LOGIN PASSWORD {}").format(
                sql.Identifier(probe), sql.Literal(verifier.decode())
            )
        )
        try:
            with pytest.raises(psycopg.OperationalError, match="permission denied for database"):
                with connect(make_conninfo(fresh_database, user=probe, password=password)):
                    pytest.fail("quarantined database accepted an application connection")
        finally:
            admin.execute(sql.SQL("DROP ROLE {}").format(sql.Identifier(probe)))
    with connect(fresh_database) as conn:
        assert conn.execute("SELECT count(*) AS n FROM campaign_policy_heads").fetchone()["n"] == 0
        assert (
            conn.execute("SELECT policy_status FROM source_registry").fetchone()["policy_status"]
            == "unknown"
        )
        assert (
            conn.execute("SELECT status FROM contact_routes").fetchone()["status"] == "unresolved"
        )
        assert (
            conn.execute("SELECT count(*) AS n FROM businesses WHERE id=%s", (added,)).fetchone()[
                "n"
            ]
            == 0
        )
        assert (
            conn.execute(
                "SELECT canonical_name FROM businesses WHERE id=%s",
                (workflow["review"].business_id,),
            ).fetchone()["canonical_name"]
            == unicode_name
        )
        page = rank_page(conn, workflow["snapshot"].run_id)
        assert [entry["rank_position"] for entry in page["entries"]] == [1, 2, 3]
    assert (
        workflow["cohort"][0].execute("SELECT count(*) AS n FROM businesses").fetchone()["n"] == 4
    )
    assert not list(tmp_path.glob(".backup-stage-*"))
    assert not list(tmp_path.glob(".restore-stage-*"))
    # Existing populated databases and existing artifact destinations cannot be overwritten.
    with pytest.raises(ValueError, match="fresh empty"):
        restore_backup(target, source, tmp_path / "unused", key, tools)
    with pytest.raises(FileExistsError):
        restore_backup(target, fresh_database, artifacts, key, tools)


def test_missing_artifact_aborts_without_publishing_generation(workflow, tools, tmp_path):
    tmp_path.chmod(0o700)
    target = tmp_path / "missing.sealed"
    artifact = workflow["cohort"][4][0].packet.captures[0]
    (tmp_path / "artifacts" / artifact.path).unlink()
    with pytest.raises(FileNotFoundError):
        create_backup(
            workflow["roles"].database.dsn, tmp_path / "artifacts", target, os.urandom(32), tools
        )
    assert not target.exists() and not list(tmp_path.glob(".backup-stage-*"))


def test_dump_budget_failure_retains_original_generation(workflow, tools, tmp_path):
    tmp_path.chmod(0o700)
    source = workflow["roles"].database.dsn
    target, key = tmp_path / "small.sealed", os.urandom(32)
    with pytest.raises(ValueError, match="byte limit"):
        create_backup(
            source, tmp_path / "artifacts", target, key, tools, limits=Limits(max_bytes=1024)
        )
    assert not target.exists()
    target.write_bytes(b"previous generation")
    with pytest.raises(FileExistsError):
        create_backup(source, tmp_path / "artifacts", target, key, tools)
    assert target.read_bytes() == b"previous generation"


def test_tampered_archive_never_touches_fresh_database(workflow, fresh_database, tools, tmp_path):
    tmp_path.chmod(0o700)
    target, key = tmp_path / "tampered.sealed", os.urandom(32)
    create_backup(workflow["roles"].database.dsn, tmp_path / "artifacts", target, key, tools)
    body = bytearray(target.read_bytes())
    body[-1] ^= 1
    target.write_bytes(body)
    with pytest.raises(ValueError, match="authentication"):
        restore_backup(target, fresh_database, tmp_path / "unused", key, tools)
    with connect(fresh_database) as conn:
        assert (
            conn.execute(
                "SELECT count(*) AS n FROM pg_tables WHERE schemaname !~ '^pg_' "
                "AND schemaname<>'information_schema'"
            ).fetchone()["n"]
            == 0
        )


def test_expired_missing_capture_is_omitted_without_losing_structured_artifacts(
    workflow, fresh_database, tools, tmp_path
):
    tmp_path.chmod(0o700)
    conn = workflow["cohort"][0]
    capture = workflow["cohort"][4][0].packet.captures[0]
    # The cohort shares the raw capture bytes: every registration must be expired.
    conn.execute("UPDATE evidence_artifacts SET expires_at=clock_timestamp()-interval '1 second'")
    (tmp_path / "artifacts" / capture.path).unlink()
    key, target = os.urandom(32), tmp_path / "expired.sealed"
    create_backup(workflow["roles"].database.dsn, tmp_path / "artifacts", target, key, tools)
    result = restore_backup(target, fresh_database, tmp_path / "restored", key, tools)
    assert result["verified"] and result["artifacts"] >= 6
    assert not (tmp_path / "restored" / capture.path).exists()
    assert list((tmp_path / "restored/sha256").glob("*/*"))


def test_restored_worker_rejects_old_token_and_publishes_with_new_lease(
    workflow, fresh_database, tools, tmp_path
):
    from datetime import UTC, datetime, timedelta

    from test_rank_publication import queued

    from bizdar.platform import ranks
    from bizdar.platform.artifacts import ArtifactStore
    from bizdar.platform.jobs import JobQueue, StaleLeaseError
    from bizdar.recovery.journal import export_journal, replay_journal
    from bizdar.recovery.snapshots import file_hash

    tmp_path.chmod(0o700)
    snapshot, old_claim = queued(
        workflow["cohort"],
        campaign=workflow["review"].campaign_id,
        cutoff=workflow["cohort"][3] + timedelta(seconds=1),
    )
    target, key = tmp_path / "worker.sealed", os.urandom(32)
    create_backup(workflow["roles"].database.dsn, tmp_path / "artifacts", target, key, tools)
    journal = tmp_path / "latest-worker-holds.sealed"
    export_journal(workflow["roles"].database.dsn, journal, key)
    receipt = restore_backup(target, fresh_database, tmp_path / "restarted", key, tools)
    assert receipt["fenced_jobs"] == 1
    from bizdar.platform.roles import provision_roles

    credentials = {kind: os.urandom(32).hex() for kind in ("worker", "reader", "operator")}
    with connect(fresh_database) as admin:
        prefix = "bizdar_" + uuid4().hex[:12]

        def provision():
            return provision_roles(
                admin,
                prefix,
                worker_password=credentials["worker"],
                reader_password=credentials["reader"],
                operator_password=credentials["operator"],
            )

        with pytest.raises(ValueError, match="fresh verified hold replay"):
            provision()
        for entity, captured in [
            (uuid4(), datetime.now(UTC)),
            (UUID(receipt["restore_id"]), datetime.now(UTC) - timedelta(days=2)),
        ]:
            admin.execute(
                "INSERT INTO audit_events(actor,action,entity_id,payload,payload_sha256,reason) "
                "SELECT 'synthetic_admin','recovery.holds_replayed',%s,payload,"
                "encode(sha256(convert_to(payload::text,'UTF8')),'hex'),"
                "'Synthetic wrong or aged replay' "
                "FROM (SELECT %s::jsonb AS payload) body",
                (entity, Jsonb({"journal_captured_at": captured.isoformat()})),
            )
            with pytest.raises(ValueError, match="fresh verified hold replay"):
                provision()
        replay_journal(
            journal,
            fresh_database,
            tmp_path / "restarted",
            key,
            restore_receipt=receipt,
            expected_sha256=file_hash(journal),
        )
        roles = provision()
        try:
            assert provision() == roles
            assert (
                admin.execute(
                    "SELECT count(*) AS n FROM audit_events "
                    "WHERE action='recovery.runtime_roles_provisioned'"
                ).fetchone()["n"]
                == 1
            )
            with (
                connect(
                    make_conninfo(
                        fresh_database, user=roles["worker"], password=credentials["worker"]
                    )
                ) as conn,
                ArtifactStore(tmp_path / "restarted") as store,
            ):
                assert (
                    conn.execute(
                        "SELECT rolsuper FROM pg_roles WHERE rolname=current_user"
                    ).fetchone()["rolsuper"]
                    is False
                )
                with pytest.raises(StaleLeaseError):
                    ranks.publish_rank(conn, old_claim, store)
                queue = JobQueue(conn)
                fresh = queue.claim("synthetic-recovered-worker", job_types=["rank_refresh"])
                assert (
                    fresh.job_id == old_claim.job_id and fresh.lease_token != old_claim.lease_token
                )
                assert ranks.publish_rank(conn, fresh, store) == snapshot.run_id
                assert (
                    ranks.current_rank_id(conn, workflow["review"].campaign_id) == snapshot.run_id
                )
                with pytest.raises(StaleLeaseError):
                    ranks.publish_rank(conn, fresh, store)

        finally:
            admin.execute(
                sql.SQL("REASSIGN OWNED BY {} TO {}").format(
                    sql.Identifier(roles["owner"]), sql.Identifier(admin.info.user)
                )
            )
            for role in roles.values():
                admin.execute(sql.SQL("DROP OWNED BY {}").format(sql.Identifier(role)))
                admin.execute(sql.SQL("DROP ROLE {}").format(sql.Identifier(role)))


def test_snapshot_inventory_enforces_json_and_reference_limits(workflow, tools, tmp_path):
    tmp_path.chmod(0o700)
    source, key = workflow["roles"].database.dsn, os.urandom(32)
    with pytest.raises(ValueError, match="JSON limit"):
        create_backup(
            source,
            tmp_path / "artifacts",
            tmp_path / "large-row.sealed",
            key,
            tools,
            limits=Limits(max_json_bytes=100),
        )
    with pytest.raises(ValueError, match="file limit"):
        create_backup(
            source,
            tmp_path / "artifacts",
            tmp_path / "many-refs.sealed",
            key,
            tools,
            limits=Limits(max_files=1),
        )
    assert not list(tmp_path.glob("*.sealed"))


def test_legacy_restore_without_action_invalidation_cannot_provision_runtime(
    workflow, fresh_database, tools, tmp_path
):
    from bizdar.platform.roles import provision_roles

    tmp_path.chmod(0o700)
    backup, key = tmp_path / "legacy.sealed", os.urandom(32)
    create_backup(workflow["roles"].database.dsn, tmp_path / "artifacts", backup, key, tools)
    restore_backup(backup, fresh_database, tmp_path / "legacy-restored", key, tools)
    with connect(fresh_database) as conn:
        # Model the audit marker written by the earlier recovery implementation.
        conn.execute(
            "INSERT INTO audit_events(actor,action,entity_id,payload,payload_sha256,reason) "
            "SELECT 'synthetic_legacy','recovery.snapshot_restored',%s,payload,"
            "encode(sha256(convert_to(payload::text,'UTF8')),'hex'),"
            "'Synthetic legacy restore marker' "
            "FROM (SELECT '{}'::jsonb AS payload) body",
            (uuid4(),),
        )
        with pytest.raises(ValueError, match="legacy quarantined restore"):
            provision_roles(
                conn,
                "bizdar_" + uuid4().hex[:12],
                worker_password=os.urandom(32).hex(),
                reader_password=os.urandom(32).hex(),
            )


def test_plaintext_staging_stays_on_source_side_of_backup_destination(workflow, tools, tmp_path):
    from bizdar.recovery.postgres import PgTools

    tmp_path.chmod(0o700)
    external = tmp_path / "separate-backup-directory"
    external.mkdir(mode=0o700)

    class InspectStaging(PgTools):
        def dump(self, dsn, schema, snapshot, target, *, max_bytes):
            assert target.parent.parent == tmp_path
            assert external not in target.parents
            return super().dump(dsn, schema, snapshot, target, max_bytes=max_bytes)

    backup = external / "only-encrypted.sealed"
    create_backup(
        workflow["roles"].database.dsn,
        tmp_path / "artifacts",
        backup,
        os.urandom(32),
        InspectStaging(tools.directory),
    )
    assert list(external.iterdir()) == [backup]
    assert not list(tmp_path.glob(".backup-stage-*"))
