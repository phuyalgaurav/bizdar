# Testing and quality evaluation

Use different evidence for software correctness, live workflow, independent lead
quality, and commercial outcomes. A synthetic fixture, successful HTTP response,
or model smoke test cannot establish all four.

## Reproducible checks

From the repository root with Python 3.13, uv, Go 1.25, and required disk headroom:

```sh
make check
make contracts
make test-race
make test-integration
uv lock --check
uv build
```

`make check` runs Ruff lint/format, exported-schema checks, Go formatting/vet/tests,
and regular Python tests. Python test targets explicitly include intelligence,
workbench, and recovery extras so a fresh environment runs parsing/API tests.
`make contracts` runs the shared valid/invalid fixture manifest in both languages.
Fixtures are synthetic and do not establish real acquisition or ranking quality.

The integration harness in [tools/postgres-test](../tools/postgres-test) downloads
pinned PostgreSQL test binaries on first use, creates an isolated loopback cluster,
and cleans it up afterward. It never substitutes the live application database.
Production storage guards also apply to ordinary child processes; sufficient
temporary-filesystem headroom is required. Small explicit fixture policies are
not evidence that a production filesystem has capacity.

## Actual model and recovery checks

After explicitly installing/verifying the pinned checkpoint:

```sh
make test-model
uv run --extra intelligence python -m bizdar.models.http_smoke \
  --device mps --output data/acceptance/k2-http-smoke-new.json
```

For a checkpoint outside this checkout, set `BIZDAR_MODEL_DIR` for model-enabled
integration runs, or use the model test's expected directory. Do not download a
substitute to turn a missing-model skip into a pass. Tests cover adapter behavior,
typed outputs, scheduler isolation/deadlines, and score-to-rank interfaces; they
do not establish population semantic accuracy.

`BIZDAR_TEST_RECOVERY_PEER=1 make test-integration` enables a separate PostgreSQL
peer. Matching-major native `pg_dump`/`pg_restore` tools and the recovery extra are
required. See [recovery](operations/recovery.md) for the complete isolated drill.

## Explicit live acceptance

Some tests are opt-in because they make public requests, mount private test disk
images, start native services, require a real browser, or run a declared load.
Skipped means unverified by that run. Select exact cases with `PYTEST_ADDOPTS` and
use a fresh ignored output directory. Never create a passing receipt without
performing and observing the required actions.

| Acceptance | Opt-in setting / reference |
|---|---|
| Public acquisition/recovery | `BIZDAR_ACQUISITION_LIVE=1`; read the selected integration case before dispatch. |
| Artifact-volume exhaustion on macOS | `BIZDAR_DISK_ACCEPTANCE_DIRECTORY`; select `real_artifact_volume_exhaustion`. Tests do not exhaust the PostgreSQL volume. |
| Native K2 crash/restart | `BIZDAR_NATIVE_MODEL_ACCEPTANCE_DIRECTORY`; select `actual_native_model_crash_restart_and_inference`. |
| Workbench browser flow | `BIZDAR_BROWSER_ACCEPTANCE_DIRECTORY`; select `live_browser_workbench_workflow`. |
| Lost-response browser retry | `BIZDAR_RETRY_ACCEPTANCE_DIRECTORY`; select `live_browser_pending_save_reload`. |
| Accounting corrections in browser | `BIZDAR_ACCOUNTING_ACCEPTANCE_DIRECTORY`; select `live_browser_accounting_corrections`. |
| Saved-read API workload | [workbench-api-workload.md](evaluation/workbench-api-workload.md). This file is also hashed by its acceptance test. |

Browser harnesses write private `ready.json` instructions, then independently
inspect SQL after an observed `browser-finished.json` verdict. Their synthetic
payments, leads, and outcomes are not real prospects or revenue. Run public probes
through their declared limits; a separate browser navigation is not metered Go
crawler traffic.

## Independent ranking evaluation

[evaluation/comparison.py](../src/bizdar/evaluation/comparison.py) compares saved
candidate/baseline orders over the same judged eligible pool. Each order must be
a full permutation of the same item IDs. Keep one primary item per purchasing
account. Freeze candidate/baseline recipe manifests, policy, metric, and test pool
before evaluating. Retain independent human annotations and adjudication records;
a `label_origin` field does not prove who labelled an example.

The implementation reports paired NDCG@k and actionable precision@k differences,
with whole-group percentile bootstrap intervals. Related accounts, domains,
artifact hashes, and repeated examples must remain in the same group. Incomplete
gold, insufficient pool size, or missing actionability holds the affected aggregate
metric; one independent group produces no bootstrap interval. A positive interval
still returns a report, not automatic promotion or superiority over Laya.

[evaluation/temporal.py](../src/bizdar/evaluation/temporal.py) checks explicit
train/validation/calibration/test windows and a pipeline freeze. Each example
records `feature_cutoff_at`, `latest_feature_available_at`, and `label_available_at`
with timezones. Feature availability must precede cutoff; pre-test labels must be
available by freeze; related entities cannot cross splits. Old source timestamps
do not excuse features backfilled after cutoff.

```sh
uv run --extra intelligence bizdar-intelligence \
  --output data/acceptance/evaluation-report.json \
  evaluate --input data/acceptance/evaluation-input.json
```

Input includes `examples`, `grades`, `actionable`, optional `k`, optional
`temporal_policy`, and optional `ranking_comparison`. The CLI binds comparison
items to the independent-human test examples. Omitting temporal policy explicitly
reports temporal validation as false. See the typed models/tests for full input
shapes. These tools neither generate gold data nor execute a Laya adapter.

Useful-business yield needs independently inspected current identities, service
evidence, counterevidence, and distinct daily deliveries. Purchase calibration
needs matured/censored real outreach and payment outcomes under a declared offer
and policy. Saved-read latency, imports, and model confidence cannot substitute
for those results. Measured results and the repeat protocol are in [benchmark.md](../benchmark.md).
