# Auditing frozen temporal evaluation splits

The executable audit in `python/bizdar/evaluation/temporal.py` combines account/domain/artifact isolation with explicit collection windows and a pipeline freeze. It checks declared metadata. C must retain immutable feature snapshots and the model, prompt, policy, calibration and dataset versions that make those declarations auditable. A policy hash alone does not prove that a test set was locked before somebody inspected it.

## Required inputs

Every example retains the grouping/label fields accepted by `validate_splits`: unique `example_id`, nonempty `account_id`, `split`, `domains`, `artifact_hashes`, and `label_origin`. Calibration/test require `independent_human`; never tag model or synthetic labels that way in a real corpus. The audit additionally requires:

| Timestamp | Meaning |
|---|---|
| `feature_cutoff_at` | The as-of boundary of the saved feature snapshot, before any outreach/outcomes used as targets |
| `latest_feature_available_at` | Maximum knowledge-availability time across **all** feature inputs; use ingestion/availability time as well as source observation time so a backfilled old capture cannot leak future knowledge |
| `label_available_at` | When this version of the adjudicated target became available, rather than the date of an event later used to derive it |

All timestamps require an explicit timezone and normalize to UTC. Numeric epoch values and naive local times are rejected. Features must be available by their cutoff; labels must become available at/after that cutoff and by report time. Training, validation and calibration labels must be available by `pipeline_frozen_at`. For purchase targets, label availability also depends on the matured/censored outcome rules; passing this audit alone does not derive or validate a payment label.

The policy declares all four nonempty, ordered, nonoverlapping collection windows. Each example's feature cutoff must fall in its split's window, including `start_at` and excluding `end_at`. Pipeline freeze is at/after the calibration window's end and at/before the test window's start. The test window must finish by report time. Gaps are allowed; related accounts/domains/evidence still cannot cross splits even when collected at different times.

## Policy format

This policy illustrates the shape and does not represent a collected Bizdar corpus:

```json
{
  "policy_version": "temporal-splits-v1",
  "pipeline_frozen_at": "2026-05-15T00:00:00Z",
  "report_at": "2026-07-15T00:00:00Z",
  "windows": {
    "train": {"start_at": "2026-01-01T00:00:00Z", "end_at": "2026-03-01T00:00:00Z"},
    "validation": {"start_at": "2026-03-01T00:00:00Z", "end_at": "2026-04-01T00:00:00Z"},
    "calibration": {"start_at": "2026-04-01T00:00:00Z", "end_at": "2026-05-01T00:00:00Z"},
    "test": {"start_at": "2026-06-01T00:00:00Z", "end_at": "2026-07-01T00:00:00Z"}
  }
}
```

Pass the object as `temporal_policy` alongside `examples`, `grades`, `actionable`, and optional `k` in an evaluation replay file:

```sh
uv run --extra intelligence bizdar-intelligence \
  --output data/acceptance/evaluation-report.json \
  evaluate --input data/acceptance/evaluation-input.json
```

Successful output contains group/split counts, normalized policy, canonical `policy_hash`, `temporal_validated: true`, and `promotion: "report_only"`. Invalid inputs stop evaluation with an error. Omitting `temporal_policy` keeps the earlier group-only replay available, but the report explicitly returns `temporal_validated: false` with `no_temporal_policy_supplied`.

Use `validate_temporal_splits(records, policy)` directly in the evaluation pipeline. Commit/freeze the policy and split manifest before running the locked test. Corrections to features, labels or the pipeline create new versions and invalidate affected comparisons. The audit neither creates independent labels nor certifies ranking quality, Laya superiority or commercial lift. The [evaluation plan](model-and-sales-evaluation.md) defines those separate gates.
