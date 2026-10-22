"""Frozen temporal audit, additional to account/domain/evidence grouping checks."""

from datetime import datetime
from typing import Annotated, Literal

from pydantic import BeforeValidator, TypeAdapter, model_validator

from bizdar.contracts.common import Record, Timestamp
from bizdar.evaluation.metrics import validate_splits
from bizdar.evidence.packets import content_hash

SPLITS = ("train", "validation", "calibration", "test")
Split = Literal["train", "validation", "calibration", "test"]


def _explicit_timestamp(value):
    if not isinstance(value, (str, datetime)):
        raise ValueError("requires an explicit timezone-aware timestamp")
    return value


ExplicitTimestamp = Annotated[Timestamp, BeforeValidator(_explicit_timestamp)]


class CollectionWindow(Record):
    start_at: ExplicitTimestamp
    end_at: ExplicitTimestamp

    @model_validator(mode="after")
    def ordered(self):
        if self.start_at >= self.end_at:
            raise ValueError("collection window must have positive duration")
        return self


class TemporalSplitPolicy(Record):
    policy_version: Literal["temporal-splits-v1"] = "temporal-splits-v1"
    pipeline_frozen_at: ExplicitTimestamp
    report_at: ExplicitTimestamp
    windows: dict[Split, CollectionWindow]

    @model_validator(mode="after")
    def isolated_windows(self):
        if set(self.windows) != set(SPLITS):
            raise ValueError("declare all four temporal split windows")
        ordered = [self.windows[name] for name in SPLITS]
        if any(
            left.end_at > right.start_at
            for left, right in zip(ordered[:-1], ordered[1:], strict=True)
        ):
            raise ValueError("temporal split windows overlap or are out of order")
        if not ordered[2].end_at <= self.pipeline_frozen_at <= ordered[3].start_at:
            raise ValueError("freeze pipeline after calibration and before test collection")
        if ordered[3].end_at > self.report_at:
            raise ValueError("test collection window must finish before report time")
        return self


def _time(row: dict, key: str) -> datetime:
    value = row.get(key)
    if not isinstance(value, (str, datetime)):
        raise ValueError(f"{key} requires an explicit timezone-aware timestamp")
    return TypeAdapter(ExplicitTimestamp).validate_python(value)


def validate_temporal_splits(records: list[dict], policy: TemporalSplitPolicy | dict) -> dict:
    """Audit declared timestamps; actual immutable snapshots/locks are C's responsibility."""
    grouped = validate_splits(records)
    policy = TemporalSplitPolicy.model_validate(
        policy.model_dump(mode="json") if isinstance(policy, TemporalSplitPolicy) else policy
    )
    if not records:
        raise ValueError("temporal audit requires evaluation examples")
    if any(not grouped["split_counts"].get(split) for split in SPLITS):
        raise ValueError("temporal audit requires examples in all four splits")
    for row in records:
        cutoff = _time(row, "feature_cutoff_at")
        available = _time(row, "latest_feature_available_at")
        label_available = _time(row, "label_available_at")
        window = policy.windows[row["split"]]
        if not window.start_at <= cutoff < window.end_at:
            raise ValueError("feature cutoff outside declared split collection window")
        if available > cutoff:
            raise ValueError("future feature availability leaks across prediction cutoff")
        if not cutoff <= label_available <= policy.report_at:
            raise ValueError("label availability precedes features or exceeds report time")
        if row["split"] != "test" and label_available > policy.pipeline_frozen_at:
            raise ValueError("development label became available after pipeline freeze")
    return {
        **grouped,
        "temporal_validated": True,
        "policy": policy.model_dump(mode="json"),
        "policy_hash": content_hash(policy.model_dump(mode="json")),
        "promotion": "report_only",
    }
