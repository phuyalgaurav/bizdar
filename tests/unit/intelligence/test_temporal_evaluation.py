import copy
import json
import subprocess

import pytest

from bizdar.evaluation.temporal import validate_temporal_splits


@pytest.fixture
def temporal_input():
    policy = {
        "pipeline_frozen_at": "2026-05-15T00:00:00Z",
        "report_at": "2026-07-15T00:00:00Z",
        "windows": {
            "train": {"start_at": "2026-01-01T00:00:00Z", "end_at": "2026-03-01T00:00:00Z"},
            "validation": {"start_at": "2026-03-01T00:00:00Z", "end_at": "2026-04-01T00:00:00Z"},
            "calibration": {"start_at": "2026-04-01T00:00:00Z", "end_at": "2026-05-01T00:00:00Z"},
            "test": {"start_at": "2026-06-01T00:00:00Z", "end_at": "2026-07-01T00:00:00Z"},
        },
    }
    records = [
        {
            "example_id": f"synthetic-{split}",
            "account_id": f"synthetic-{split}",
            "split": split,
            "domains": [f"{split}.example"],
            "artifact_hashes": [],
            # Explicit test-double label origin exercises guards, not a real gold corpus.
            "label_origin": "independent_human",
            "feature_cutoff_at": f"2026-{month}-10T00:00:00Z",
            "latest_feature_available_at": f"2026-{month}-09T23:00:00Z",
            "label_available_at": f"2026-{month}-11T00:00:00Z",
        }
        for split, month in [
            ("train", "02"),
            ("validation", "03"),
            ("calibration", "04"),
            ("test", "06"),
        ]
    ]
    return records, policy


def test_temporal_report_preserves_group_checks_and_canonical_policy_hash(temporal_input):
    records, policy = temporal_input
    result = validate_temporal_splits(records, policy)
    assert result["examples"] == 4 and result["temporal_validated"]
    assert result["promotion"] == "report_only"
    equivalent = copy.deepcopy(policy)
    equivalent["pipeline_frozen_at"] = "2026-05-15T02:00:00+02:00"
    assert (
        validate_temporal_splits(list(reversed(records)), equivalent)["policy_hash"]
        == result["policy_hash"]
    )
    records[-1]["account_id"] = records[0]["account_id"]
    with pytest.raises(ValueError, match="leakage"):
        validate_temporal_splits(records, policy)


@pytest.mark.parametrize(
    "field,value,reason",
    [
        ("feature_cutoff_at", "2026-07-01T00:00:00Z", "collection window"),
        ("latest_feature_available_at", "2026-06-10T00:00:01Z", "future feature"),
        ("label_available_at", "2026-07-16T00:00:00Z", "report time"),
        ("label_available_at", "2026-06-09T00:00:00Z", "precedes features"),
        ("feature_cutoff_at", "2026-06-10T00:00:00", "timezone"),
        ("feature_cutoff_at", 1781049600, "timestamp"),
        ("latest_feature_available_at", None, "timestamp"),
    ],
)
def test_future_missing_and_naive_timestamps_rejected(temporal_input, field, value, reason):
    records, policy = temporal_input
    records[-1][field] = value
    with pytest.raises(ValueError, match=reason):
        validate_temporal_splits(records, policy)


def test_development_labels_cannot_arrive_after_frozen_pipeline(temporal_input):
    records, policy = temporal_input
    records[2]["label_available_at"] = "2026-05-16T00:00:00Z"
    with pytest.raises(ValueError, match="after pipeline freeze"):
        validate_temporal_splits(records, policy)


@pytest.mark.parametrize("value", [1781049600, "2026-05-15T00:00:00"])
def test_policy_timestamps_are_explicit_and_timezone_aware(temporal_input, value):
    records, policy = temporal_input
    policy["pipeline_frozen_at"] = value
    with pytest.raises(ValueError, match="timestamp|timezone"):
        validate_temporal_splits(records, policy)


def test_declared_windows_without_examples_do_not_pass_a_complete_audit(temporal_input):
    records, policy = temporal_input
    with pytest.raises(ValueError, match="all four splits"):
        validate_temporal_splits(records[:-1], policy)


@pytest.mark.parametrize(
    "change",
    ["overlap", "early_freeze", "late_freeze", "future_window", "missing_split", "empty_window"],
)
def test_invalid_temporal_policies_rejected(temporal_input, change):
    records, policy = temporal_input
    if change == "overlap":
        policy["windows"]["validation"]["start_at"] = "2026-02-15T00:00:00Z"
    elif change == "early_freeze":
        policy["pipeline_frozen_at"] = "2026-04-15T00:00:00Z"
    elif change == "late_freeze":
        policy["pipeline_frozen_at"] = "2026-06-02T00:00:00Z"
    elif change == "future_window":
        policy["report_at"] = "2026-06-15T00:00:00Z"
    elif change == "missing_split":
        del policy["windows"]["calibration"]
    elif change == "empty_window":
        policy["windows"]["train"]["end_at"] = policy["windows"]["train"]["start_at"]
    with pytest.raises(ValueError):
        validate_temporal_splits(records, policy)


def test_evaluate_cli_audits_temporal_policy_and_exposes_missing_policy(temporal_input, tmp_path):
    records, policy = temporal_input
    path = tmp_path / "evaluation.json"
    data = {
        "examples": records,
        "temporal_policy": policy,
        "grades": [4],
        "actionable": [True],
        "k": 1,
    }
    path.write_text(json.dumps(data))
    command = ["bizdar-intelligence", "evaluate", "--input", str(path)]
    result = json.loads(subprocess.run(command, check=True, capture_output=True, text=True).stdout)
    assert result["temporal_validation"]["temporal_validated"]
    del data["temporal_policy"]
    path.write_text(json.dumps(data))
    result = json.loads(subprocess.run(command, check=True, capture_output=True, text=True).stdout)
    assert not result["temporal_validation"]["temporal_validated"]
    with pytest.raises(ValueError, match="requires evaluation examples"):
        validate_temporal_splits([], policy)
