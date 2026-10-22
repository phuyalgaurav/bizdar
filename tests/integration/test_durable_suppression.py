from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from uuid import uuid4

import psycopg
import pytest

from bizdar.contracts.api import SuppressionCommand
from bizdar.platform.jobs import InputConflictError
from bizdar.platform.suppressions import eligible_business_ids, suppress

pytestmark = pytest.mark.integration


def business(conn, parent=None):
    identifier = uuid4()
    conn.execute(
        "INSERT INTO businesses(id,canonical_name,country,parent_id) "
        "VALUES (%s,'Synthetic','US',%s)",
        (identifier, parent),
    )
    return identifier


def command(scope, target):
    return SuppressionCommand(
        schema_version="1.0",
        suppression_id=uuid4(),
        scope=scope,
        target_key=str(target),
        reason="Synthetic opt-out",
        effective_at=datetime.now(UTC),
    )


def test_account_exclusion_survives_reparenting_branch_expansion_and_reimport(database):
    with database.connect() as conn:
        parent = business(conn)
        child = business(conn, parent)
        grandchild = business(conn, child)
        unrelated = business(conn)
        suppress(conn, command("account", parent))
        conn.execute("UPDATE businesses SET parent_id=%s WHERE id=%s", (unrelated, child))
        later = business(conn, parent)
        conn.execute(
            "INSERT INTO businesses(id,canonical_name,country) VALUES (%s,'Reimport','US') "
            "ON CONFLICT(id) DO UPDATE SET canonical_name=EXCLUDED.canonical_name",
            (child,),
        )
        assert eligible_business_ids(conn, [parent, child, grandchild, later, unrelated]) == [
            unrelated
        ]
        row = conn.execute(
            "SELECT identity_revision FROM businesses WHERE id=%s", (child,)
        ).fetchone()
        assert row["identity_revision"] == 3


def test_linking_existing_subtree_to_suppressed_account_retains_exclusion_after_unlink(database):
    with database.connect() as conn:
        parent = business(conn)
        child = business(conn)
        grandchild = business(conn, child)
        suppress(conn, command("account", parent))
        conn.execute("UPDATE businesses SET parent_id=%s WHERE id=%s", (parent, child))
        conn.execute("UPDATE businesses SET parent_id=NULL WHERE id=%s", (child,))
        assert eligible_business_ids(conn, [child, grandchild]) == []


def test_cycles_and_manual_revision_rollback_are_rejected_or_ignored(database):
    with database.connect() as conn:
        parent = business(conn)
        child = business(conn, parent)
        with pytest.raises(psycopg.errors.CheckViolation, match="cycle"):
            conn.execute("UPDATE businesses SET parent_id=%s WHERE id=%s", (child, parent))
        conn.execute(
            "UPDATE businesses SET canonical_name='Changed',identity_revision=0 WHERE id=%s",
            (child,),
        )
        assert (
            conn.execute(
                "SELECT identity_revision FROM businesses WHERE id=%s", (child,)
            ).fetchone()["identity_revision"]
            == 2
        )
        with pytest.raises(psycopg.errors.CheckViolation, match="stable"):
            conn.execute("UPDATE businesses SET id=%s WHERE id=%s", (uuid4(), child))


@pytest.mark.parametrize(
    "domain,excluded",
    [
        ("example.org", True),
        ("www.example.org", True),
        ("Deep.WWW.Example.ORG.", True),
        ("notexample.org", False),
        ("example.org.evil.test", False),
        ("other.org", False),
    ],
)
def test_domain_suppression_covers_subdomains_on_label_boundaries(database, domain, excluded):
    with database.connect() as conn:
        identifier = business(conn)
        suppress(conn, command("domain", "example.org"))
        assert eligible_business_ids(conn, [identifier], domain=domain) == (
            [] if excluded else [identifier]
        )


def test_operator_can_suppress_idempotently_without_granting_worker_permissions(
    database, runtime_roles
):
    with database.connect() as conn:
        identifier = business(conn)
    request = command("business", identifier)
    with runtime_roles.connect("operator") as operator:
        assert suppress(operator, request, actor="synthetic_operator") == request.suppression_id
        suppress(operator, request, actor="synthetic_operator")
        with pytest.raises(InputConflictError):
            suppress(
                operator,
                request.model_copy(update={"reason": "Changed reason"}),
                actor="synthetic_operator",
            )
    with runtime_roles.connect("worker") as worker:
        assert eligible_business_ids(worker, [identifier]) == []
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            suppress(worker, command("business", identifier))
    with database.connect() as conn:
        assert conn.execute("SELECT count(*) AS n FROM suppression_commands").fetchone()["n"] == 1
        assert conn.execute("SELECT count(*) AS n FROM audit_events").fetchone()["n"] == 1


def test_concurrent_account_suppression_and_branch_creation_cannot_lose_optout(database):
    with database.connect() as conn:
        parent = business(conn)

    def suppress_account():
        with database.connect() as conn:
            suppress(conn, command("account", parent))

    def add_child():
        with database.connect() as conn:
            return business(conn, parent)

    with ThreadPoolExecutor(max_workers=2) as pool:
        suppression = pool.submit(suppress_account)
        child = pool.submit(add_child).result(timeout=10)
        suppression.result(timeout=10)
    with database.connect() as conn:
        conn.execute("UPDATE businesses SET parent_id=NULL WHERE id=%s", (child,))
        assert eligible_business_ids(conn, [child]) == []


def test_hardened_operator_writer_holds_the_application_ancestry_lock(database, runtime_roles):
    from psycopg.types.json import Jsonb

    with database.connect() as admin:
        identifier = business(admin)
        schema = admin.execute("SELECT current_schema() AS name").fetchone()["name"]
        request = command("business", identifier)
        with runtime_roles.connect("operator") as operator, operator.transaction():
            operator.execute(
                "SELECT bizdar_suppress_command(%s,'synthetic_operator')",
                (Jsonb(request.model_dump(mode="json")),),
            )
            assert (
                admin.execute(
                    "SELECT pg_try_advisory_xact_lock(hashtext(current_database()),"
                    "hashtext(%s||':business-ancestry')) AS acquired",
                    (schema,),
                ).fetchone()["acquired"]
                is False
            )
