import pytest

from bizdar.platform.health import _database
from tests.support.paths import ROOT

pytestmark = pytest.mark.integration


def test_database_probe_uses_real_sql_and_detects_migration_drift(database):
    report = _database(database.dsn, ROOT / "db/migrations")
    assert report["ready"] is True
    assert report["migrations_applied"] >= 4
    with database.connect() as conn:
        conn.execute("UPDATE bizdar_schema_migrations SET sha256 = repeat('0', 64)")
    assert _database(database.dsn, ROOT / "db/migrations")["reason"] == "migration_mismatch"
