import copy
import math
from uuid import uuid4

import pytest

from bizdar.contracts.intelligence import (
    ColumnCandidate,
    SchemaDecisionRequest,
    SchemaDecisionResult,
)
from bizdar.models.schema import decide_schema, validate_schema_result


@pytest.fixture
def schema_request():
    return SchemaDecisionRequest(
        schema_version="1.0",
        request_id=uuid4(),
        source_schema_hash="a" * 64,
        language="en",
        columns=[
            ColumnCandidate(
                source_column="business count",
                declared_type="integer",
                sample_values=["1234"],
                candidate_fields=["unknown"],
            ),
            ColumnCandidate(
                source_column="home/page #1",
                declared_type="string",
                sample_values=["https://example.org"],
                candidate_fields=["website", "unknown"],
            ),
        ],
    )


def test_result_roundtrip_with_unknown_only_column_and_escaped_reference(schema_request, backend):
    result = decide_schema(schema_request, backend)
    assert backend.calls == 1
    assert result.fields[0].selected_field == "unknown" and not result.fields[0].evidence_refs
    assert result.fields[1].evidence_refs == ["schema:" + "a" * 64 + "#column:home%2Fpage%20%231"]
    assert validate_schema_result(schema_request, result) == result


@pytest.mark.parametrize(
    "mutation",
    [
        "request_id",
        "schema_hash",
        "revision",
        "missing_column",
        "duplicate_column",
        "field_order",
        "unsupplied_field",
        "foreign_evidence",
        "unknown_evidence",
        "outcome",
        "policy",
        "missing_trace",
        "extra_trace",
        "raw_revision",
        "raw_options",
    ],
)
def test_saved_result_cannot_change_request_mapping_or_model_trace(
    mutation, schema_request, backend
):
    data = decide_schema(schema_request, backend).model_dump(mode="json")
    metadata = data["extensions"]["bizdar.intelligence"]
    if mutation == "request_id":
        data["request_id"] = str(uuid4())
    elif mutation == "schema_hash":
        data["source_schema_hash"] = "b" * 64
    elif mutation == "revision":
        data["model_revision"] = "0" * 40
    elif mutation == "missing_column":
        data["fields"].pop()
    elif mutation == "duplicate_column":
        data["fields"][1] = copy.deepcopy(data["fields"][0])
    elif mutation == "field_order":
        data["fields"].reverse()
    elif mutation == "unsupplied_field":
        data["fields"][1]["selected_field"] = "external_id"
    elif mutation == "foreign_evidence":
        data["fields"][1]["evidence_refs"] = ["schema:" + "b" * 64 + "#column:other"]
    elif mutation == "unknown_evidence":
        data["fields"][0]["evidence_refs"] = ["invented"]
    elif mutation == "outcome":
        data["outcome"] = "insufficient_evidence"
    elif mutation == "policy":
        metadata["policy_version"] = "invented"
    elif mutation == "missing_trace":
        metadata["raw_model_calls"] = []
    elif mutation == "extra_trace":
        metadata["raw_model_calls"] *= 2
    elif mutation == "raw_revision":
        metadata["raw_model_calls"][0]["model_revision"] = "0" * 40
    elif mutation == "raw_options":
        answer = metadata["raw_model_calls"][0]["answers"]["field"]
        answer["probabilities"]["name"] = answer["probabilities"].pop("website")
        answer["selected"] = "name"
    with pytest.raises(ValueError):
        validate_schema_result(schema_request, SchemaDecisionResult.model_validate(data))


def test_abstention_unsupported_and_partial_failure_states(schema_request, backend):
    request = schema_request.model_copy(update={"language": "ne"})
    unsupported = decide_schema(request, backend)
    assert unsupported.outcome == "unsupported_language" and backend.calls == 0
    with pytest.raises(ValueError, match="language"):
        validate_schema_result(schema_request, unsupported)

    class Failing:
        def decide(self, request):
            raise RuntimeError("synthetic outage")

    failed = decide_schema(schema_request, Failing())
    assert failed.outcome == "error" and not failed.fields
    assert validate_schema_result(schema_request, failed) == failed
    partial = failed.model_copy(update={"fields": decide_schema(schema_request, backend).fields})
    with pytest.raises(ValueError, match="partial"):
        validate_schema_result(schema_request, partial)
    backend.answers["field"] = "unknown"
    abstained = decide_schema(schema_request, backend)
    assert abstained.outcome == "insufficient_evidence"


def test_low_probability_cannot_be_republished_as_supported_mapping(schema_request, backend):
    from bizdar.models.decisions import DecisionAnswer

    class Uncertain:
        def decide(self, request):
            response = backend.decide(request)
            answer = DecisionAnswer(
                probabilities={"website": 0.6, "unknown": 0.4},
                selected="website",
                temperature_scaled_logits=[math.log(0.6), math.log(0.4)],
            )
            return response.model_copy(update={"answers": {"field": answer}})

    result = decide_schema(schema_request, Uncertain())
    assert result.outcome == "insufficient_evidence"
    assert all(field.selected_field == "unknown" for field in result.fields)
    result.fields[1].selected_field = "website"
    with pytest.raises(ValueError, match="abstention"):
        validate_schema_result(schema_request, result)


def test_failure_after_first_model_call_discards_all_partial_mappings(schema_request, backend):
    extra = schema_request.columns[1].model_copy(update={"source_column": "backup_homepage"})
    request = schema_request.model_copy(update={"columns": [*schema_request.columns, extra]})

    class FailsSecond:
        def decide(self, request):
            if backend.calls:
                raise RuntimeError("synthetic failure after first response")
            return backend.decide(request)

    result = decide_schema(request, FailsSecond())
    assert result.outcome == "error" and result.fields == []
    assert len(result.extensions["bizdar.intelligence"]["raw_model_calls"]) == 1
    assert validate_schema_result(request, result) == result


def test_local_schema_client_checks_response_identity(schema_request, backend, monkeypatch):
    httpx = pytest.importorskip("httpx")
    from bizdar.models.client import LocalDecisionClient

    data = decide_schema(schema_request, backend).model_dump(mode="json")
    calls = []

    def response(request):
        calls.append(request.url.path)
        return httpx.Response(200, json=data)

    original = httpx.Client
    monkeypatch.setattr(
        httpx,
        "Client",
        lambda **kwargs: original(transport=httpx.MockTransport(response), **kwargs),
    )
    client = LocalDecisionClient("http://127.0.0.1:8081")
    assert client.decide_schema(schema_request).outcome == "supported"
    data["request_id"] = str(uuid4())
    with pytest.raises(ValueError, match="identity"):
        client.decide_schema(schema_request)
    assert calls == ["/v1/schema-decisions"] * 2
