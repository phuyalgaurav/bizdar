# Operations, resource budgets, and $0 deployment

## Cost contract

The baseline requires **$0 in software licenses, paid data APIs, hosted model inference, and cloud subscriptions**. Run on an existing machine using existing internet and storage. Power, equipment wear, backups, operator work, payment processing, and delivery expenses are real costs. Hardware remains undecided; if no adequate existing machine is available, full operation cannot truthfully be promised at $0 total spend.

Free software and free public endpoints do not mean unlimited capacity. Prefer local execution and downloadable open datasets over quota-dependent APIs. Never attach a billing account, rent a GPU, buy proxies, or silently switch to paid inference when the budget is exhausted.

## Required and optional components

| Component | Baseline | Spending / license position |
|---|---|---|
| Database | Native PostgreSQL | No hosted account; PostgreSQL license |
| Web search | Private self-hosted SearXNG; Valkey if limiter enabled | Existing host, AGPL source/notices; no paid engine/API/proxy dependency; upstream access is not unlimited |
| Go fetch/scheduling | Go + pgx + necessary parsers | Open-source dependencies; pin and record each license |
| Python pipeline/API | Python, FastAPI, Pydantic, scikit-learn, CatBoost | Local execution; no SaaS requirement |
| Source discovery | Go catalog adapters, STAC/CKAN/DCAT metadata, local query planning | Public compatible sources and local execution; no paid search API |
| Dataset processing | Python/DuckDB, automatic schema validation and regional extracts | No Athena/BigQuery billable query backend |
| Selected model | K2-Type local typed decision runtime | Published Apache-2.0 declaration; hardware/adapter parity required; no automatic model substitution |
| Comparison models | Offline GLiNER/Laya evaluations | Evaluation dependencies only; not ordinary runtime fallbacks |
| Browser | Local Chromium through Playwright | Restrict pages and process count |
| Optional audit | Local Lighthouse | Node runtime dependency; no paid PageSpeed provider required |
| Artifact storage | Local directories | Existing disk; bounded retention |
| Monitoring | Structured logs, database views, optional Prometheus | No hosted telemetry dependency |
| Operator access | Loopback UI; SSH tunnel if needed | No public domain, public hosting, or managed authentication required |
| Backups | Encrypted copies on existing separate storage | $0 additional spend only if suitable storage already exists |

Verify exact dependency licenses and transitive notices at lockfile creation. Permissive model weights, application-library licenses, and source-data licenses are separate checks. Optional open-source containers can aid reproducibility, but native deployment avoids making Docker Desktop a required commercial dependency.

## Hardware profiles to benchmark

| Existing resources | Proposed operating mode | Unverified part |
|---|---|---|
| 8–16 GB RAM CPU machine | Bootstrap acquisition and K2 compatibility profiling | K2 device support, latency/memory, SearXNG overhead, and practical capacity are unverified |
| Apple Silicon with about 24 GB unified memory | Local development, search/crawl, K2 CPU/MPS adaptation work | K2 stock CUDA server does not establish this path; adaptation/parity required |
| Existing CUDA host with adequate memory | K2 native-path evaluation, bounded batches | Actual VRAM requirement and supported hardware/runtime combination |

Do not buy hardware from model parameter count alone. The model's weights are only one part of memory demand. Profile input lengths, masks, batching, browser processes, database cache, and OS pressure. Keep the generative labeling helper unloaded during ordinary scoring unless sufficient memory is demonstrated.

## Initial operating limits

These are configurable safeguards and experiment settings, not measured capacity:

- Selected `deep` profile starts at eight concurrent outbound requests and adapts toward 32 across independent hosts after profiling. Unfamiliar business hosts retain one active request and at least two seconds between starts; stricter source limits prevail.
- Browser concurrency starts at one and may reach two after profiling; prioritize material unresolved evidence instead of rendering every page.
- One resident K2 process; test batch sizes 1/4/8 and separate source-decision/business-evidence queues before choosing defaults.
- Total application database pool cap 12 connections, plus administrative headroom.
- Pause imports below 20% free disk or 10 GB free, whichever threshold is reached first.
- Reduce concurrency on sustained memory pressure; stop new expensive work before swapping heavily or OOM.
- Deep ceilings: 50,000 outbound requests/8 GiB transfer per day, with sublimits of 20,000 business HTML responses, 1,000 catalog responses, and 500 SearXNG query-page calls. Search starts at 100 query-page calls during commissioning. Count upstream engine fan-out, retries, APIs, robots, range reads, and browser assets. Enforce caps during streaming and reconcile reserved versus used allowance.
- Evidence-artifact cap is 20 GiB for bootstrap and up to 40 GiB for deep mode only when existing disk permits; pause and report pressure rather than silently deleting audit evidence.
- Bound all queues and job deadlines. Backpressure slows acquisition when scoring or useful lead inventory is saturated; a human review backlog must not disable all discovery/refresh.

The [search and deep-crawl plan](../data-acquisition/search-and-deep-crawl-plan.md) owns canonical bootstrap/deep resource profiles, progressive domain depth, SearXNG fan-out accounting, and concurrency escalation. The [autonomous discovery specification](../data-acquisition/autonomous-source-discovery.md) owns preview, exploration, and refresh policies inside those limits. Reserve capacity for freshness, persist frontiers, and resume without dataset inputs. Dataset reads have explicit byte, memory, and wall-time budgets; no worker or service bypasses acquisition accounting. Unverified engine request counts must be labeled conservatively reserved, not exactly metered.

Sizing illustration: 10,000 businesses × 20 saved pages × 150 KB compressed/page is about 30 GB of page data alone; 50 pages each would be about 75 GB, before indexes, screenshots, retries, and history. Deep coverage therefore needs selective retention, shared artifacts, and real disk measurements; the profile's artifact cap must stop capture before storage is exhausted. Retention rules live in the governance plan.

## Installation plan

1. Identify the existing host and resource limits; verify required network destinations and storage.
2. Select supported stable runtimes compatible with the exact model code. Create a Python lockfile and Go module checksums; preserve model revision/tokenizer/config hashes.
3. Install PostgreSQL locally, create separate migration/application/read-only roles, and apply reviewed migrations.
4. Create restricted evidence/model/backup directories. Keep credentials and contact-bearing data out of source control.
5. Download only the selected model artifacts from pinned revisions. Review custom code; no arbitrary model repository code executes during a production refresh.
6. Install the pinned private SearXNG instance, enable JSON results, configure permitted no-cost engines and bounded outbound behavior, and include Valkey if the limiter is enabled. Validate API responses, partial failures, and upstream accounting before the full search budget is available.
7. Validate bundled catalog entrypoints and automatic policy/mapping rules. Run a local discovery-graph fixture and model parity/smoke checks, then bootstrap a permitted live sample from an empty business database without dataset inputs.
8. Establish backups and restore proof before widening automatic acquisition.
9. Supervise processes with the host's native service manager. Use explicit shutdown/drain behavior and resumable jobs.

The initial implementation installed project-local developer dependencies and ran a disposable PostgreSQL 18.3 test instance. No persistent database/search deployment or K2 model download/execution has been performed. Runtime configuration checks do not prove service availability; see the [foundation status](../implementation/shared-foundation-status.md).

## Security boundaries

Treat fetched pages as hostile data. The inference worker has no outbound network or tool-execution privileges. A webpage instruction cannot modify labels, grant permissions, change scores, or execute a shell command.

The fetcher must reject loopback, private, link-local, reserved, and metadata addresses, including after DNS resolution and redirects. Restrict protocols to HTTP(S), validate resolved addresses at connection time, and defend against DNS rebinding. Browser subresources need equivalent network isolation. Do not load arbitrary `file://` paths or follow local-network redirects.

Configured private SearXNG/K2 endpoints are reachable only through a dedicated trusted-service client; fetched URLs cannot select arbitrary local addresses or redirect into those endpoints. Search responses/snippets are untrusted data. SearXNG's incoming limiter is not a substitute for upstream engine backoff and egress budgets.

Enforce decompressed size limits, redirect limits, content-type limits, timeouts, and parser limits. Escape source text in the UI and treat CSV exports as potential spreadsheet-formula inputs. Restrict API access, protect state-changing forms against CSRF, and rate-limit local authenticated endpoints. Keep database/model services off public interfaces.

## Observability

Log job/campaign/business IDs, durations, byte counts, model revision, input token counts, result status, and structured error class. Avoid full contacts or page bodies in routine logs. Monitor queue age, retry rate, 429/403 rates, evidence freshness, unknown-state counts, constant-score rates, disk, process memory, and database query latency.

Discovery monitoring adds mission/run/catalog IDs, newly found catalogs/datasets, admitted versus rejected samples, mapping drift, duplicate distributions, usable entity yield, time to first shortlist, pending/censored rewards, frontier size, and remaining budgets. Report a coverage shortfall when all permitted routes are exhausted; keep bounded scheduled rechecks. A catalog response count is not a count of usable businesses.

Initial internal targets: shortlist API p95 under 500 ms at 10,000 candidates, refresh of a day's selected leads within an overnight window, and 24-hour recovery point / 4-hour recovery time. These are targets to test on selected hardware; no uptime SLA or measured throughput is claimed.

## Recovery runbooks

| Incident | Response | Recovery evidence |
|---|---|---|
| Worker crash | Expire/reclaim lease, resume idempotently | No duplicate canonical results; stale completion rejected |
| Source block or schema change | Pause affected source/release; resample safe schema changes; try another distribution/provider or market cell | Existing facts retain age; other permitted acquisition continues; unknowns do not become needs |
| Dead catalog root or pagination loop | Isolate root/cursor, cap retries, continue independent roots and discovered catalogs | No user dataset replacement required; health and coverage shortfall visible |
| SearXNG/engine failure | Inspect JSON/config and engine health, respect suspension, use cached results/direct catalogs, retry later within budget | No missing-website claim from an empty search; no paid fallback or block evasion |
| K2 unavailable | Keep validated deterministic acquisition running; defer model-dependent work and repair the selected runtime | No substituted model, fabricated scores, or unbounded pending queue |
| Model regression/constant output | Stop new score publication; roll back model pointer | Prior rank snapshot remains available with stale-status labeling |
| Disk pressure | Stop imports/binary capture, apply approved retention | No dangling artifact pointers; free space recovered |
| Database failure | Restore into a separate instance and verify before switching | Counts, checksums, recent outcomes, suppressions, and files reconcile |
| Wrong identity merge | Reverse links, invalidate affected features/scores | Corrected account/branch evidence and audit trail |
| Suppression failure | Stop affected exports/actions, apply suppression immediately | Old snapshots cannot re-enable the contact |

Back up PostgreSQL and the corresponding evidence manifest daily to encrypted separate existing storage. Retain multiple generations and perform a monthly restore drill. If only the same physical disk is available, label the backup as unable to cover disk loss and keep the deployment at pilot reliability. Reapply deletion/suppression records after any restoration.
