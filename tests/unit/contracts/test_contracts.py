import copy
import json

import pytest
from jsonschema import ValidationError

from bizdar.contracts.registry import export_contracts, validate_message
from tests.support.paths import ROOT

CASES = json.loads((ROOT / "contracts/fixtures/manifest.json").read_text())


@pytest.mark.parametrize("case", CASES, ids=lambda case: case["file"])
def test_shared_wire_fixture(case):
    value = json.loads((ROOT / "contracts/fixtures" / case["file"]).read_text())
    if case["valid"]:
        validate_message(case["contract"], value)
    else:
        with pytest.raises(ValidationError):
            validate_message(case["contract"], value)


def test_exported_schemas_match_typed_sources():
    assert export_contracts(ROOT, check=True) == 0


def test_utc_normalization_and_real_json_types():
    value = json.loads((ROOT / "contracts/fixtures/valid/job-envelope.json").read_text())
    value["available_at"] = "2026-10-16T05:45:00+05:45"
    parsed = validate_message("jobs/job-envelope", value)
    assert parsed.available_at.isoformat() == "2026-10-16T00:00:00+00:00"
    value["attempt_count"] = "1"
    with pytest.raises(ValidationError):
        validate_message("jobs/job-envelope", value)


def test_calibrated_sales_probability_needs_calibration_revision():
    value = json.loads((ROOT / "contracts/fixtures/valid/service-prediction.json").read_text())
    value.update(maturity="validated_sales", p_paid_90=0.5)
    with pytest.raises(ValidationError):
        validate_message("intelligence/service-prediction", value)
    value["calibration_revision"] = "synthetic-test-calibrator"
    validate_message("intelligence/service-prediction", value)
    other = copy.deepcopy(value)
    other["p_paid_90"] = 1.01
    with pytest.raises(ValidationError):
        validate_message("intelligence/service-prediction", other)


@pytest.mark.parametrize(
    "change",
    [
        {"amount": 1.25, "currency": "USD"},
        {"operator_minutes": 12.5},
        {"amount": "5.00", "currency": None},
        {"operator_minutes": "NaN"},
    ],
)
def test_cost_contract_prevents_float_coercion_and_unknown_value_bypasses(change):
    value = json.loads((ROOT / "contracts/fixtures/valid/cost-event.json").read_text())
    value.update(change)
    with pytest.raises(ValidationError):
        validate_message("api/cost-event", value)
