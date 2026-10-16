# Operations, resource budgets, and $0 deployment

## Cost contract

The baseline requires **$0 in software licenses, paid data APIs, hosted model inference, and cloud subscriptions**. Run on an existing machine using existing internet and storage. Power, equipment wear, backups, operator work, payment processing, and delivery expenses are real costs. Hardware remains undecided; if no adequate existing machine is available, full operation cannot truthfully be promised at $0 total spend.

Free software and free public endpoints do not mean unlimited capacity. Prefer local execution and downloadable open datasets over quota-dependent APIs. Never attach a billing account, rent a GPU, buy proxies, or silently switch to paid inference when the budget is exhausted.

## Required and optional components

| Component | Baseline | Spending / license position |
|---|---|---|
| Database | Native PostgreSQL | No hosted account; PostgreSQL license |
| Go fetch/scheduling | Go + pgx + necessary parsers | Open-source dependencies; pin and record each license |
| Python pipeline/API | Python, FastAPI, Pydantic, scikit-learn, CatBoost | Local execution; no SaaS requirement |
| Source discovery | Go catalog adapters, STAC/CKAN/DCAT metadata, local query planning | Public compatible sources and local execution; no paid search API |
| Dataset processing | Python/DuckDB, automatic schema validation and regional extracts | No Athena/BigQuery billable query backend |
| Primary candidate | K2-Type local decision runtime | Published Apache-2.0 declaration; usable hardware required |
| Alternate decision models | GLiNER2.5 family | Published Apache-2.0 declarations; validate supported local execution |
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
| 8–16 GB RAM CPU machine | Small regional imports, serial browser work, lightweight decision baseline | Actual model latency, memory, and practical daily capacity |
| Apple Silicon with about 24 GB unified memory | Local development, bounded crawler, tested CPU/MPS-compatible models | K2 stock server does not support this path; adaptation/parity required |
| Existing CUDA host with adequate memory | K2 native-path evaluation, bounded batches | Actual VRAM requirement and supported hardware/runtime combination |

Do not buy hardware from model parameter count alone. The model's weights are only one part of memory demand. Profile input lengths, masks, batching, browser processes, database cache, and OS pressure. Keep the generative labeling helper unloaded during ordinary scoring unless sufficient memory is demonstrated.

## Initial operating limits

These are configurable safeguards and experiment settings, not measured capacity:

- Global HTTP concurrency 8; one active request per host; stricter source limits prevail.
- Browser concurrency 1; browser rendering at most 10% of an initial batch until profiling justifies more.
- One inference process with one resident candidate; batch sizes 1/4/8 tested before choosing a default.
- Total application database pool cap 12 connections, plus administrative headroom.
- Pause imports below 20% free disk or 10 GB free, whichever threshold is reached first.
- Reduce concurrency on sustained memory pressure; stop new expensive work before swapping heavily or OOM.
- Shared acquisition cap 10,000 outbound requests and 2 GiB transfer/day, counting retries, APIs, robots, range requests, and browser subresources. Business HTML is further limited to 5,000 pages/day; catalog discovery to 500 responses/day. Enforce limits during streaming and reconcile reserved versus used allowance.
- Evidence-artifact cap 20 GB; pause acquisition and report capacity pressure rather than silently deleting audit evidence.
- Bound all queues and job deadlines. Backpressure slows acquisition when scoring or useful lead inventory is saturated; a human review backlog must not disable all discovery/refresh.

The [autonomous discovery specification](../data-acquisition/autonomous-source-discovery.md) owns preview, frontier, exploration, and refresh budgets. Reserve request capacity for exploration and freshness, persist pagination/frontier state, and resume in the next cycle without requesting dataset inputs. Dataset reads have explicit byte, memory, and wall-time budgets in addition to per-request timeouts. No response, decompression, archive, or browser request bypasses the shared ledger.

Sizing illustration: 10,000 businesses × 5 saved pages × 150 KB compressed/page is about 7.5 GB of page data alone, before indexes, screenshots, retries, and history. Measure a representative sample before extrapolating. Retention rules live in the governance plan.

## Installation plan

1. Identify the existing host and resource limits; verify required network destinations and storage.
2. Select supported stable runtimes compatible with the exact model code. Create a Python lockfile and Go module checksums; preserve model revision/tokenizer/config hashes.
3. Install PostgreSQL locally, create separate migration/application/read-only roles, and apply reviewed migrations.
4. Create restricted evidence/model/backup directories. Keep credentials and contact-bearing data out of source control.
5. Download only the selected model artifacts from pinned revisions. Review custom code; no arbitrary model repository code executes during a production refresh.
6. Validate bundled catalog entrypoints and automatic policy/mapping rules. Run a local discovery-graph fixture and model parity/smoke checks, then bootstrap a permitted live sample from an empty business database without dataset inputs.
7. Establish backups and restore proof before widening automatic acquisition.
8. Supervise processes with the host's native service manager. Use explicit shutdown/drain behavior and resumable jobs.

No installation, model download, database provisioning, or deployment was performed during this planning task.

## Security boundaries

Treat fetched pages as hostile data. The inference worker has no outbound network or tool-execution privileges. A webpage instruction cannot modify labels, grant permissions, change scores, or execute a shell command.

The fetcher must reject loopback, private, link-local, reserved, and metadata addresses, including after DNS resolution and redirects. Restrict protocols to HTTP(S), validate resolved addresses at connection time, and defend against DNS rebinding. Browser subresources need equivalent network isolation. Do not load arbitrary `file://` paths or follow local-network redirects.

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
| Model regression/constant output | Stop new score publication; roll back model pointer | Prior rank snapshot remains available with stale-status labeling |
| Disk pressure | Stop imports/binary capture, apply approved retention | No dangling artifact pointers; free space recovered |
| Database failure | Restore into a separate instance and verify before switching | Counts, checksums, recent outcomes, suppressions, and files reconcile |
| Wrong identity merge | Reverse links, invalidate affected features/scores | Corrected account/branch evidence and audit trail |
| Suppression failure | Stop affected exports/actions, apply suppression immediately | Old snapshots cannot re-enable the contact |

Back up PostgreSQL and the corresponding evidence manifest daily to encrypted separate existing storage. Retain multiple generations and perform a monthly restore drill. If only the same physical disk is available, label the backup as unable to cover disk loss and keep the deployment at pilot reliability. Reapply deletion/suppression records after any restoration.
