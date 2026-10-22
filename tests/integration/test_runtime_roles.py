from datetime import UTC, datetime
from uuid import uuid4

import psycopg
import pytest
from psycopg import sql

from bizdar.contracts.jobs import JobEnvelope
from bizdar.platform.jobs import JobQueue
from bizdar.platform.roles import provision_roles

pytestmark = pytest.mark.integration


def task():
    return JobEnvelope(
        schema_version="1.0",
        job_id=uuid4(),
        job_type="catalog_search",
        input_fingerprint=uuid4().hex * 2,
        payload_ref="urn:sha256:" + "a" * 64,
        available_at=datetime.now(UTC),
    )


def test_runtime_logins_are_nonsuperuser_and_cannot_bypass_writer(runtime_roles):
    for kind in ("worker", "reader", "operator"):
        with runtime_roles.connect(kind) as conn:
            role = conn.execute(
                "SELECT rolsuper,rolcreatedb,rolcreaterole,rolbypassrls,rolreplication "
                "FROM pg_roles WHERE rolname=current_user"
            ).fetchone()
            assert not any(role.values())
            assert conn.execute("SELECT count(*) FROM businesses").fetchone()["count"] == 0
            for statement in [
                "UPDATE jobs SET status='dead'",
                "DELETE FROM suppressions",
                "INSERT INTO predictions(payload) VALUES ('{}')",
                "CREATE TABLE arbitrary_table(id integer)",
                "TRUNCATE ranking_entries",
                "SELECT lease_token FROM jobs",
            ]:
                with pytest.raises(psycopg.errors.InsufficientPrivilege):
                    conn.execute(statement)
            if kind in {"reader", "operator"}:
                with pytest.raises(psycopg.errors.InsufficientPrivilege):
                    JobQueue(conn).enqueue(task())
            with pytest.raises(psycopg.errors.InsufficientPrivilege):
                conn.execute(
                    sql.SQL("SET ROLE {}").format(sql.Identifier(runtime_roles.names["owner"]))
                )


def test_worker_queue_functions_ignore_temp_table_shadowing(runtime_roles, database):
    with runtime_roles.connect("worker") as conn:
        conn.execute("CREATE TEMP TABLE jobs(id integer)")
        # An explicit caller-controlled path cannot redirect SECURITY DEFINER internals.
        schema = conn.execute(
            "SELECT n.nspname FROM pg_namespace n JOIN pg_roles r "
            "ON r.oid=n.nspowner WHERE r.rolname=%s",
            (runtime_roles.names["owner"],),
        ).fetchone()["nspname"]
        conn.execute(
            sql.SQL("SET search_path TO pg_temp,{},pg_catalog").format(sql.Identifier(schema))
        )
        queue = JobQueue(conn)
        job = task()
        assert queue.enqueue(job) == job.job_id
        claim = queue.claim("restricted-worker")
        assert claim.job_id == job.job_id
        queue.heartbeat(claim.job_id, claim.lease_token)
        queue.finish(claim.job_id, claim.lease_token, result_ref="fixture-result")
        assert conn.execute("SELECT count(*) FROM pg_temp.jobs").fetchone()["count"] == 0
    with database.connect() as conn:
        assert (
            conn.execute("SELECT status FROM jobs WHERE id=%s", (job.job_id,)).fetchone()["status"]
            == "succeeded"
        )


def test_provision_replay_removes_drifted_column_grants(runtime_roles, database):
    with database.connect() as conn:
        conn.execute(
            sql.SQL("GRANT UPDATE(status) ON jobs TO {}").format(
                sql.Identifier(runtime_roles.names["worker"])
            )
        )
        schema = conn.execute("SELECT current_schema() AS name").fetchone()["name"]
        conn.execute(
            sql.SQL("GRANT CREATE ON SCHEMA {} TO {}").format(
                sql.Identifier(schema), sql.Identifier(runtime_roles.names["worker"])
            )
        )
        prefix = runtime_roles.names["worker"].removesuffix("_worker")
        assert (
            provision_roles(
                conn,
                prefix,
                worker_password=runtime_roles.passwords["worker"],
                reader_password=runtime_roles.passwords["reader"],
                operator_password=runtime_roles.passwords["operator"],
            )
            == runtime_roles.names
        )
    with runtime_roles.connect("worker") as worker:
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            worker.execute("UPDATE jobs SET status='dead'")
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            worker.execute("CREATE TABLE privilege_drift(id integer)")


def test_newly_migrated_functions_receive_fixed_private_lookup_paths(runtime_roles, database):
    with database.connect() as conn:
        schema = conn.execute("SELECT current_schema() AS name").fetchone()["name"]
        functions = conn.execute(
            "SELECT p.proname,p.proconfig FROM pg_proc p JOIN pg_namespace n "
            "ON n.oid=p.pronamespace WHERE n.nspname=%s "
            "AND left(p.proname,7)='bizdar_'",
            (schema,),
        ).fetchall()
        assert functions
        assert any(f["proname"] == "bizdar_audit_ledger_insert" for f in functions)
        assert all(
            any(
                setting.startswith("search_path=pg_catalog, ") and setting.endswith(", pg_temp")
                for setting in f["proconfig"] or []
            )
            for f in functions
        )


def test_unmanaged_role_collision_is_transactionally_rejected(database):
    prefix = "bizdar_" + uuid4().hex[:12]
    with database.connect() as conn:
        conn.execute(sql.SQL("CREATE ROLE {} NOLOGIN").format(sql.Identifier(prefix + "_reader")))
        try:
            with pytest.raises(ValueError, match="unmanaged"):
                provision_roles(conn, prefix, worker_password="a" * 64, reader_password="b" * 64)
            assert (
                conn.execute(
                    "SELECT 1 FROM pg_roles WHERE rolname=%s", (prefix + "_owner",)
                ).fetchone()
                is None
            )
        finally:
            conn.execute(sql.SQL("DROP ROLE {}").format(sql.Identifier(prefix + "_reader")))
