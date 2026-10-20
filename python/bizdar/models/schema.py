"""A's schema handoff: bounded options, exact request identity and retained traces."""

from typing import Protocol
from urllib.parse import quote

from bizdar.contracts.intelligence import FieldDecision, SchemaDecisionRequest, SchemaDecisionResult
from bizdar.contracts.registry import validate_message
from bizdar.models.decisions import (
    MODEL_ID,
    MODEL_REVISION,
    DecisionQuestion,
    DecisionRequest,
    DecisionResponse,
    validate_response,
)


class DecisionBackend(Protocol):
    def decide(self, request: DecisionRequest) -> DecisionResponse: ...


def decide_schema(request: SchemaDecisionRequest, backend: DecisionBackend) -> SchemaDecisionResult:
    request = validate_message(
        "intelligence/schema-decision-request", request.model_dump(mode="json")
    )
    names = [column.source_column for column in request.columns]
    if len(names) != len(set(names)):
        raise ValueError("source column names must be unique")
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
                options = dict.fromkeys(column.candidate_fields)
                options["unknown"] = None
                options = {
                    key: f"Canonical business field: {key}"
                    if key != "unknown"
                    else "Insufficient or ambiguous evidence; do not map"
                    for key in options
                }
                question = DecisionRequest(
                    state=column.model_dump(mode="json"),
                    questions={
                        "field": DecisionQuestion(
                            type="choice",
                            instructions="Choose the actual semantic field using the "
                            "column description, type, units and sample values. "
                            "Counts of businesses "
                            "are aggregate statistics, never an individual business ID. "
                            "Do not guess.",
                            criteria=options,
                        )
                    },
                )
                response = validate_response(question, backend.decide(question))
                traces.append(response.model_dump(mode="json"))
                answer = response.answers["field"]
                selected = answer.selected
                # Provisional abstention rule, not a calibrated accuracy guarantee.
                if answer.probabilities[selected] < 0.7:
                    selected = "unknown"
                if selected != "unknown" and selected not in column.candidate_fields:
                    raise ValueError("model chose an unsupplied mapping candidate")
                fields.append(
                    FieldDecision(
                        source_column=column.source_column,
                        selected_field=selected,
                        evidence_refs=[
                            f"schema:{request.source_schema_hash}#column:"
                            f"{quote(column.source_column, safe='')}"
                        ]
                        if selected != "unknown"
                        else [],
                    )
                )
            if all(field.selected_field == "unknown" for field in fields):
                outcome = "insufficient_evidence"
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
                "policy_version": "schema-abstention-v1",
                "raw_model_calls": traces,
            }
        },
    )
    return validate_message("intelligence/schema-decision-result", result.model_dump(mode="json"))
