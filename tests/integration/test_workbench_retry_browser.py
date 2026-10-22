"""Opt-in CUA drill: a committed payment loses its acknowledgement before reload."""

import json
import os
import secrets
import socket
import threading
import time
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

import pytest
import uvicorn
from fastapi.responses import JSONResponse
from psycopg.conninfo import make_conninfo
from test_rank_publication import cohort as cohort
from test_workflow import workflow as workflow

from bizdar.api.data import WorkbenchData
from bizdar.api.server import WorkbenchSettings, create_app
from bizdar.platform.workflow import AttemptInput, record_workflow

pytestmark = pytest.mark.integration


def test_live_browser_pending_save_reload(workflow, tmp_path):
    destination = os.environ.get("BIZDAR_RETRY_ACCEPTANCE_DIRECTORY")
    if not destination:
        pytest.skip("set BIZDAR_RETRY_ACCEPTANCE_DIRECTORY for the live CUA retry drill")
    folder = Path(destination)
    folder.mkdir(parents=True, mode=0o700, exist_ok=False)
    roles = workflow["roles"]
    review = workflow["review"]
    with roles.connect("operator") as operator:
        record_workflow(operator, review, actor=workflow["actor"])
        record_workflow(
            operator,
            AttemptInput(
                schema_version="1.0",
                id=uuid4(),
                review_id=review.id,
                attempted_at=datetime.now(UTC),
                evidence_ref="fixture:synthetic-retry-attempt",
            ),
            actor=workflow["actor"],
        )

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
    fault = None

    @app.middleware("http")
    async def lose_first_successful_acknowledgement(request, call_next):
        nonlocal fault
        is_payment = request.method == "POST" and request.url.path == "/api/sales-events"
        body = await request.json() if is_payment else None
        result = await call_next(request)
        if is_payment and body.get("event_type") == "payment" and not fault:
            assert result.status_code == 200
            fault = {"event_id": body["event_id"], "committed_payload": body}
            # This shim exists only in the test harness. SQL has already committed;
            # the browser receives an unavailable response instead of the success.
            return JSONResponse({"detail": "Injected lost acknowledgement after commit"}, 503)
        return result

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
        (folder / "ready.json").write_text(
            json.dumps(
                {
                    "url": f"http://127.0.0.1:{port}",
                    "business_id": str(review.business_id),
                    "run_id": str(workflow["snapshot"].run_id),
                    "token": token,
                },
                indent=2,
            )
            + "\n"
        )
        (folder / "ready.json").chmod(0o600)
        stop = folder / "browser-finished.json"
        deadline = time.monotonic() + 900
        while not stop.exists():
            assert thread.is_alive() and time.monotonic() < deadline, "CUA retry drill timed out"
            time.sleep(0.5)
        verdict = json.loads(stop.read_text())
        assert verdict["passed"] is True and fault is not None
        conn = workflow["cohort"][0]
        rows = conn.execute("SELECT id,amount,currency,payload FROM sales_events").fetchall()
        assert len(rows) == 1
        row = rows[0]
        assert str(row["id"]) == fault["event_id"]
        assert str(row["amount"]) == "10.123456" and row["currency"] == "USD"
        assert row["payload"]["event_id"] == fault["committed_payload"]["event_id"]
        assert row["payload"]["evidence_ref"] == fault["committed_payload"]["evidence_ref"]
        report = {
            "passed": True,
            "synthetic_only": True,
            "fault": "successful commit replaced by 503 in test-only middleware",
            "ledger_rows": len(rows),
            "original_request_id_preserved": True,
            "amount": str(row["amount"]),
            "currency": row["currency"],
            "ui_verdict": verdict,
        }
        (folder / "browser-database-verification.json").write_text(json.dumps(report, indent=2))
    finally:
        server.should_exit = True
        thread.join(timeout=10)
        sock.close()
        assert not thread.is_alive()
