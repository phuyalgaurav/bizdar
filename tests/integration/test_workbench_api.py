import csv
import io
import secrets
from datetime import UTC, datetime
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from psycopg.conninfo import make_conninfo
from test_rank_publication import cohort as cohort
from test_workflow import workflow as workflow

from bizdar.api.data import WorkbenchData
from bizdar.api.server import WorkbenchSettings, create_app
from bizdar.platform.workflow import AttemptInput

pytestmark = pytest.mark.integration


@pytest.fixture
def api_client(workflow, tmp_path):
    roles = workflow["roles"]

    def dsn(kind):
        return make_conninfo(
            roles.database.dsn, user=roles.names[kind], password=roles.passwords[kind]
        )

    token = secrets.token_hex(32)
    data = WorkbenchData(dsn("reader"), dsn("operator"), tmp_path / "artifacts")
    app = create_app(WorkbenchSettings(data, token, workflow["actor"]))
    with TestClient(app, base_url="http://127.0.0.1") as client:
        login = client.post("/api/login", json={"token": token})
        client.headers.update({"Origin": "http://127.0.0.1", "X-CSRF-Token": login.json()["csrf"]})
        yield client, workflow


def test_api_reads_real_saved_evidence_and_paginates_without_recalculating_ranks(api_client):
    client, wf = api_client
    run = str(wf["snapshot"].run_id)
    campaigns = client.get("/api/campaigns").json()
    assert any(row["run_id"] == run for row in campaigns)
    progress = client.get("/api/discovery")
    assert progress.status_code == 200
    assert progress.json()["mode"] == "continuous"
    assert progress.json()["daily_target"] is None
    assert progress.json()["qualified_today"] == 0
    first = client.get(f"/api/ranks/{run}?limit=1").json()
    assert first["entries"][0]["rank_position"] == 1 and first["next_after"] == 1
    second = client.get(f"/api/ranks/{run}?after=1&limit=1").json()
    assert second["entries"][0]["rank_position"] == 2
    assert client.get(f"/api/ranks/{run}?country=XX").json()["entries"] == []
    review = wf["review"]
    detail = client.get(
        f"/api/leads/{review.business_id}?campaign_id={review.campaign_id}&run_id={run}"
    ).json()
    assert detail["saved_rank"]["prediction_id"] == str(review.prediction_id)
    assert detail["routes"][0]["target"] == "Sales@example.org"
    assessment = client.get(f"/api/predictions/{review.prediction_id}").json()
    assert assessment["prediction"]["p_paid_90"] is None
    assert assessment["packet"]["observations"]
    artifact = assessment["packet"]["captures"][0]["artifact_id"]
    evidence = client.get(f"/api/artifacts/{artifact}")
    assert evidence.status_code == 200 and evidence.headers["content-type"].startswith(
        "application/json"
    )
    assert "website form is broken" in evidence.json()["text"]
    assert client.get("/api/monitor").json()["discovery_available"] is False


def test_api_review_attempt_exact_payment_export_and_optout(api_client):
    client, wf = api_client
    review = wf["review"].model_dump(mode="json")
    assert client.post("/api/eligibility", json=review).json()["eligible"] is True
    assert client.post("/api/workflow/review", json=review).status_code == 200
    attempt = AttemptInput(
        schema_version="1.0",
        id=uuid4(),
        review_id=wf["review"].id,
        attempted_at=datetime.now(UTC),
        evidence_ref="fixture:manual-api-attempt",
    ).model_dump(mode="json")
    assert client.post("/api/workflow/attempt", json=attempt).status_code == 200
    now = datetime.now(UTC).isoformat()
    event = {
        "schema_version": "1.0",
        "event_id": str(uuid4()),
        "business_id": review["business_id"],
        "opportunity_id": review["opportunity_id"],
        "attempt_id": attempt["id"],
        "event_type": "payment",
        "event_at": now,
        "recorded_at": now,
        "amount": "10.123456",
        "currency": "USD",
        "evidence_ref": "fixture:synthetic-receipt",
        "extensions": {"bizdar.sales": {"payment_kind": "deposit"}},
    }
    assert client.post("/api/sales-events", json=event).status_code == 200
    assert client.post("/api/sales-events", json=event).status_code == 200
    detail = client.get(
        f"/api/leads/{review['business_id']}?campaign_id={review['campaign_id']}"
    ).json()
    assert detail["events"][0]["amount"] == "10.123456"
    assert len(detail["events"]) == 1
    request = {"run_id": str(wf["snapshot"].run_id), "review_ids": [review["id"]]}
    preview = client.post("/api/exports/preview", json=request).json()
    download = {
        **request,
        "export_id": str(uuid4()),
        "expected_fingerprint": preview["fingerprint"],
    }
    result = client.post("/api/exports/download", json=download)
    assert result.status_code == 200 and "attachment" in result.headers["content-disposition"]
    assert list(csv.DictReader(io.StringIO(result.text)))[0]["target"] == "Sales@example.org"
    command = {
        "schema_version": "1.0",
        "suppression_id": str(uuid4()),
        "scope": "business",
        "target_key": review["business_id"],
        "reason": "Synthetic API opt-out",
        "effective_at": datetime.now(UTC).isoformat(),
    }
    assert client.post("/api/suppressions", json=command).status_code == 200
    assert client.post("/api/exports/download", json=download).status_code == 409
    assert client.post("/api/eligibility", json=review).json()["eligible"] is False
    assert client.post("/api/exports/preview", json=request).json()["rows"] == []


def test_monitor_exposes_recorded_failures_unknowns_headroom_and_held_budgets(api_client):
    client, wf = api_client
    conn = wf["cohort"][0]
    job, budget, reservation = uuid4(), uuid4(), uuid4()
    conn.execute(
        "INSERT INTO jobs(id,job_type,input_fingerprint,payload_ref,status,attempt_count,"
        "last_error,created_at) VALUES (%s,'score',%s,%s,'dead',3,"
        "'{\"kind\":\"model_unavailable_or_invalid\"}',clock_timestamp()-interval '2 hours')",
        (job, "e" * 64, "record:" + str(job)),
    )
    conn.execute(
        "INSERT INTO resource_budgets(id,scope_key,window_start,window_end,max_requests,"
        "max_bytes,requests_committed,bytes_committed) VALUES (%s,'synthetic-monitor',"
        "clock_timestamp()-interval '1 hour',clock_timestamp()+interval '1 hour',100,10000,4,500)",
        (budget,),
    )
    conn.execute(
        "INSERT INTO budget_reservations(id,budget_id,request_allowance,byte_allowance,accounting) "
        "VALUES(%s,%s,4,500,'conservative')",
        (reservation, budget),
    )
    conn.execute("UPDATE evidence_artifacts SET expires_at=clock_timestamp()-interval '1 day'")
    conn.execute(
        "UPDATE source_registry SET policy_valid_until=clock_timestamp()-interval '1 hour'"
    )
    result = client.get("/api/monitor")
    assert result.status_code == 200
    data = result.json()
    failed = next(row for row in data["jobs"] if row["job_type"] == "score")
    assert failed["status"] == "dead" and failed["retries"] == 2
    assert float(failed["oldest_age_seconds"]) >= 7200
    assert data["failures"][0]["kind"] == "model_unavailable_or_invalid"
    assert data["budgets"][0]["requests_remaining"] == 96
    assert data["budgets"][0]["bytes_remaining"] == 9500
    assert data["budgets"][0]["held_reservations"] == 1
    assert data["sources"][0]["expired_policy_count"] == 1
    assert data["evidence"]["expired_captures"] == 3
    assert data["prediction_counts_are_cumulative"] is True
    assert data["resources"]["available"] is True
    assert data["resources"]["artifact_filesystem"]["available_bytes"] > 0
    assert data["resources"]["memory_admission_enforced"] is False
    assert data["readiness"]["services_probed"] is False


def test_monitor_keeps_saved_state_and_disk_readings_when_host_memory_probe_fails(
    api_client, monkeypatch
):
    import psutil

    def unsupported():
        raise RuntimeError("host statistics unavailable")

    monkeypatch.setattr(psutil, "virtual_memory", unsupported)
    client, _ = api_client
    response = client.get("/api/monitor")
    assert response.status_code == 200
    data = response.json()
    assert data["jobs"] and data["sources"]
    assert data["resources"]["available"] is True
    assert data["resources"]["artifact_filesystem"]["total_bytes"] > 0
    assert data["resources"]["host_memory"]["available"] is False
    assert data["resources"]["host_memory"]["available_bytes"] is None


def test_api_rejects_wrong_cohort_and_expired_or_corrupt_artifacts(api_client):
    client, wf = api_client
    review = wf["review"]
    assert (
        client.get(
            f"/api/leads/{review.business_id}?campaign_id={uuid4()}&run_id={wf['snapshot'].run_id}"
        ).status_code
        == 404
    )
    assessment = client.get(f"/api/predictions/{review.prediction_id}").json()
    artifact = assessment["packet"]["captures"][0]["artifact_id"]
    wf["cohort"][0].execute(
        "UPDATE evidence_artifacts SET expires_at=clock_timestamp()-interval '1 second' "
        "WHERE id=%s",
        (artifact,),
    )
    assert client.get(f"/api/artifacts/{artifact}").status_code == 404
    assert client.get("/api/artifacts/not-an-id").status_code == 422
    assert (
        client.post(
            "/api/workflow/review", json={**review.model_dump(mode="json"), "actor": "forged"}
        ).status_code
        == 422
    )
