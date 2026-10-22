"""Opt-in live browser harness. CUA performs the UI actions while this test verifies SQL."""

import json
import os
import secrets
import socket
import threading
import time
from pathlib import Path

import pytest
import uvicorn
from psycopg.conninfo import make_conninfo
from test_rank_publication import cohort as cohort
from test_workflow import workflow as workflow

from bizdar.api.data import WorkbenchData
from bizdar.api.server import WorkbenchSettings, create_app

pytestmark = pytest.mark.integration


def test_live_browser_workbench_workflow(workflow, tmp_path):
    destination = os.environ.get("BIZDAR_BROWSER_ACCEPTANCE_DIRECTORY")
    if not destination:
        pytest.skip(
            "explicitly set BIZDAR_BROWSER_ACCEPTANCE_DIRECTORY for the live CUA browser drill"
        )
    folder = Path(destination)
    folder.mkdir(parents=True, exist_ok=True)
    roles = workflow["roles"]

    def dsn(kind):
        return make_conninfo(
            roles.database.dsn, user=roles.names[kind], password=roles.passwords[kind]
        )

    token = secrets.token_hex(32)
    app = create_app(
        WorkbenchSettings(
            WorkbenchData(dsn("reader"), dsn("operator"), tmp_path / "artifacts"),
            token,
            workflow["actor"],
        )
    )
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    server = uvicorn.Server(
        uvicorn.Config(
            app,
            host="127.0.0.1",
            port=port,
            log_level="warning",
            access_log=False,
            proxy_headers=False,
            limit_concurrency=16,
        )
    )
    thread = threading.Thread(target=lambda: server.run(sockets=[sock]), daemon=True)
    thread.start()
    try:
        deadline = time.monotonic() + 10
        while not server.started:
            assert thread.is_alive() and time.monotonic() < deadline
            time.sleep(0.05)
        review = workflow["review"]
        metadata = {
            "url": f"http://127.0.0.1:{port}",
            "business_id": str(review.business_id),
            "run_id": str(workflow["snapshot"].run_id),
            "token": token,
            "pid": os.getpid(),
        }
        (folder / "ready.json").write_text(json.dumps(metadata, indent=2) + "\n")
        (folder / "ready.json").chmod(0o600)
        print(f"Live browser drill ready on loopback port {port}", flush=True)
        stop = folder / "browser-finished.json"
        deadline = time.monotonic() + 900
        while not stop.exists():
            assert thread.is_alive() and time.monotonic() < deadline, "live browser drill timed out"
            time.sleep(0.5)
        verdict = json.loads(stop.read_text())
        assert verdict["passed"] is True
        conn = workflow["cohort"][0]
        counts = {
            table: conn.execute(f"SELECT count(*) AS n FROM {table}").fetchone()["n"]
            for table in (
                "opportunity_reviews",
                "outreach_attempts",
                "sales_events",
                "cost_events",
                "reviewed_exports",
                "suppressions",
            )
        }
        assert counts["opportunity_reviews"] >= 1 and counts["outreach_attempts"] == 1
        assert (
            counts["sales_events"] == 2
            and counts["cost_events"] == 1
            and counts["reviewed_exports"] >= 1
        )
        assert counts["suppressions"] >= 1
        events = conn.execute(
            "SELECT event_type,amount,currency FROM current_sales_events ORDER BY event_type"
        ).fetchall()
        assert [row["event_type"] for row in events] == ["payment", "refund"]
        assert str(events[0]["amount"]) == "10.123456" and str(events[1]["amount"]) == "2.000001"
        assert (
            conn.execute(
                "SELECT bizdar_is_suppressed(%s) AS excluded", (review.business_id,)
            ).fetchone()["excluded"]
            is True
        )
        (folder / "browser-database-verification.json").write_text(
            json.dumps(
                {
                    "passed": True,
                    "synthetic_only": True,
                    "automatically_contacted_anyone": False,
                    "counts": counts,
                    "exact_payment": "10.123456",
                    "exact_refund": "2.000001",
                    "current_business_suppression": True,
                    "ui_verdict": verdict,
                },
                indent=2,
            )
            + "\n"
        )
    finally:
        server.should_exit = True
        thread.join(timeout=10)
        sock.close()
        assert not thread.is_alive()
