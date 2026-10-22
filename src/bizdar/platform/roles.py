"""Administrator-only provisioning of a non-login owner and bounded runtime roles."""

import re

import psycopg
from psycopg import sql

from bizdar.platform.database import require_idle

WORKER_FUNCTIONS = {
    "bizdar_enqueue_job",
    "bizdar_claim_job",
    "bizdar_heartbeat_job",
    "bizdar_finish_job",
    "bizdar_fail_job",
    "bizdar_reap_jobs",
    "bizdar_reserve_budget",
    "bizdar_settle_budget",
    "bizdar_publish_rank",
    "bizdar_publish_daily_delivery",
}


def provision_roles(
    conn: psycopg.Connection,
    prefix: str,
    *,
    worker_password: str,
    reader_password: str,
    operator_password: str | None = None,
) -> dict[str, str]:
    """Use a dedicated application database/schema and a role-managing admin connection.

    Existing roles must be explicitly managed by this operation and have no memberships.
    Plaintext passwords never appear in the SQL sent to the server; libpq creates SCRAM verifiers.
    """
    require_idle(conn)
    if not re.fullmatch(r"bizdar_[a-f0-9]{12}", prefix):
        raise ValueError("runtime role prefix must be bizdar_ plus twelve lowercase hex digits")
    credentials = {"worker": worker_password, "reader": reader_password}
    if operator_password is not None:
        credentials["operator"] = operator_password
    if any(not re.fullmatch(r"[a-f0-9]{64}", value) for value in credentials.values()):
        raise ValueError("runtime passwords must be 32 random bytes encoded as lowercase hex")
    context = conn.execute(
        "SELECT current_database() AS database,current_schema() AS schema,current_user AS owner"
    ).fetchone()
    schema = context["schema"]
    if schema in {"pg_catalog", "information_schema", None} or schema.startswith("pg_"):
        raise ValueError("provision roles only in a dedicated application schema")
    roles = {kind: f"{prefix}_{kind}" for kind in ("owner", *credentials)}
    runtime_roles = sql.SQL(",").join(sql.Identifier(roles[k]) for k in credentials)
    restored, activated = None, False
    with conn.transaction():
        conn.execute("SET LOCAL lock_timeout='5s'")
        conn.execute("SET LOCAL statement_timeout='10s'")
        conn.execute(
            "SELECT pg_advisory_xact_lock(hashtext(current_database()),hashtext(%s))", (prefix,)
        )
        if not conn.execute(
            "SELECT EXISTS(SELECT 1 FROM bizdar_schema_migrations "
            "WHERE name='0008_private_runtime_permissions.sql') AS ready"
        ).fetchone()["ready"]:
            raise ValueError("apply the runtime permission migration before provisioning roles")
        if conn.execute(
            "SELECT EXISTS(SELECT 1 FROM pg_tables WHERE schemaname=%s "
            "AND tablename='audit_events') AS present",
            (schema,),
        ).fetchone()["present"]:
            audit = sql.Identifier(schema, "audit_events")
            restored = conn.execute(
                sql.SQL(
                    "SELECT entity_id,recorded_at,"
                    "payload->>'action_approvals_invalidated' AS approvals_invalidated FROM {} "
                    "WHERE action='recovery.snapshot_restored' "
                    "ORDER BY recorded_at DESC,id DESC LIMIT 1"
                ).format(audit)
            ).fetchone()
            if restored:
                activated = conn.execute(
                    sql.SQL(
                        "SELECT EXISTS(SELECT 1 FROM {} WHERE "
                        "action='recovery.runtime_roles_provisioned' AND entity_id=%s "
                        "AND recorded_at>=%s) AS activated"
                    ).format(audit),
                    (restored["entity_id"], restored["recorded_at"]),
                ).fetchone()["activated"]
            if restored and not activated and restored["approvals_invalidated"] != "true":
                raise ValueError(
                    "legacy quarantined restore lacks action approval invalidation; "
                    "repeat isolated restore with the current recovery command"
                )
            if (
                restored
                and not activated
                and not conn.execute(
                    sql.SQL(
                        "SELECT EXISTS(SELECT 1 FROM {} WHERE action='recovery.holds_replayed' "
                        "AND entity_id=%s AND recorded_at>=%s AND "
                        "(payload->>'journal_captured_at')::timestamptz "
                        ">=clock_timestamp()-interval '24 hours' "
                        "AND (payload->>'journal_captured_at')::timestamptz "
                        "<=clock_timestamp()+interval '60 seconds') AS replayed"
                    ).format(audit),
                    (restored["entity_id"], restored["recorded_at"]),
                ).fetchone()["replayed"]
            ):
                raise ValueError(
                    "quarantined restore requires fresh verified hold replay "
                    "before runtime role provisioning"
                )
        for kind, name in roles.items():
            comment = f"bizdar runtime:{context['database']}:{schema}:{kind}"
            existing = conn.execute(
                "SELECT oid,shobj_description(oid,'pg_authid') AS managed FROM pg_roles "
                "WHERE rolname=%s",
                (name,),
            ).fetchone()
            if existing:
                if existing["managed"] != comment:
                    raise ValueError("refusing to modify an unmanaged or differently scoped role")
                if conn.execute(
                    "SELECT EXISTS(SELECT 1 FROM pg_auth_members "
                    "WHERE member=%s OR roleid=%s) AS linked",
                    (existing["oid"], existing["oid"]),
                ).fetchone()["linked"]:
                    raise ValueError("managed runtime roles must not have role memberships")
            else:
                conn.execute(sql.SQL("CREATE ROLE {} NOLOGIN").format(sql.Identifier(name)))
                conn.execute(
                    sql.SQL("COMMENT ON ROLE {} IS {}").format(
                        sql.Identifier(name), sql.Literal(comment)
                    )
                )
            conn.execute(
                sql.SQL(
                    "ALTER ROLE {} NOSUPERUSER NOCREATEDB NOCREATEROLE "
                    "NOREPLICATION NOBYPASSRLS NOINHERIT {}"
                ).format(sql.Identifier(name), sql.SQL("NOLOGIN" if kind == "owner" else "LOGIN"))
            )
            if kind != "owner":
                password = credentials[kind]
                verifier = conn.pgconn.encrypt_password(
                    password.encode(), name.encode(), b"scram-sha-256"
                )
                conn.execute(
                    sql.SQL("ALTER ROLE {} PASSWORD {}").format(
                        sql.Identifier(name), sql.Literal(verifier.decode())
                    )
                )
                conn.execute(
                    sql.SQL("ALTER ROLE {} SET search_path TO pg_catalog,{},pg_temp").format(
                        sql.Identifier(name), sql.Identifier(schema)
                    )
                )
        owner = sql.Identifier(roles["owner"])
        conn.execute(sql.SQL("ALTER SCHEMA {} OWNER TO {}").format(sql.Identifier(schema), owner))
        conn.execute(
            sql.SQL("REVOKE CREATE ON SCHEMA {} FROM PUBLIC").format(sql.Identifier(schema))
        )
        tables = conn.execute(
            "SELECT c.relname,c.relkind FROM pg_class c JOIN pg_namespace n "
            "ON n.oid=c.relnamespace WHERE n.nspname=%s "
            "AND c.relkind IN ('r','p','v','m','S')",
            (schema,),
        ).fetchall()
        for table in tables:
            target = sql.Identifier(schema, table["relname"])
            kind = {"v": "VIEW", "m": "MATERIALIZED VIEW", "S": "SEQUENCE"}.get(
                table["relkind"], "TABLE"
            )
            conn.execute(sql.SQL("ALTER {} {} OWNER TO {}").format(sql.SQL(kind), target, owner))
            conn.execute(sql.SQL("REVOKE ALL ON {} FROM PUBLIC,{}").format(target, runtime_roles))
            # Table-level REVOKE does not remove separately granted column privileges.
            attributes = conn.execute(
                "SELECT a.attname FROM pg_attribute a JOIN pg_class c "
                "ON c.oid=a.attrelid JOIN pg_namespace n ON n.oid=c.relnamespace "
                "WHERE n.nspname=%s AND c.relname=%s AND a.attnum>0 "
                "AND NOT a.attisdropped ORDER BY a.attnum",
                (schema, table["relname"]),
            ).fetchall()
            if table["relkind"] != "S":
                conn.execute(
                    sql.SQL("REVOKE ALL ({}) ON {} FROM PUBLIC,{}").format(
                        sql.SQL(",").join(sql.Identifier(a["attname"]) for a in attributes),
                        target,
                        runtime_roles,
                    )
                )
            if table["relname"] == "jobs":
                columns = sql.SQL(
                    "(id,schema_version,job_type,input_fingerprint,payload_ref,entity_id,mission_id,"
                    "status,available_at,attempt_count,max_attempts,worker_id,result_ref,last_error,"
                    "created_at,completed_at,lease_until,extensions)"
                )
            else:
                columns = sql.SQL("")
            for kind in credentials:
                conn.execute(
                    sql.SQL("GRANT SELECT {} ON {} TO {}").format(
                        columns, target, sql.Identifier(roles[kind])
                    )
                )
        for function in conn.execute(
            "SELECT p.oid::regprocedure AS signature,p.proname "
            "FROM pg_proc p JOIN pg_namespace n ON n.oid=p.pronamespace "
            "WHERE n.nspname=%s AND left(p.proname,7)='bizdar_'",
            (schema,),
        ).fetchall():
            target = sql.SQL(str(function["signature"]))  # PostgreSQL-quoted regprocedure identity.
            conn.execute(sql.SQL("ALTER FUNCTION {} OWNER TO {}").format(target, owner))
            # New migrations may add functions after the initial hardening migration.
            conn.execute(
                sql.SQL("ALTER FUNCTION {} SET search_path TO pg_catalog,{},pg_temp").format(
                    target, sql.Identifier(schema)
                )
            )
            conn.execute(
                sql.SQL("REVOKE ALL ON FUNCTION {} FROM PUBLIC,{}").format(target, runtime_roles)
            )
            if function["proname"] in WORKER_FUNCTIONS:
                conn.execute(
                    sql.SQL("GRANT EXECUTE ON FUNCTION {} TO {}").format(
                        target, sql.Identifier(roles["worker"])
                    )
                )
            elif (
                function["proname"]
                in {
                    "bizdar_record_sales_event",
                    "bizdar_record_cost_event",
                    "bizdar_suppress_command",
                    "bizdar_workflow_record",
                    "bizdar_record_export",
                    "bizdar_export_preview",
                }
                and "operator" in roles
            ):
                conn.execute(
                    sql.SQL("GRANT EXECUTE ON FUNCTION {} TO {}").format(
                        target, sql.Identifier(roles["operator"])
                    )
                )
            elif function["proname"] in {
                "bizdar_is_suppressed",
                "bizdar_action_eligibility",
                "bizdar_review_capacity",
                "bizdar_repair_proof_context",
                "bizdar_daily_delivery_current",
            }:
                conn.execute(
                    sql.SQL("GRANT EXECUTE ON FUNCTION {} TO {}").format(target, runtime_roles)
                )
        for kind in credentials:
            role = sql.Identifier(roles[kind])
            conn.execute(
                sql.SQL("REVOKE ALL ON SCHEMA {} FROM {}").format(sql.Identifier(schema), role)
            )
            conn.execute(
                sql.SQL("REVOKE CREATE ON DATABASE {} FROM {}").format(
                    sql.Identifier(context["database"]), role
                )
            )
            conn.execute(
                sql.SQL("GRANT USAGE ON SCHEMA {} TO {}").format(sql.Identifier(schema), role)
            )
            conn.execute(
                sql.SQL("GRANT CONNECT ON DATABASE {} TO {}").format(
                    sql.Identifier(context["database"]), role
                )
            )
        if restored and not activated:
            conn.execute(
                sql.SQL(
                    "INSERT INTO {}(actor,action,entity_id,payload,payload_sha256,reason) "
                    "SELECT 'runtime_admin','recovery.runtime_roles_provisioned',%s,payload,"
                    "encode(sha256(convert_to(payload::text,'UTF8')),'hex'),"
                    "'Runtime access provisioned after hold replay; action approvals stay held' "
                    "FROM (SELECT jsonb_build_object('role_prefix',%s::text) AS payload) body"
                ).format(sql.Identifier(schema, "audit_events")),
                (restored["entity_id"], prefix),
            )
    return roles
