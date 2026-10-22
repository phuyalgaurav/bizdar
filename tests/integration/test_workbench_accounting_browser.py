"""Opt-in CUA correction, retained history, offer and campaign-report drill."""

import json
import os
import secrets
import socket
import threading
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
import uvicorn
from fastapi.testclient import TestClient
from psycopg.conninfo import make_conninfo
from test_rank_publication import cohort as cohort
from test_workbench_accounting import seed_accounting
from test_workflow import workflow as workflow

from bizdar.api.data import WorkbenchData
from bizdar.api.server import WorkbenchSettings, create_app

pytestmark = pytest.mark.integration


def test_live_browser_accounting_corrections(workflow, tmp_path):
    destination = os.environ.get("BIZDAR_ACCOUNTING_ACCEPTANCE_DIRECTORY")
    if not destination:
        pytest.skip("set BIZDAR_ACCOUNTING_ACCEPTANCE_DIRECTORY for the live CUA accounting drill")
    folder = Path(destination)
    folder.mkdir(parents=True, mode=0o700, exist_ok=False)
    roles = workflow["roles"]

    def dsn(kind):
        return make_conninfo(
            roles.database.dsn, user=roles.names[kind], password=roles.passwords[kind]
        )

    token = secrets.token_hex(32)
    planning = os.environ.get("BIZDAR_PLANNING_ACCEPTANCE") == "1"
    planning_start = datetime.now(UTC) - timedelta(minutes=1)
    data = WorkbenchData(dsn("reader"), dsn("operator"), tmp_path / "artifacts")
    app = create_app(WorkbenchSettings(data, token, workflow["actor"]))
    with TestClient(app, base_url="http://127.0.0.1") as client:
        client.headers["Authorization"] = "Bearer " + token
        payment, cost = seed_accounting(client, workflow)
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
        (folder / "ready.json").write_text(
            json.dumps(
                {
                    "url": f"http://127.0.0.1:{port}",
                    "business_id": str(review.business_id),
                    "run_id": str(workflow["snapshot"].run_id),
                    "campaign_id": str(review.campaign_id),
                    "token": token,
                    "planning_start": planning_start.isoformat(),
                    "planning_end": (planning_start + timedelta(days=7)).isoformat(),
                },
                indent=2,
            )
        )
        (folder / "ready.json").chmod(0o600)
        stop = folder / "browser-finished.json"
        deadline = time.monotonic() + 900
        while not stop.exists():
            assert thread.is_alive() and time.monotonic() < deadline, "CUA drill timed out"
            time.sleep(0.5)
        verdict = json.loads(stop.read_text())
        assert verdict["passed"] is True
        conn = workflow["cohort"][0]
        sales = conn.execute("SELECT * FROM current_sales_events").fetchall()
        costs = conn.execute("SELECT * FROM current_cost_events").fetchall()
        assert len(sales) == len(costs) == 1
        assert str(sales[0]["amount"]) == "8.123456"
        assert str(sales[0]["correction_of"]) == payment["event_id"]
        assert str(costs[0]["amount"]) == "2.500000"
        assert str(costs[0]["operator_minutes"]) == "12.500"
        assert str(costs[0]["correction_of"]) == cost["event_id"]
        assert conn.execute("SELECT count(*) AS n FROM sales_events").fetchone()["n"] == 2
        assert conn.execute("SELECT count(*) AS n FROM cost_events").fetchone()["n"] == 2
        offer = conn.execute(
            "SELECT * FROM offer_versions WHERE label='Browser repair v2'"
        ).fetchone()
        assert offer and str(offer["quoted_amount"]) == "12000.123456"
        campaign = conn.execute(
            "SELECT * FROM campaigns WHERE name='Browser repair campaign'"
        ).fetchone()
        assert campaign and campaign["offer_id"] == offer["id"]
        if planning:
            planned_report = data.campaign_report(campaign["id"])
            assert (
                planned_report["offer_planning"]["assumptions"]["maximum_concurrent_projects"] == 2
            )
            assert (
                planned_report["offer_planning"]["scenarios"][1][
                    "modeled_contribution_before_sales"
                ]
                == "11450.123456"
            )
            assert planned_report["review_capacity"]["declared"] is True
            assert planned_report["review_capacity"]["plan"]["reviewed_backlog_limit"] == 2
        report = data.campaign_report(review.campaign_id)
        assert str(report["balances"][0]["cash_after_recorded_priced_costs"]) == "5.623456"
        (folder / "browser-database-verification.json").write_text(
            json.dumps(
                {
                    "passed": True,
                    "synthetic_only": True,
                    "sales_versions": 2,
                    "cost_versions": 2,
                    "current_payment": "8.123456",
                    "current_actual_cost": "2.500000",
                    "retained_operator_minutes": "12.500",
                    "cash_after_recorded_priced_costs": "5.623456",
                    "new_offer_quote": "12000.123456 NPR",
                    "new_campaign_has_frozen_offer": True,
                    "full_contribution_known": False,
                    "declared_planning_verified": planning,
                    "ui_verdict": verdict,
                },
                indent=2,
            )
        )
    finally:
        server.should_exit = True
        thread.join(timeout=10)
        sock.close()
        assert not thread.is_alive()
