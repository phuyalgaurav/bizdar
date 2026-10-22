import hashlib
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from pydantic import ValidationError

from bizdar.contracts.intelligence import ColumnCandidate, SchemaDecisionRequest
from bizdar.evidence.packets import TextDocument, build_packet
from bizdar.features.assess import assess_service, validate_assessment
from bizdar.models.decisions import (
    DecisionAnswer,
    DecisionQuestion,
    DecisionRequest,
    validate_response,
)
from bizdar.models.schema import decide_schema


@pytest.mark.parametrize(
    "values",
    [
        {"type": "choice", "instructions": "x", "criteria": {"one": "Only one"}},
        {"type": "score", "instructions": "x", "criteria": ["duplicate", "duplicate"]},
        {"type": "noul", "instructions": "x", "criteria": {"yes": "yes"}},
    ],
)
def test_invalid_typed_options_rejected(values):
    with pytest.raises(ValidationError):
        DecisionQuestion.model_validate(values)


@pytest.mark.parametrize(
    "probabilities,selected,logits",
    [
        ({"a": 0.2, "b": 0.2}, "a", [1, 2]),
        ({"a": float("nan"), "b": 0.5}, "a", [1, 2]),
        ({"a": 0.9, "b": 0.1}, "b", [1, 2]),
        ({"a": 0.9, "b": 0.1}, "a", [1]),
    ],
)
def test_invalid_distributions_rejected(probabilities, selected, logits):
    with pytest.raises(ValidationError):
        DecisionAnswer(
            probabilities=probabilities, selected=selected, temperature_scaled_logits=logits
        )


def test_response_must_match_revision_and_option_order(backend):
    request = DecisionRequest(
        state="Synthetic",
        questions={
            "field": DecisionQuestion(
                type="choice",
                instructions="Choose",
                criteria={"website": "Website", "unknown": "Unknown"},
            )
        },
    )
    response = backend.decide(request)
    assert validate_response(request, response) == response
    with pytest.raises(ValueError, match="revision"):
        validate_response(request, response.model_copy(update={"model_revision": "0" * 40}))
    answer = response.answers["field"].model_copy(
        update={
            "probabilities": {"unknown": 0.01, "website": 0.99},
            "temperature_scaled_logits": list(
                reversed(response.answers["field"].temperature_scaled_logits)
            ),
        }
    )
    with pytest.raises(ValueError, match="options/order"):
        validate_response(request, response.model_copy(update={"answers": {"field": answer}}))


def test_literal_spans_and_packet_hash_are_reproducible(evidence_factory):
    business, doc, _ = evidence_factory()
    cutoff = datetime(2026, 10, 20, tzinfo=UTC)
    first = build_packet(business, [doc], language="en", cutoff_at=cutoff)
    replay = build_packet(business, [doc], language="en", cutoff_at=cutoff)
    assert first.fingerprint() == replay.fingerprint()
    for observation in first.observations:
        assert doc.text[observation.start : observation.end] == observation.quote
        assert observation.first_party
    changed = doc.model_copy(update={"text": "tampered"})
    with pytest.raises(ValueError, match="checksum"):
        build_packet(business, [changed], language="en", cutoff_at=cutoff)


@pytest.mark.parametrize(
    "reason", ["stale", "truncated", "context", "unsupported_language", "identity"]
)
def test_missing_or_unsupported_evidence_does_not_invoke_model(reason, evidence_factory, backend):
    cutoff = datetime(2026, 10, 20, tzinfo=UTC)
    kwargs = {}
    if reason == "stale":
        kwargs["captured_at"] = cutoff - timedelta(days=40)
    if reason == "identity":
        kwargs["identity"] = "unresolved"
    if reason == "context":
        kwargs["text"] = "\n".join(f"Distinct source fact {i}: " + "x" * 300 for i in range(10))
    business, doc, _ = evidence_factory(**kwargs)
    if reason == "truncated":
        doc = doc.model_copy(update={"truncated": True})
    packet = build_packet(
        business,
        [doc],
        language="ne" if reason == "unsupported_language" else "en",
        cutoff_at=cutoff,
    )
    assessed = assess_service(
        packet, service="website_repair", opportunity_id=uuid4(), backend=backend
    )
    assert assessed.prediction.severity is None
    assert assessed.prediction.p_paid_90 is None
    assert assessed.prediction.evidence_refs == []
    assert backend.calls == 0


def test_future_capture_and_mismatched_business_rejected(evidence_factory):
    cutoff = datetime(2026, 10, 20, tzinfo=UTC)
    business, doc, _ = evidence_factory(captured_at=cutoff + timedelta(days=1))
    with pytest.raises(ValueError, match="future"):
        build_packet(business, [doc], language="en", cutoff_at=cutoff)
    business, doc, _ = evidence_factory()
    with pytest.raises(ValueError, match="belong"):
        build_packet(
            business,
            [doc.model_copy(update={"business_id": uuid4()})],
            language="en",
            cutoff_at=cutoff,
        )


def test_assessment_provisional_and_tampering_rejected(assessment_factory):
    result = assessment_factory()
    validate_assessment(result)
    assert result.outcome == "supported" and result.prediction.severity == 3
    assert result.prediction.maturity == "provisional" and result.prediction.p_paid_90 is None
    changed = result.model_copy(
        update={"prediction": result.prediction.model_copy(update={"severity": 4})}
    )
    with pytest.raises(ValueError, match="disagrees"):
        validate_assessment(changed)


@pytest.mark.parametrize("metadata", [None, [], "invalid", 42, True])
def test_malformed_saved_metadata_is_a_validation_error(assessment_factory, metadata):
    result = assessment_factory()
    result.prediction.extensions["bizdar.intelligence"] = metadata
    with pytest.raises(ValueError, match="metadata"):
        validate_assessment(result)


def test_model_failure_is_unknown_not_a_default_score(evidence_factory):
    class Broken:
        def decide(self, request):
            raise RuntimeError("synthetic unavailable backend")

    business, doc, _ = evidence_factory()
    packet = build_packet(
        business, [doc], language="en", cutoff_at=datetime(2026, 10, 20, tzinfo=UTC)
    )
    assessed = assess_service(
        packet, service="website_repair", opportunity_id=uuid4(), backend=Broken()
    )
    assert assessed.outcome == "model_error"
    assert assessed.prediction.severity is None and assessed.prediction.p_paid_90 is None


def test_schema_only_supplied_options_and_exact_request_identity(backend):
    request = SchemaDecisionRequest(
        schema_version="1.0",
        request_id=uuid4(),
        source_schema_hash="a" * 64,
        language="en",
        columns=[
            ColumnCandidate(
                source_column="homepage",
                declared_type="string",
                sample_values=["https://example.org"],
                candidate_fields=["website", "unknown"],
            )
        ],
    )
    result = decide_schema(request, backend)
    assert (
        result.request_id == request.request_id
        and result.source_schema_hash == request.source_schema_hash
    )
    assert result.fields[0].selected_field == "website"
    assert result.fields[0].evidence_refs[0].endswith("#column:homepage")
    assert result.extensions["bizdar.intelligence"]["raw_model_calls"]
    duplicated = request.model_copy(update={"columns": request.columns * 2})
    with pytest.raises(ValueError, match="unique"):
        decide_schema(duplicated, backend)
    assert (
        decide_schema(request.model_copy(update={"language": "ne"}), backend).outcome
        == "unsupported_language"
    )


def test_text_document_hash_validates():
    with pytest.raises(ValidationError):
        TextDocument.model_validate(
            {"text": "not enough fields", "text_sha256": hashlib.sha256(b"x").hexdigest()}
        )
