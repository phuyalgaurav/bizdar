import hashlib
import io
import math
import time
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from bizdar.contracts.acquisition import BusinessEvidence, EvidenceArtifact
from bizdar.contracts.api import SuppressionCommand
from bizdar.contracts.intelligence import ScoreJobInput
from bizdar.contracts.jobs import JobEnvelope
from bizdar.evidence.extract import extract_capture, validate_html_structure
from bizdar.evidence.packets import validate_packet_spans
from bizdar.features.assess import ServiceAssessment, validate_assessment
from bizdar.features.worker import run_once
from bizdar.models.decisions import DecisionAnswer, DecisionResponse
from bizdar.platform.artifacts import ArtifactStore
from bizdar.platform.jobs import JobQueue
from bizdar.platform.suppressions import suppress

pytestmark = pytest.mark.integration


class BoundaryBackend:
    """A test double; real K2 correctness is checked separately by test-model."""

    def __init__(self, action=None):
        self.calls, self.action = 0, action

    def decide(self, request):
        self.calls += 1
        if self.action:
            self.action()
        chosen = {
            "support": "supported",
            "severity": "3",
            "intent": "explicit_request",
            "evidence": "obs_0",
        }
        answers = {}
        for key, question in request.questions.items():
            keys = question.option_keys()
            p = {
                option: 0.99 if option == chosen[key] else 0.01 / (len(keys) - 1) for option in keys
            }
            answers[key] = DecisionAnswer(
                probabilities=p,
                selected=chosen[key],
                temperature_scaled_logits=[math.log(value) for value in p.values()],
            )
        return DecisionResponse(
            answers=answers, input_tokens=100, latency_ms=1, device="cpu", dtype="float32"
        )


def enqueue_score(database, tmp_path, *, body=None, mime="text/plain"):
    now = datetime.now(UTC)
    business_id, source_id, release_id, opportunity_id = uuid4(), uuid4(), uuid4(), uuid4()
    if body is None:
        body = b"Synthetic owner states the website contact form is broken and requests a repair."
    with ArtifactStore(tmp_path) as store:
        content = store.put(io.BytesIO(body), max_bytes=len(body))
        capture = EvidenceArtifact(
            artifact_id=uuid4(),
            sha256=content.sha256,
            path=content.path,
            source_url="https://example.org",
            captured_at=now - timedelta(minutes=1),
            mime_type=mime,
            byte_count=len(body),
        )
        business = BusinessEvidence(
            schema_version="1.0",
            business_id=business_id,
            canonical_name="Synthetic Business",
            country="US",
            identity_state="verified",
            official_url="https://example.org",
            identity_evidence_refs=[uuid4(), uuid4()],
            artifacts=[capture],
            missing_fields=[],
        )
        payload = ScoreJobInput(
            schema_version="1.0",
            business=business,
            source_id=source_id,
            opportunity_id=opportunity_id,
            service="website_repair",
            language="en",
            cutoff_at=now,
        )
        serialized = payload.model_dump_json().encode()
        blob = store.put(io.BytesIO(serialized), max_bytes=256 * 1024)
    with database.connect() as conn:
        conn.execute(
            "INSERT INTO businesses(id,canonical_name,country) VALUES (%s,'Synthetic','US')",
            (business_id,),
        )
        conn.execute(
            "INSERT INTO source_registry"
            "(id,name,base_url,policy_status,policy_rule,license_evidence_ref) "
            "VALUES (%s,'Synthetic','https://example.org','allowed',"
            "'synthetic-fixture-policy','synthetic-license')",
            (source_id,),
        )
        conn.execute(
            "INSERT INTO source_releases"
            "(id,source_id,release_key,manifest_hash,schema_hash,captured_at) "
            "VALUES (%s,%s,'synthetic',%s,%s,%s)",
            (release_id, source_id, "a" * 64, "b" * 64, now),
        )
        conn.execute(
            "INSERT INTO source_records(source_release_id,external_id,raw_hash,fields,business_id) "
            "VALUES (%s,'one',%s,'{}',%s)",
            (release_id, content.sha256, business_id),
        )
        job = JobEnvelope(
            schema_version="1.0",
            job_id=uuid4(),
            job_type="score",
            input_fingerprint=hashlib.sha256(serialized).hexdigest(),
            payload_ref=blob.ref,
            available_at=now,
            entity_id=business_id,
        )
        JobQueue(conn).enqueue(job)
    return job, payload


def test_automatic_score_handoff_finishes_with_verified_assessment_artifact(database, tmp_path):
    job, payload = enqueue_score(database, tmp_path)
    backend = BoundaryBackend()
    assert run_once(database.dsn, tmp_path, backend)
    assert backend.calls == 1
    with database.connect() as conn:
        row = conn.execute(
            "SELECT status,result_ref FROM jobs WHERE id=%s", (job.job_id,)
        ).fetchone()
    assert row["status"] == "succeeded"
    with ArtifactStore(tmp_path) as store:
        result = ServiceAssessment.model_validate_json(
            store.read(row["result_ref"].removeprefix("urn:sha256:"), max_bytes=256 * 1024)
        )
    assert result.prediction.business_id == payload.business.business_id
    assert result.prediction.p_paid_90 is None and result.prediction.severity == 3
    assert not run_once(database.dsn, tmp_path, backend)


def test_worker_automatically_preserves_html_facts_and_deduplicates_repeated_text(
    database, tmp_path
):
    statement = "Synthetic owner states the website is inaccessible and requests repair."
    body = ("<p>" + statement + "</p>") * 100
    body += (
        '<form action="http://127.0.0.1:1/private">'
        '<input type="password" value="DO_NOT_COPY"></form>'
    )
    body += '<script src="http://127.0.0.1:1/private"></script>'
    job, _ = enqueue_score(database, tmp_path, body=body.encode(), mime="text/html")
    backend = BoundaryBackend()
    assert run_once(database.dsn, tmp_path, backend)
    assert backend.calls == 1
    with database.connect() as conn:
        row = conn.execute(
            "SELECT status,result_ref FROM jobs WHERE id=%s", (job.job_id,)
        ).fetchone()
    assert row["status"] == "succeeded"
    with ArtifactStore(tmp_path) as store:
        result = ServiceAssessment.model_validate_json(
            store.read(row["result_ref"].removeprefix("urn:sha256:"), max_bytes=256 * 1024)
        )
        capture = result.packet.captures[0]
        raw = store.read(capture.sha256, max_bytes=2 * 1024 * 1024)
    assert len(result.packet.observations) == 1 and result.packet.coverage_complete
    assert result.packet.observations[0].quote == statement
    assert len(result.html_structure) == 1
    assert (
        result.html_structure[0].source_forms
        == result.html_structure[0].source_password_inputs
        == 1
    )
    assert result.html_structure[0].scripts_with_src_attribute == 1
    assert "DO_NOT_COPY" not in result.model_dump_json()
    assert result.prediction.p_paid_90 is None
    reproduced = extract_capture(result.packet.business_id, capture, raw)
    validate_packet_spans(result.packet, [reproduced.document])
    validate_html_structure(result.html_structure[0], raw)
    validate_assessment(result)


@pytest.mark.parametrize("gate", ["denied", "expired", "suppressed", "domain_suppressed"])
def test_worker_checks_current_source_admission_and_suppression_before_model(
    database, tmp_path, gate
):
    job, payload = enqueue_score(database, tmp_path)
    with database.connect() as conn:
        if gate == "denied":
            conn.execute("UPDATE source_registry SET policy_status='denied'")
        elif gate == "expired":
            conn.execute(
                "UPDATE source_registry "
                "SET policy_valid_until=clock_timestamp()-interval '1 minute'"
            )
        else:
            suppress(
                conn,
                SuppressionCommand(
                    schema_version="1.0",
                    suppression_id=uuid4(),
                    scope="domain" if gate == "domain_suppressed" else "business",
                    target_key="example.org"
                    if gate == "domain_suppressed"
                    else str(payload.business.business_id),
                    reason="synthetic opt-out",
                    effective_at=datetime.now(UTC),
                ),
            )
    backend = BoundaryBackend()
    assert run_once(database.dsn, tmp_path, backend)
    assert backend.calls == 0
    with database.connect() as conn:
        assert conn.execute(
            "SELECT status,result_ref FROM jobs WHERE id=%s", (job.job_id,)
        ).fetchone() == {"status": "dead", "result_ref": None}


def test_source_policy_change_during_inference_prevents_result_completion(database, tmp_path):
    job, _ = enqueue_score(database, tmp_path)

    def revoke():
        with database.connect() as conn:
            conn.execute("UPDATE source_registry SET policy_status='denied'")

    assert run_once(database.dsn, tmp_path, BoundaryBackend(revoke))
    with database.connect() as conn:
        assert conn.execute(
            "SELECT status,result_ref FROM jobs WHERE id=%s", (job.job_id,)
        ).fetchone() == {"status": "dead", "result_ref": None}


def test_transient_model_outage_reschedules_without_fabricated_result(database, tmp_path):
    job, _ = enqueue_score(database, tmp_path)

    class Unavailable:
        def decide(self, request):
            raise RuntimeError("synthetic model outage")

    assert run_once(database.dsn, tmp_path, Unavailable())
    with database.connect() as conn:
        row = conn.execute(
            "SELECT status,result_ref,last_error,available_at FROM jobs WHERE id=%s", (job.job_id,)
        ).fetchone()
    assert row["status"] == "pending" and row["result_ref"] is None
    assert row["last_error"]["retryable"] and row["available_at"] > datetime.now(UTC)


def test_worker_renews_short_lease_while_model_executes(database, tmp_path):
    job, _ = enqueue_score(database, tmp_path)
    assert run_once(
        database.dsn, tmp_path, BoundaryBackend(lambda: time.sleep(1.5)), lease_seconds=1
    )
    with database.connect() as conn:
        assert (
            conn.execute("SELECT status FROM jobs WHERE id=%s", (job.job_id,)).fetchone()["status"]
            == "succeeded"
        )
