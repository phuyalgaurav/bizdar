import os
import secrets
from dataclasses import dataclass, field
from uuid import uuid4

import pytest
from psycopg import sql
from psycopg.conninfo import make_conninfo

from bizdar.platform.database import connect, migrate
from bizdar.platform.roles import provision_roles
from tests.support.paths import ROOT


@dataclass
class Database:
    dsn: str = field(repr=False)

    def connect(self):
        return connect(self.dsn)


@pytest.fixture
def database():
    dsn = os.environ.get("BIZDAR_TEST_DSN")
    if not dsn:
        pytest.skip("use make test-integration for disposable PostgreSQL")
    schema = "bizdar_test_" + uuid4().hex
    with connect(dsn) as admin:
        admin.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(schema)))
        scoped = make_conninfo(dsn, options=f"-csearch_path={schema},public")
        try:
            with connect(scoped) as conn:
                migrate(conn, ROOT / "db/migrations")
            yield Database(scoped)
        finally:
            admin.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(schema)))


@dataclass
class RuntimeRoles:
    database: Database
    names: dict[str, str]
    passwords: dict[str, str] = field(repr=False)

    def connect(self, kind):
        return connect(
            make_conninfo(self.database.dsn, user=self.names[kind], password=self.passwords[kind])
        )


@pytest.fixture
def runtime_roles(database):
    prefix = "bizdar_" + uuid4().hex[:12]
    passwords = {kind: secrets.token_hex(32) for kind in ("worker", "reader", "operator")}
    with database.connect() as conn:
        owner = conn.execute("SELECT current_user AS name").fetchone()["name"]
        names = provision_roles(
            conn,
            prefix,
            worker_password=passwords["worker"],
            reader_password=passwords["reader"],
            operator_password=passwords["operator"],
        )
        try:
            yield RuntimeRoles(database, names, passwords)
        finally:
            conn.execute(
                sql.SQL("REASSIGN OWNED BY {} TO {}").format(
                    sql.Identifier(names["owner"]), sql.Identifier(owner)
                )
            )
            for name in names.values():
                conn.execute(sql.SQL("DROP OWNED BY {}").format(sql.Identifier(name)))
                conn.execute(sql.SQL("DROP ROLE {}").format(sql.Identifier(name)))
