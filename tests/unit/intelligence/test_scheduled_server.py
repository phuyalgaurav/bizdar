import threading
import time
from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4

import pytest

from bizdar.models.server import create_app

pytest.importorskip("fastapi")


def typed_payload(state):
    return {
        "state": state,
        "questions": {
            "field": {
                "type": "choice",
                "instructions": "Choose",
                "criteria": {"website": "Website", "unknown": "Unknown"},
            }
        },
    }


def schema_payload():
    return {
        "schema_version": "1.0",
        "request_id": str(uuid4()),
        "source_schema_hash": "a" * 64,
        "language": "en",
        "columns": [
            {
                "source_column": name,
                "declared_type": "string",
                "sample_values": ["https://example.org"],
                "candidate_fields": ["website", "unknown"],
            }
            for name in ("homepage", "backup")
        ],
    }


class GateBackend:
    device, dtype, max_tokens = "cpu", "float32", 2048

    def __init__(self, backend):
        self.backend, self.order = backend, []
        self.started, self.release = threading.Event(), threading.Event()

    def decide(self, value):
        self.order.append(
            value.state if isinstance(value.state, str) else value.state["source_column"]
        )
        if len(self.order) == 1:
            self.started.set()
            if not self.release.wait(3):
                raise RuntimeError("test failed to release backend")
        return self.backend.decide(value)


def wait_queued(scheduler, name):
    deadline = time.monotonic() + 2
    while time.monotonic() < deadline:
        if scheduler.snapshot()["queued"][name] == 1:
            return
        threading.Event().wait(0.002)
    pytest.fail(f"{name} did not reach the inference queue")


def test_schema_yields_between_columns_so_service_request_can_progress(backend):
    from fastapi.testclient import TestClient

    gate = GateBackend(backend)
    app = create_app(gate)
    with TestClient(app, base_url="http://127.0.0.1:8081") as client, ThreadPoolExecutor() as pool:
        active = pool.submit(client.post, "/v1/systemone", json=typed_payload("active"))
        assert gate.started.wait(1)
        schema = pool.submit(client.post, "/v1/schema-decisions", json=schema_payload())
        wait_queued(app.state.scheduler, "schema")
        service = pool.submit(client.post, "/v1/systemone", json=typed_payload("other"))
        wait_queued(app.state.scheduler, "service")
        gate.release.set()
        assert [future.result(timeout=2).status_code for future in (active, schema, service)] == [
            200
        ] * 3
        assert gate.order == ["active", "homepage", "other", "backup"]
        health = client.get("/health").json()
        assert health["ready"] and health["inference_queue"]["per_class_limit"] == 4
    assert not app.state.scheduler.snapshot()["worker_alive"]


def test_http_overload_returns_retry_after_and_keeps_admitted_requests(backend):
    from fastapi.testclient import TestClient

    gate = GateBackend(backend)
    app = create_app(gate, queue_per_class=1)
    with TestClient(app, base_url="http://127.0.0.1:8081") as client, ThreadPoolExecutor() as pool:
        active = pool.submit(client.post, "/v1/systemone", json=typed_payload("active"))
        assert gate.started.wait(1)
        waiting = pool.submit(client.post, "/v1/systemone", json=typed_payload("waiting"))
        wait_queued(app.state.scheduler, "service")
        rejected = client.post("/v1/systemone", json=typed_payload("rejected"))
        assert rejected.status_code == 429 and rejected.headers["Retry-After"] == "1"
        gate.release.set()
        assert active.result(timeout=2).status_code == waiting.result(timeout=2).status_code == 200
        assert "rejected" not in gate.order


def test_http_deadline_cancels_queued_work_but_keeps_running_slot(backend):
    from fastapi.testclient import TestClient

    gate = GateBackend(backend)
    app = create_app(gate, decision_timeout=0.03)
    with TestClient(app, base_url="http://127.0.0.1:8081") as client, ThreadPoolExecutor() as pool:
        active = pool.submit(client.post, "/v1/systemone", json=typed_payload("active"))
        assert gate.started.wait(1)
        result = client.post("/v1/schema-decisions", json=schema_payload())
        assert result.status_code == 429 and result.headers["Retry-After"] == "1"
        assert app.state.scheduler.snapshot()["active_class"] == "service"
        assert app.state.scheduler.snapshot()["queued"]["schema"] == 0
        gate.release.set()
        assert active.result(timeout=2).status_code == 429
    assert gate.order == ["active"]
