"""Generate and validate the same frozen schemas consumed by Go."""

import json
from pathlib import Path
from typing import Any

from jsonschema import Draft202012Validator, FormatChecker

from bizdar.contracts.acquisition import BusinessEvidence, SourceCandidate
from bizdar.contracts.api import CostEvent, SalesEvent, SuppressionCommand
from bizdar.contracts.common import Message
from bizdar.contracts.intelligence import (
    RankSnapshot,
    SchemaDecisionRequest,
    SchemaDecisionResult,
    ScoreJobInput,
    ServicePrediction,
)
from bizdar.contracts.jobs import BudgetReservation, ClaimedJob, JobEnvelope

CONTRACTS: dict[str, type[Message]] = {
    "jobs/job-envelope": JobEnvelope,
    "jobs/claimed-job": ClaimedJob,
    "jobs/budget-reservation": BudgetReservation,
    "acquisition/source-candidate": SourceCandidate,
    "acquisition/business-evidence": BusinessEvidence,
    "intelligence/schema-decision-request": SchemaDecisionRequest,
    "intelligence/schema-decision-result": SchemaDecisionResult,
    "intelligence/service-prediction": ServicePrediction,
    "intelligence/rank-snapshot": RankSnapshot,
    "api/sales-event": SalesEvent,
    "api/suppression-command": SuppressionCommand,
    "api/cost-event": CostEvent,
    "intelligence/score-job-input": ScoreJobInput,
}


def schema_for(name: str) -> dict[str, Any]:
    schema = CONTRACTS[name].model_json_schema()
    schema["$schema"] = "https://json-schema.org/draft/2020-12/schema"
    schema["$id"] = f"https://bizdar.invalid/contracts/{name}.v1.json"
    rules: list[dict[str, Any]] = []
    if name == "intelligence/score-job-input":
        nested = schema["$defs"]["BusinessEvidence"]
        nested["allOf"] = schema_for("acquisition/business-evidence")["allOf"]
        nested["properties"]["artifacts"]["maxItems"] = 8
    if name == "acquisition/source-candidate":
        rules.append(
            {
                "if": {"properties": {"policy_status": {"const": "allowed"}}},
                "then": {
                    "required": ["policy_rule", "license_evidence_ref"],
                    "properties": {
                        key: {"type": "string", "minLength": 1}
                        for key in ("policy_rule", "license_evidence_ref")
                    },
                },
            }
        )
    if name == "acquisition/business-evidence":
        rules.append(
            {
                "if": {"properties": {"identity_state": {"const": "verified"}}},
                "then": {
                    "required": ["official_url"],
                    "properties": {
                        "official_url": {"type": "string"},
                        "identity_evidence_refs": {"minItems": 2, "uniqueItems": True},
                    },
                },
                "else": {"properties": {"official_url": {"type": "null"}}},
            }
        )
        rules.append(
            {
                "if": {"properties": {"identity_state": {"const": "business_verified"}}},
                "then": {
                    "required": ["extensions"],
                    "properties": {
                        "identity_evidence_refs": {"minItems": 2, "uniqueItems": True},
                        "extensions": {
                            "required": ["bizdar.identity_scope", "bizdar.identity_valid_until"],
                            "properties": {
                                "bizdar.identity_scope": {"const": "registry_directory_business"},
                                "bizdar.identity_valid_until": {
                                    "type": "string",
                                    "format": "date-time",
                                },
                            },
                        },
                    },
                },
            }
        )
    if name == "intelligence/service-prediction":
        rules.extend(
            [
                {
                    "if": {"properties": {"maturity": {"const": "validated_sales"}}},
                    "then": {
                        "required": ["calibration_revision"],
                        "properties": {
                            "p_paid_90": {"type": "number"},
                            "calibration_revision": {"type": "string", "minLength": 1},
                        },
                    },
                    "else": {"properties": {"p_paid_90": {"type": "null"}}},
                },
                {
                    "if": {"properties": {"severity": {"type": "integer"}}},
                    "then": {"properties": {"evidence_refs": {"minItems": 1}}},
                },
            ]
        )
    if name == "api/sales-event":
        rules.append(
            {
                "if": {"properties": {"event_type": {"enum": ["payment", "refund"]}}},
                "then": {
                    "required": ["amount", "currency", "evidence_ref"],
                    "properties": {
                        "amount": {"type": "string"},
                        "currency": {"type": "string"},
                        "evidence_ref": {"type": "string", "minLength": 1},
                    },
                },
            }
        )
        rules.append(
            {
                "if": {"required": ["amount"], "properties": {"amount": {"type": "string"}}},
                "then": {"required": ["currency"], "properties": {"currency": {"type": "string"}}},
            }
        )
    if name == "api/cost-event":
        rules.extend(
            [
                {
                    "if": {"properties": {"amount": {"type": "string"}}, "required": ["amount"]},
                    "then": {
                        "properties": {"currency": {"type": "string"}},
                        "required": ["currency"],
                    },
                    "else": {
                        "properties": {
                            "currency": {"type": "null"},
                            "cost_type": {"const": "operator_time"},
                            "operator_minutes": {"type": "string"},
                        },
                        "required": ["operator_minutes"],
                    },
                },
            ]
        )
    if name == "api/suppression-command":
        for scopes, constraint in [
            (
                ["business", "account", "campaign"],
                {
                    "format": "uuid",
                    "pattern": "^[a-f0-9]{8}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{12}$",
                },
            ),
            (["contact"], {"pattern": "^[a-f0-9]{64}$"}),
            (["domain"], {"pattern": r"^[a-z0-9]+([.-][a-z0-9]+)*\.[a-z]{2,63}$"}),
        ]:
            rules.append(
                {
                    "if": {"properties": {"scope": {"enum": scopes}}},
                    "then": {"properties": {"target_key": constraint}},
                }
            )
    if rules:
        schema["allOf"] = rules
    Draft202012Validator.check_schema(schema)
    return schema


def validate_message(name: str, value: dict[str, Any]) -> Message:
    # Validation happens before Pydantic normalization, so numeric strings cannot
    # silently become numbers on Python while being rejected by Go.
    Draft202012Validator(schema_for(name), format_checker=FormatChecker()).validate(value)
    return CONTRACTS[name].model_validate(value)


def export_contracts(root: Path, *, check: bool = False) -> int:
    changed = 0
    for name in CONTRACTS:
        path = root / "contracts" / f"{name}.v1.json"
        expected = json.dumps(schema_for(name), indent=2, sort_keys=True) + "\n"
        if path.exists() and path.read_text() == expected:
            continue
        changed += 1
        if not check:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(expected)
    if check and changed:
        raise ValueError(f"{changed} generated contract files are missing or stale")
    return changed
