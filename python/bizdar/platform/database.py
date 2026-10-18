"""Connection and immutable, transactional migration support."""

import hashlib
import re
from pathlib import Path

import psycopg
from psycopg.pq import TransactionStatus
from psycopg.rows import dict_row


def connect(dsn: str) -> psycopg.Connection:
    # Autocommit avoids accidentally retaining a transaction across network/model work.
    return psycopg.connect(dsn, autocommit=True, row_factory=dict_row, connect_timeout=5)


def require_idle(conn: psycopg.Connection) -> None:
    if conn.closed or not conn.autocommit or conn.info.transaction_status != TransactionStatus.IDLE:
        raise ValueError("operation requires an open, idle autocommit connection")


def migrate(conn: psycopg.Connection, directory: Path) -> list[str]:
    require_idle(conn)
    files = sorted(directory.glob("*.sql"))
    if not files or any(not re.fullmatch(r"\d{4}_[a-z_]+\.sql", p.name) for p in files):
        raise ValueError("missing migrations or invalid migration filename")
    versions = [p.name[:4] for p in files]
    if len(set(versions)) != len(versions):
        raise ValueError("duplicate migration version")
    applied = []
    with conn.transaction():
        conn.execute("SET LOCAL lock_timeout = '5s'")
        conn.execute("SET LOCAL statement_timeout = '30s'")
        conn.execute(
            "SELECT pg_advisory_xact_lock(hashtext(current_database()), hashtext(current_schema()))"
        )
        conn.execute("""
            CREATE TABLE IF NOT EXISTS bizdar_schema_migrations (
                name text PRIMARY KEY, sha256 text NOT NULL,
                applied_at timestamptz NOT NULL DEFAULT clock_timestamp()
            )
        """)
        known = {
            row["name"]: row["sha256"]
            for row in conn.execute("SELECT name, sha256 FROM bizdar_schema_migrations")
        }
        if set(known) - {p.name for p in files}:
            raise ValueError("an applied migration is missing from the checkout")
        for path in files:
            content = path.read_bytes()
            digest = hashlib.sha256(content).hexdigest()
            if path.name in known:
                if known[path.name] != digest:
                    raise ValueError(f"applied migration changed: {path.name}")
                continue
            if known and path.name < max(known):
                raise ValueError(f"migration inserted before applied history: {path.name}")
            conn.execute(content.decode(), prepare=False)
            conn.execute(
                "INSERT INTO bizdar_schema_migrations(name, sha256) VALUES (%s, %s)",
                (path.name, digest),
            )
            applied.append(path.name)
    return applied
