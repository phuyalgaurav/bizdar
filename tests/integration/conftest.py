import os
from dataclasses import dataclass, field
from pathlib import Path
from uuid import uuid4

import pytest
from bizdar.platform.database import connect, migrate
from psycopg import sql
from psycopg.conninfo import make_conninfo

ROOT = Path(__file__).resolve().parents[2]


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
                migrate(conn, ROOT / "migrations")
            yield Database(scoped)
        finally:
            admin.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(schema)))
