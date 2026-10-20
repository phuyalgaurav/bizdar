# Person B: K2 evidence scoring and provisional ranking

**20 October 2026.** This is an executable Person B integration slice with follow-up runtime and evaluation work. The selected K2 checkpoint now runs locally, can serve typed decisions to Person A, and can consume automatically enqueued score jobs. It is not a completed discovery product, a validated purchase model, or proof of superiority over Laya.

## Implemented interfaces

| Area | Implementation | Behavior |
|---|---|---|
| Pinned model installation | `models/install.py`; `config/models/k2-runtime-manifest.json` | Explicit download and SHA-256/size verification of the twelve runtime files at the selected revision; model files remain ignored |
| Actual decision runtime | `models/k2.py`, `decisions.py` | Publisher encoder, custom backbone, pointer head and released temperature; FP32 CPU/MPS/CUDA selection; unrounded distributions/scaled logits; one active inference; no generation, automatic model replacement, silent state truncation or dropped questions |
| Private typed/schema API | `models/server.py`, `client.py`, `schema.py` | `/health`, `/v1/systemone`, `/v1/schema-decisions`; local origin/client; bounded bodies/questions/options; overload/context errors; option-constrained schema choices and raw traces |
| Artifact interpretation | `evidence/extract.py`, `packets.py`, `html_structure.py`, `pdf_worker.py` | Checksum-checked HTML/text/PDF, exact text deduplication and replayable source spans, capture/ownership manifests, bounded static HTML diagnostics, freshness and explicit incomplete coverage |
| Service assessment | `features/assess.py` | Four initial services, evidence/severity/intent decisions, retained raw inference, unknown/error states, provisional-only predictions and null purchase probabilities |
| Automated job handoff | New `intelligence/score-job-input.v1.json`; `features/worker.py` | A enqueues a content-addressed `score` payload; B claims it, verifies current source/business lineage and suppression, renews its lease, interprets captures and finishes with an immutable assessment artifact |
| Provisional ranking | `ranking/provisional.py`, `validation.py` | Separate Need/Sales ordering, current supplied eligibility gates, one primary per account/business, deterministic positions and honest ties, batch reference/version/cutoff validation |
| Evaluation primitives | `evaluation/metrics.py`, `temporal.py`, `comparison.py` | Wilson intervals, labeled top-k denominators/NDCG, grouped/temporal audits, paired accuracy and fixed-pool ranking differences with whole-group bootstrap and test-corpus binding; no automatic promotion |

Paths in the table are relative to `python/bizdar/` unless stated otherwise. Existing eleven wire contracts and all four applied migration files remain unchanged. The twelfth contract is additive, and the existing Go embedding/checker can validate it for A's producer.

## Local K2 verification

The actual pinned weights/code ran on the existing Apple M4 Pro / 24 GB development Mac using **MPS FP32**. CPU/MPS agreement, repeated decisions, question isolation, typed heads and raw-probability preservation were exercised. The committed [runtime smoke report](../evaluation/reports/k2-mps-runtime-smoke-2026-10-20.json) records exact package versions, source/fixture hashes, device, timings, memory and outputs.

The unused language-generation head is released before moving the model to the execution device. The original checkpoint stays intact on disk; the publisher's decision path uses only the backbone and pointer head. This avoids moving roughly 99 million unused parameters to MPS/CUDA and is covered by the same actual-head/parity checks. It is not quantization or a substitute model.

That report has **four synthetic timed requests**, three expected choice labels, and a CPU/MPS parity check on the first case. Its p50/p95 are small smoke-sample statistics, not production latency estimates. Synthetic examples are not an independent Bizdar accuracy corpus. `domain_accuracy_validated` and `laya_superiority_validated` remain false.

An actual loopback HTTP server/client round trip was separately executed with real K2, including rejection of a foreign browser Origin and an oversized body; the temporary server was stopped afterward. Model installation was exercised over HTTPS on a pinned small runtime file, followed by verification of the complete downloaded checkpoint. No paid provider was used.

The publisher's custom code emits model-type/docstring diagnostics with the locked Transformers version. Those are retained in diagnostics rather than hidden; weights and the decision head loaded and the executed checks passed. The CLI redirects loading diagnostics to stderr so stdout can remain JSON. CUDA and Linux execution were not tested in this slice. Deployment hardware is still a separate choice.

Initial slice verification: **84 Python nonintegration tests** (including 34 intelligence boundary tests and the expanded contract fixtures), **40 real PostgreSQL/interoperability tests**, **five actual K2 model tests**, Go vet/tests/race checks, Python/Go validation of 27 common fixtures, and unchanged-file checks for the original eleven schemas/four migrations. Database score-worker tests use an explicit scripted model double; actual K2 execution is verified separately. Neither test category is presented as an independent business-quality audit.

The subsequent replay/schema/temporal changes add **44 regression cases**. Follow-up verification passed **128 Python nonintegration tests, 40 disposable PostgreSQL tests, five actual pinned K2 tests, Go vet/tests, 27 shared contract fixtures, package build and lockfile checks**. The [follow-up verification record](../evaluation/reports/person-b-replay-schema-temporal-verification-2026-10-20.json) identifies the tested source commit and component hashes. No shared wire schema or applied migration changed. Independent domain accuracy, Laya superiority, full autonomous discovery and commercial lift remain unverified.

The scheduling/ranking follow-up adds **48 boundary/unit cases and one actual-model route case**. That follow-up verified **176 Python nonintegration tests, 40 disposable PostgreSQL tests and six actual pinned K2 tests**, plus Go vet/tests, common fixtures and package/lock checks. An additional [real loopback HTTP smoke](../evaluation/reports/k2-mixed-http-smoke-2026-10-20.json) passed eight concurrent synthetic requests/twelve model calls and graceful shutdown. The [scheduling/ranking verification record](../evaluation/reports/person-b-scheduling-ranking-verification-2026-10-20.json) records tested revisions, hashes and limitations. No new software/API dependency, shared wire schema or applied migration was introduced.

The capture-evidence follow-up adds **26 boundary/unit cases, one ordinary PostgreSQL case, one actual-model HTML case and one opt-in actual-model PostgreSQL case**. Latest verification passes **202 Python nonintegration tests, seven additional actual pinned K2 tests and 42 PostgreSQL tests**, the latter explicitly including one actual K2 queue-to-artifact-to-rank flow. The default PostgreSQL command skips that one model case unless `BIZDAR_MODEL_DIR` is set. The [capture verification record](../evaluation/reports/person-b-capture-evidence-verification-2026-10-20.json) and [actual queued-model record](../evaluation/reports/score-worker-real-k2-2026-10-20.json) retain revisions, hashes, traces and limits. The raw/result hashes, spans, HTML facts and rank references were also replayed after execution. Shared schemas, migrations, Go runtime and dependencies remain unchanged.

Primary references: [pinned publisher decision model](https://huggingface.co/IFM/K2-Type-0.9B/blob/0648c43e30d20d85b621e3604c397f8af4d5b1de/jev/model.py), [encoder/isolation mask](https://huggingface.co/IFM/K2-Type-0.9B/blob/0648c43e30d20d85b621e3604c397f8af4d5b1de/jev/encode.py), [stock serving path](https://huggingface.co/IFM/K2-Type-0.9B/blob/0648c43e30d20d85b621e3604c397f8af4d5b1de/jev/serve.py), and [model card/license declaration](https://huggingface.co/IFM/K2-Type-0.9B). Downloaded upstream source retains its original notices; the manifest records every runtime file's checksum.

## Run it

Dependencies are an optional extra so A/C do not need to load Torch to use the common contracts or queue. The explicit install needs about 2.2 GB of checkpoint files plus the local Python environment and runtime memory. No command downloads model files merely by importing the package or starting a worker.

```sh
uv sync --locked --extra intelligence
uv run --extra intelligence bizdar-intelligence model-install
uv run --extra intelligence bizdar-intelligence model-verify

# Foreground, loopback only; one resident model, one active inference.
uv run --extra intelligence bizdar-intelligence serve --device mps

# In another terminal; DSN stays in the ignored process environment.
# Normal inputs come automatically from A's discovery/capture jobs.
uv run --extra intelligence bizdar-intelligence work --artifact-directory data/artifacts

# One iteration is available for integration/supervisor checks.
uv run --extra intelligence bizdar-intelligence work --artifact-directory data/artifacts --once

make check
make check-intelligence
make test-model
make test-integration
make test-race
```

The worker uses `BIZDAR_DATABASE_URL`, `BIZDAR_CONFIG` when provided, and the fixed local model origin in runtime configuration. `--device cpu` is an explicit alternative for the same pinned checkpoint. No GLiNER/Laya runtime fallback exists. `decide`, `analyze`, `rank`, `evaluate`, and `benchmark` commands support bounded local verification/replay; they are not dataset-import prerequisites for the product.

Start with one score consumer and one resident model service. The [inference scheduler](../models/inference-scheduling.md) now provides bounded class queues and alternating schema/service turns on one inference thread. Schema requests yield between columns. Queue/response deadlines return retryable backpressure; running native inference cannot be preempted and retains its slot. A/C should avoid creating many competing model workers; representative deployment load/resource tests remain required.

To recreate the hardware report:

```sh
uv run --extra intelligence bizdar-intelligence \
  --output data/acceptance/k2-runtime-smoke.json benchmark --device mps
```

## A → B score job contract

1. A publishes capture bytes with the common `ArtifactStore` and records valid business/identity/source lineage. It does not treat search snippets as verified business findings.
2. A writes a `ScoreJobInput` JSON object containing the version, `BusinessEvidence`, `source_id`, `opportunity_id`, one supported service, explicit language and cutoff. At most eight capture artifacts fit this initial handoff. The corresponding source must link to the business through `source_records`/`source_releases` and remain allowed/unexpired in `source_registry`.
3. A validates `intelligence/score-job-input.v1.json`, stores the JSON as a content-addressed artifact, and enqueues the existing `JobEnvelope` with `job_type="score"`, `entity_id=business.business_id`, that payload reference and the shared snapshot/recipe fingerprint. A's processing recipe must include these policy/model/feature revisions.
4. B claims only score jobs, checks source admission and current business/account/official-domain suppression, reads bounded verified bytes, and renews its lease on a separate database connection. Model outage/invalid output retries with bounded scheduling; deterministic invalid inputs fail permanently. Unsupported/incomplete evidence can complete as an honest unknown. A model context overflow produces an unknown requiring smaller evidence packets, rather than replaying the same oversized context as a transient outage.
5. B rechecks admission/suppression after inference and finishes with `result_ref=urn:sha256:<assessment hash>`. The stored `ServiceAssessment` includes the packet, raw decision, policy, feature hash and existing `ServicePrediction` wire message. Unknown assessments contain no severity or purchase probability.

B's queue completion is lease-fenced; it does not write opportunity/prediction/ranking domain tables. C must validate the result and apply current domain/eligibility gates in its transactional publication path. Pre/post worker checks are not an atomic permission transaction and do not replace the final current-context export/action check. A suppression arriving between checks cannot be treated as authorization merely because an assessment artifact exists. Orphaned result blobs remain C's retention/recovery responsibility.

Storage read/write `OSError` failures reschedule score jobs with bounded exponential backoff and the queue's maximum-attempt limit, just as model outages do. Missing artifacts also receive bounded retries; checksum/size/schema failures and source/suppression rejection remain permanent input failures. No storage failure produces a successful result reference. Retried work reruns current eligibility checks and inference; it does not reuse a partially published decision. Failure transitions retain the queue's lease-token fence.

## Evidence and decision policy

The current scorer supports English-tagged packets and four services: website creation, website repair, local search, and digital marketing. A supplied language tag is not automatic language detection or validation of every international market. Independent country/language/service audits are still required.

HTML scripts/styles and other executable/nonvisible containers are removed. Evidence cites literal spans in **normalized text**, with the normalized-text hash and original capture hash; offsets are not misrepresented as HTML byte offsets. The original bytes and pinned extraction version allow replay. Source/capture timestamps after the cutoff are rejected. The initial freshness window is 30 days and is recorded in the packet; this is a policy default, not proof that a business statement is current. A capture date does not replace an event date.

HTML/text inputs are limited to 2 MiB and PDF to 8 MiB. PDF parsing runs in a child process with a five-second CPU limit, ten-second parent deadline, at most twenty extracted pages and a 100,000-character text ceiling. Linux additionally gets a hard 1 GiB address-space cap. macOS cannot use that small address-space limit because of its shared mappings, so the parent monitors a 1 GiB RSS threshold every 50 ms. The RSS watchdog can overshoot between polls; this is not an OS sandbox or a proof of a strict peak-memory ceiling. The worker never renders pages, executes PDF scripts, or fetches URLs. Browser capture/measurement integration remains unfinished.

The worker now produces [static HTML measurements](../evidence/static-html-measurements.md) alongside normalized text using one parse per capture. These versioned diagnostics retain artifact provenance, parser/runtime, bounded title/lang metadata and source-element counts. They are not rendered/transport/usability findings and do not enter the current model/ranking feature hash. Plain text/PDF has unavailable HTML diagnostics, rather than default zero counts. Present diagnostic bundles must exactly match the packet's HTML capture manifest and can be replayed from the raw bytes.

Packets contain at most eight literal observations and 2,400 quote characters by default. Omitted/unprocessed/stale/truncated material is explicit; incomplete packets do not silently produce a supported score. This conservative first version can abstain on long pages/sites and needs A/B refinement into complete claim-specific packets for broader coverage.

Packet policy `evidence-packet-v3` retains v2's canonical source ordering and adds an eight-capture manifest, exact-quote deduplication across captures, bounded repeat-source references and literal span replay. Repeated paragraphs can fit without using multiple evidence positions; distinct or contradictory text is preserved. Capture identity/hash/URL/time and first-party flags must agree with the manifest. Duplicate capture IDs, conflicting normalized extractions and unsupported versions are rejected. Stale, truncated or omitted distinct material still makes coverage incomplete. The [capture provenance guide](../evidence/capture-provenance-and-deduplication.md) documents limits, old-hash compatibility and A's processing-recipe refresh requirement. Source copies do not establish independent corroboration or resolve claim contradictions.

The inference budget is 2,048 tokens, with half reserved for state by the released encoder. Oversized state, overlong options or questions that would be dropped produce explicit errors. The service bounds request bodies to 64 KiB, generic questions to eight, options to sixteen, and schema HTTP requests to eight columns. Bounded concurrency and busy errors provide backpressure; C still owns process-level resource limits and supervision.

A can use `LocalDecisionClient.decide_schema(request)` for the private schema endpoint. Both producer and client run `validate_schema_result(request, result)`: exact request/schema identity, pinned revision/policy, complete ordered columns, supplied mapping choices, literal source-column references, raw option/revision consistency, and the abstention rule must agree. Unsupported/error outcomes cannot publish partial mappings. C should run the same validator before applying saved results. These checks detect inconsistent handoffs; semantic mapping accuracy still requires independent labels.

The initial service policy requires raw selected-option probability at least 0.70 and top-two margin at least 0.15 for evidence sufficiency, severity and supporting-observation choice. Intent also needs sufficient confidence and first-party observations. These are **provisional abstention settings**, not calibrated accuracy guarantees or purchase probabilities. Raw decisions are retained for evaluating/revising the policy. Clarified severity descriptions distinguish minor cosmetics, usable-but-impaired paths, a failed major path with alternatives, and a completely unusable site/process. Ambiguous examples remain unknown; thresholds were not lowered to force ranked leads.

## Ranking and publication semantics

- **Need:** provisional severity descending, supporting-evidence freshness descending, lower missing-research burden, stable business ID and opportunity identity.
- **Sales:** only supplied contact-eligible, research-allowed, unsuppressed candidates; intent tier before severity, then freshness/research/identity. Negative intent and no-supported-gap/no-buying-intent cases are excluded. These flags are inputs from the current policy layer, not permissions established by a model.
- Both views select one primary opportunity per business/account. The input must already contain only one current prediction per opportunity and consistent account scope. Conflicting identities/versions/references, stale support at the rank cutoff, duplicate IDs and non-finite distributions are rejected or explicitly excluded.
- Positions are contiguous and unique; equal evidence remains tied in metadata. IDs only finish deterministic ordering. No random decimal adjustments, fabricated conversion probabilities, or arbitrary equal 30-point weights exist.
- `validate_rank_snapshot` checks existing frozen messages plus cross-row references, cutoffs, opportunity ownership, model revision and maturity. C must still enforce transactional publication and persisted uniqueness. Published saved ranks should be paginated, not recomputed by the UI.

Fresh captures and supported observations can yield a provisional hypothesis; they do not establish willingness or budget. This implementation produces no validated need distribution, learned cash priority, or 90-day purchase model.

## Remaining Person B acceptance work

The [20 October bug audit](person-b-bug-audit.md) fixes complete-evidence replay, malformed saved metadata, storage retries and inline HTML context. Latest checks pass **219 Python nonintegration tests, seven actual K2 tests and 46 PostgreSQL tests**, including the explicitly enabled actual-model worker flow. Its [source-bound verification record](../evaluation/reports/person-b-bugfix-verification-2026-10-20.json) supersedes earlier test counts without replacing historical evidence records. Existing v2/v3 hashes remain reproducible; refreshed text records use `normalized-text-v2`.

| Gate | Current evidence | Still required |
|---|---|---|
| B1 runtime | Pinned actual MPS execution, one-case CPU parity, typed heads/isolation/repetition, loopback HTTP, bounded alternating inference queues and concurrent actual-model ASGI test | Chosen deployment host, representative external workload/resource tests and broader hardware/precision parity |
| B2 evidence | Bounded offline parsers, capture/ownership manifests, exact-repeat compression with span replay, static source-HTML diagnostics, freshness/coverage/unknown handling | Browser/rendering and HTTP/TLS/path measurements through A's egress, richer contradiction/claim-specific refinement and independent claim audits |
| B3 adapters | Executable schema and service adapters; synthetic URL/count cases | Held-out publisher/service/language validation, option-order/paraphrase robustness and calibrated abstention/coverage |
| B4/B5 ranking | Provisional ordering, unique/account-aware selection, semantic batch checks, lease-fenced result artifacts and an actual K2 synthetic PostgreSQL score-to-rank check | C's domain persistence/atomic publication, correction invalidation, actual acquisition-to-shortlist run and independently audited top-k utility |
| B6 evaluation | Metric, grouped/temporal audits, paired accuracy and paired NDCG/actionability report with test-corpus binding | Independent labels, actually locked temporal/grouped corpus, full per-slice evaluation and a correctly configured paired Laya baseline; ranking comparisons still require saved fair baseline outputs and do not establish commercial superiority |
| Learned economics | Purchase values remain null; no fabricated outcomes | C's real outcome/cost ledger, matured windows, censoring/selection controls, calibration and prospective contribution evaluation |

The [three-person completion checklist](three-person-completion-checklist.md) remains the full acceptance contract. Person B is **started with an executable integration slice**, not declared complete. No autonomous businesses were discovered, no independent quality target was certified, and nobody was contacted by these tests.

The [temporal split audit](../evaluation/temporal-split-audit.md) documents the executable freeze/window/availability checks and CLI input. Missing temporal policy is explicitly reported as unaudited; a passing audit checks supplied metadata and does not substitute for retained immutable snapshots or independently collected gold labels.

The [paired ranking evaluator](../evaluation/paired-ranking-comparison.md) documents fixed-pool comparisons, corpus binding, cluster assumptions, missing-label handling and research limitations. It is an evaluation path for future actual baseline outputs, not a completed K2/Laya result.
