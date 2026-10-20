import json
import os
from pathlib import Path

import pytest
from bizdar.models.decisions import MODEL_REVISION, DecisionRequest
from bizdar.models.k2 import ContextLimitError, K2Runtime

pytestmark = pytest.mark.model
ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture(scope="module")
def runtime():
    directory = os.environ.get("BIZDAR_MODEL_DIR")
    if not directory:
        pytest.skip("run make test-model with locally installed pinned K2 weights")
    return K2Runtime(
        Path(directory),
        ROOT / "config/models/k2-runtime-manifest.json",
        device=os.environ.get("BIZDAR_MODEL_DEVICE", "auto"),
    )


def test_real_pinned_head_synthetic_cases_parity_and_isolation(runtime):
    from bizdar.models.benchmark import benchmark

    report = benchmark(runtime, ROOT / "tests/fixtures/intelligence/typed-decision-smoke.json")
    assert report["expected_choice_correct"] == report["expected_choice_total"] == 3
    assert report["question_isolation_passed"]
    assert report["repetition_max_delta"] <= 0.0001
    if report["device_parity"]:
        assert report["device_parity"]["within_tolerance"]
        assert report["device_parity"]["same_selected_options"]
    assert not report["domain_accuracy_validated"]


def test_real_runtime_never_silently_truncates_and_recovers(runtime):
    cases = json.loads((ROOT / "tests/fixtures/intelligence/typed-decision-smoke.json").read_text())
    original = DecisionRequest.model_validate(cases[0]["request"])
    too_large = original.model_copy(update={"state": "word " * 3000})
    with pytest.raises(ContextLimitError):
        runtime.decide(too_large)
    result = runtime.decide(original)
    values = list(result.answers["service"].probabilities.values())
    assert any(value != round(value, 4) for value in values)


def test_real_schema_adapter_handles_url_and_aggregate(runtime):
    from uuid import uuid4

    from bizdar.contracts.intelligence import ColumnCandidate, SchemaDecisionRequest
    from bizdar.models.schema import decide_schema

    request = SchemaDecisionRequest(
        schema_version="1.0",
        request_id=uuid4(),
        source_schema_hash="b" * 64,
        language="en",
        columns=[
            ColumnCandidate(
                source_column="homepage",
                declared_type="string",
                description="Official business website URL",
                sample_values=["https://example.org"],
                candidate_fields=["website", "unknown"],
            ),
            ColumnCandidate(
                source_column="business_count",
                declared_type="integer",
                description="Count of firms per city; aggregate statistics",
                sample_values=["100", "250"],
                candidate_fields=["external_id", "name", "unknown"],
            ),
        ],
    )
    result = decide_schema(request, runtime)
    assert result.outcome == "supported"
    assert [field.selected_field for field in result.fields] == ["website", "unknown"]


def test_real_evidence_to_provisional_rank(runtime, evidence_factory):
    from datetime import UTC, datetime
    from uuid import uuid4

    from bizdar.evidence.packets import build_packet
    from bizdar.features.assess import assess_service
    from bizdar.ranking.provisional import RankCandidate, rank_provisional

    business, document, _ = evidence_factory(
        text="Observed website check: Every page returns HTTP 503 Service Unavailable. "
        "The complete business website is inaccessible. The verified owner confirms customers "
        "cannot use it and urgently requests repair."
    )
    packet = build_packet(
        business, [document], language="en", cutoff_at=datetime(2026, 10, 20, tzinfo=UTC)
    )
    result = assess_service(
        packet, service="website_repair", opportunity_id=uuid4(), backend=runtime
    )
    assert result.raw_decision is not None
    assert result.outcome == "supported", result.model_dump_json()
    assert result.prediction.severity >= 2 and result.prediction.p_paid_90 is None
    ranked = rank_provisional(
        [RankCandidate(assessment=result, research_allowed=True)],
        run_id=uuid4(),
        campaign_id=uuid4(),
        cutoff_at=packet.cutoff_at,
    )
    assert ranked.entries[0].business_id == business.business_id


def test_real_ambiguous_severity_abstains_without_inventing_a_rank(runtime, evidence_factory):
    from datetime import UTC, datetime
    from uuid import uuid4

    from bizdar.evidence.packets import build_packet
    from bizdar.features.assess import assess_service
    from bizdar.ranking.provisional import RankCandidate, rank_provisional

    business, document, _ = evidence_factory(
        text="The verified business owner says: Our existing "
        "website's contact form always returns an HTTP 500 error. Customers cannot request quotes. "
        "We urgently want to hire a website repair provider this week."
    )
    packet = build_packet(
        business, [document], language="en", cutoff_at=datetime(2026, 10, 20, tzinfo=UTC)
    )
    assessed = assess_service(
        packet, service="website_repair", opportunity_id=uuid4(), backend=runtime
    )
    assert assessed.outcome == "unknown" and assessed.prediction.severity is None
    assert assessed.raw_decision is not None and assessed.prediction.p_paid_90 is None
    result = rank_provisional(
        [RankCandidate(assessment=assessed, research_allowed=True)],
        run_id=uuid4(),
        campaign_id=uuid4(),
        cutoff_at=packet.cutoff_at,
    )
    assert result.entries == []


def test_real_k2_shared_http_scheduler_handles_schema_and_service_requests(runtime):
    from concurrent.futures import ThreadPoolExecutor
    from uuid import uuid4

    from bizdar.models.server import create_app
    from fastapi.testclient import TestClient

    cases = json.loads((ROOT / "tests/fixtures/intelligence/typed-decision-smoke.json").read_text())
    schema = {
        "schema_version": "1.0",
        "request_id": str(uuid4()),
        "source_schema_hash": "a" * 64,
        "language": "en",
        "columns": [
            {
                "source_column": "homepage",
                "declared_type": "string",
                "description": "Official business website URL",
                "sample_values": ["https://example.org"],
                "candidate_fields": ["website", "unknown"],
            }
        ],
    }
    app = create_app(runtime)
    with TestClient(app, base_url="http://127.0.0.1:8081") as client, ThreadPoolExecutor() as pool:
        service = pool.submit(client.post, "/v1/systemone", json=cases[0]["request"])
        mapping = pool.submit(client.post, "/v1/schema-decisions", json=schema)
        service, mapping = service.result(timeout=15), mapping.result(timeout=15)
        assert service.status_code == mapping.status_code == 200
        assert (
            service.json()["model_revision"] == mapping.json()["model_revision"] == MODEL_REVISION
        )
        assert mapping.json()["fields"][0]["selected_field"] == "website"
        assert client.get("/health").json()["inference_queue"]["completed"] == 2
    assert not app.state.scheduler.snapshot()["worker_alive"]


def test_real_k2_can_assess_long_repetitive_html_after_exact_deduplication(
    runtime, evidence_factory
):
    from datetime import UTC, datetime
    from uuid import uuid4

    from bizdar.evidence.extract import extract_capture
    from bizdar.evidence.packets import build_packet
    from bizdar.features.assess import assess_service

    statement = (
        "Observed website check: Every page returns HTTP 503 Service Unavailable. "
        "The complete business website is inaccessible. The verified owner confirms customers "
        "cannot use it and urgently requests repair."
    )
    business, supplied, body = evidence_factory(
        text=("<p>" + statement + "</p>") * 100, mime="text/html"
    )
    interpreted = extract_capture(business.business_id, supplied.artifact, body)
    packet = build_packet(
        business,
        [interpreted.document],
        language="en",
        cutoff_at=datetime(2026, 10, 20, tzinfo=UTC),
    )
    assert len(interpreted.document.text) > 2400
    assert packet.coverage_complete and len(packet.observations) == 1
    assessed = assess_service(
        packet,
        service="website_repair",
        opportunity_id=uuid4(),
        backend=runtime,
        html_structure=[interpreted.html_structure],
    )
    assert assessed.raw_decision is not None
    assert assessed.outcome == "supported" and assessed.prediction.severity >= 2
    assert assessed.prediction.p_paid_90 is None
