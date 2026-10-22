"""A's schema handoff: bounded options, exact request identity and retained traces."""

from typing import Protocol
from urllib.parse import quote

from bizdar.contracts.intelligence import (
    ColumnCandidate,
    FieldDecision,
    SchemaDecisionRequest,
    SchemaDecisionResult,
)
from bizdar.contracts.registry import validate_message
from bizdar.models.decisions import (
    MODEL_ID,
    MODEL_REVISION,
    DecisionQuestion,
    DecisionRequest,
    DecisionResponse,
    validate_response,
)
from bizdar.models.k2 import ModelBusyError


class DecisionBackend(Protocol):
    def decide(self, request: DecisionRequest) -> DecisionResponse: ...


POLICY_VERSION = "schema-abstention-v1"


def _validated_request(request: SchemaDecisionRequest) -> SchemaDecisionRequest:
    request = validate_message(
        "intelligence/schema-decision-request", request.model_dump(mode="json")
    )
    names = [column.source_column for column in request.columns]
    if len(names) != len(set(names)):
        raise ValueError("source column names must be unique")
    return request


def _question(column: ColumnCandidate) -> DecisionRequest:
    options = dict.fromkeys(column.candidate_fields)
    options["unknown"] = None
    return DecisionRequest(
        state=column.model_dump(mode="json"),
        questions={
            "field": DecisionQuestion(
                type="choice",
                instructions="Choose the actual semantic field using the "
                "column description, type, units and sample values. Counts of businesses "
                "are aggregate statistics, never an individual business ID. Do not guess.",
                criteria={
                    key: f"Canonical business field: {key}"
                    if key != "unknown"
                    else "Insufficient or ambiguous evidence; do not map"
                    for key in options
                },
            )
        },
    )


def _selection(response: DecisionResponse) -> str:
    answer = response.answers["field"]
    # Provisional abstention rule, not a calibrated accuracy guarantee.
    return answer.selected if answer.probabilities[answer.selected] >= 0.7 else "unknown"


def _reference(request: SchemaDecisionRequest, column: ColumnCandidate) -> str:
    return f"schema:{request.source_schema_hash}#column:{quote(column.source_column, safe='')}"


def validate_schema_result(
    request: SchemaDecisionRequest, result: SchemaDecisionResult
) -> SchemaDecisionResult:
    """Validate a saved/remote result against its request before applying mappings.

    Trace checks establish internal consistency, not correctness of the model's semantics.
    """
    request = _validated_request(request)
    result = validate_message("intelligence/schema-decision-result", result.model_dump(mode="json"))
    if (
        result.request_id != request.request_id
        or result.source_schema_hash != request.source_schema_hash
    ):
        raise ValueError("schema result request identity mismatch")
    if result.model_id != MODEL_ID or result.model_revision != MODEL_REVISION:
        raise ValueError("schema result model revision mismatch")
    metadata = result.extensions.get("bizdar.intelligence", {})
    if not isinstance(metadata, dict) or metadata.get("policy_version") != POLICY_VERSION:
        raise ValueError("unknown schema decision policy")
    traces = metadata.get("raw_model_calls")
    if not isinstance(traces, list):
        raise ValueError("schema decision traces required")
    supported_language = request.language.lower() in {"en", "en-us", "en-gb"}
    if not supported_language:
        if result.outcome != "unsupported_language" or result.fields or traces:
            raise ValueError("unsupported language cannot produce mappings or traces")
        return result
    if result.outcome == "unsupported_language":
        raise ValueError("schema outcome contradicts supported language")
    columns = [column for column in request.columns if set(column.candidate_fields) != {"unknown"}]
    if len(traces) > len(columns):
        raise ValueError("extra schema decision traces")
    selections = {}
    for column, trace in zip(columns, traces, strict=False):
        response = validate_response(_question(column), DecisionResponse.model_validate(trace))
        selections[column.source_column] = _selection(response)
    if result.outcome == "error":
        if result.fields:
            raise ValueError("failed schema decision cannot publish partial mappings")
        return result
    if len(traces) != len(columns):
        raise ValueError("missing schema decision traces")
    if [field.source_column for field in result.fields] != [
        c.source_column for c in request.columns
    ]:
        raise ValueError("schema result columns/order differ from request")
    for column, field in zip(request.columns, result.fields, strict=True):
        selected = selections.get(column.source_column, "unknown")
        if field.selected_field != selected:
            raise ValueError("schema mapping disagrees with raw decision/abstention policy")
        if selected != "unknown" and selected not in column.candidate_fields:
            raise ValueError("schema mapping chose an unsupplied candidate")
        expected = [_reference(request, column)] if selected != "unknown" else []
        if field.evidence_refs != expected:
            raise ValueError("schema mapping evidence does not match source column")
    expected_outcome = (
        "supported"
        if any(f.selected_field != "unknown" for f in result.fields)
        else "insufficient_evidence"
    )
    if result.outcome != expected_outcome:
        raise ValueError("schema outcome contradicts field decisions")
    return result


def decide_schema(request: SchemaDecisionRequest, backend: DecisionBackend) -> SchemaDecisionResult:
    request = _validated_request(request)
    fields, traces = [], []
    outcome = "supported"
    if request.language.lower() not in {"en", "en-us", "en-gb"}:
        outcome = "unsupported_language"
    else:
        try:
            for column in request.columns:
                if set(column.candidate_fields) == {"unknown"}:
                    fields.append(
                        FieldDecision(
                            source_column=column.source_column,
                            selected_field="unknown",
                            evidence_refs=[],
                        )
                    )
                    continue
                question = _question(column)
                response = validate_response(question, backend.decide(question))
                traces.append(response.model_dump(mode="json"))
                selected = _selection(response)
                if selected != "unknown" and selected not in column.candidate_fields:
                    raise ValueError("model chose an unsupplied mapping candidate")
                fields.append(
                    FieldDecision(
                        source_column=column.source_column,
                        selected_field=selected,
                        evidence_refs=[_reference(request, column)]
                        if selected != "unknown"
                        else [],
                    )
                )
            if all(field.selected_field == "unknown" for field in fields):
                outcome = "insufficient_evidence"
        except ModelBusyError:
            # Admission/deadline backpressure is retryable; publish no partial mapping.
            raise
        except (RuntimeError, ValueError):
            outcome, fields = "error", []
    result = SchemaDecisionResult(
        schema_version="1.0",
        request_id=request.request_id,
        source_schema_hash=request.source_schema_hash,
        model_id=MODEL_ID,
        model_revision=MODEL_REVISION,
        outcome=outcome,
        fields=fields,
        extensions={
            "bizdar.intelligence": {
                "policy_version": POLICY_VERSION,
                "raw_model_calls": traces,
            }
        },
    )
    return validate_schema_result(request, result)
