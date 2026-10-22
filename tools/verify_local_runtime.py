"""Explicit restart drill for this checkout's generated LOCAL database, never a release gate.

Run: uv run python tools/verify_local_runtime.py --output data/acceptance/runtime.json
K2 must already be running. Stops/restarts this checkout's infrastructure; retains volumes.
"""

import argparse
import hashlib
import json
import platform
import subprocess
import time
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

from psycopg import sql

from bizdar.platform.config import load_config
from bizdar.platform.database import connect, migrate
from bizdar.platform.health import probe_services
from bizdar.platform.services import initialize_services, run_services, service_environment


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--search-query", help="explicitly make one upstream commissioning query")
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[1]
    report = {
        "scope": "local runtime commissioning, not autonomous release or backup/restore acceptance",
        "started_at": datetime.now(UTC).isoformat(),
        "platform": {"system": platform.system(), "machine": platform.machine()},
        "commit": subprocess.check_output(
            ["git", "rev-parse", "HEAD"], cwd=root, text=True
        ).strip(),
        "dirty": bool(subprocess.check_output(["git", "status", "--porcelain"], cwd=root)),
        "input_sha256": {
            str(path.relative_to(root)): hashlib.sha256(path.read_bytes()).hexdigest()
            for directory in ("config", "infra", "db", "src", "tools")
            for path in sorted((root / directory).rglob("*"))
            if path.is_file() and path.suffix in {".py", ".sql", ".toml", ".yml", ".json"}
        },
    }
    schema = "runtime_drill_" + uuid4().hex
    marker = uuid4()
    dsn = None
    try:
        initialize_services(root)
        dsn = service_environment(root)["BIZDAR_DATABASE_URL"]
        config = load_config(root / "config/runtime.toml")
        with connect(dsn) as conn:
            migrate(conn, root / "db/migrations")
            with conn.transaction():
                conn.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(schema)))
                conn.execute(
                    sql.SQL("CREATE TABLE {}.marker (id uuid PRIMARY KEY)").format(
                        sql.Identifier(schema)
                    )
                )
                conn.execute(
                    sql.SQL("INSERT INTO {}.marker VALUES (%s)").format(sql.Identifier(schema)),
                    (marker,),
                )
        report["before_restart"] = probe_services(config, root, dsn)
        if args.search_query is not None:
            report["explicit_search_commissioning"] = probe_services(
                config, root, dsn, timeout=15, search_query=args.search_query
            )
            report["search_commissioning_passed"] = report["explicit_search_commissioning"]["ready"]
        started = time.monotonic()
        run_services(root, "stop")
        report["stopped"] = run_services(root, "status")
        report["while_stopped"] = probe_services(config, root, dsn)
        run_services(root, "up")
        with connect(dsn) as conn:
            report["migration_replay"] = migrate(conn, root / "db/migrations")
            row = conn.execute(
                sql.SQL("SELECT id FROM {}.marker").format(sql.Identifier(schema))
            ).fetchone()
            report["committed_marker_preserved"] = row["id"] == marker
        report["restart_seconds"] = round(time.monotonic() - started, 3)
        report["after_restart"] = probe_services(config, root, dsn)
        report["containers"] = run_services(root, "status")["containers"]
        report["runtime_drill_passed"] = (
            report["before_restart"]["ready"]
            and report["after_restart"]["ready"]
            and report["committed_marker_preserved"]
            and not report["while_stopped"]["services"]["postgres"]["ready"]
            and not report["while_stopped"]["services"]["search"]["ready"]
            and not report["migration_replay"]
            and all(c["State"] == "exited" for c in report["stopped"]["containers"])
            and len(report["containers"]) == 3
        )
    except Exception as exc:
        report["runtime_drill_passed"] = False
        report["error_type"] = type(exc).__name__  # Never serialize credential-bearing exceptions.
    finally:
        if dsn:
            try:
                with connect(dsn) as conn:
                    conn.execute(
                        sql.SQL("DROP SCHEMA IF EXISTS {} CASCADE").format(sql.Identifier(schema))
                    )
                report["marker_cleaned_up"] = True
            except Exception:
                report["marker_cleaned_up"] = False
                report["runtime_drill_passed"] = False
        report["finished_at"] = datetime.now(UTC).isoformat()
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(report, indent=2) + "\n")
    print(
        json.dumps(
            {
                "runtime_drill_passed": report["runtime_drill_passed"],
                "search_commissioning_passed": report.get("search_commissioning_passed"),
                "report": str(args.output),
            }
        )
    )
    passed = report["runtime_drill_passed"] and report.get("search_commissioning_passed", True)
    raise SystemExit(0 if passed else 1)


if __name__ == "__main__":
    main()
