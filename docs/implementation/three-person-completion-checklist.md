# Three-person deliverables and completion checklist

**Acceptance plan updated: 20 October 2026.** This document turns the [ownership plan](three-person-delivery-plan.md) into assignable work and observable pass/fail gates. These are requirements to implement and verify, not claims that the product already passes them.

## What “complete” means

Use three separate completion states:

1. **First release engineering complete:** A, B, and C deliver the mandatory work below; the joint live/bootstrap, quality, recovery, and resource gates pass. This release produces evidence-backed **provisional** leads and supports a reviewed sales workflow.
2. **Model superiority demonstrated:** a locked, paired Bizdar evaluation supports the declared “better than Laya” claim for named tasks/languages. An inconclusive result does not satisfy that original requirement, even when the first release works.
3. **Revenue prioritization validated:** matured real outcomes support purchase probabilities and a prospective comparison supports useful collected contribution at comparable sales effort. Technical completion or a few payments do not establish this state.

Do not label the whole original specification complete while states 2 or 3 are unresolved. They require evaluation data and elapsed commercial time beyond building the first release. The technical team must deliver the instrumentation and reproducible evaluation path; it must not manufacture those results.

The checkout supplies contracts, four migrations, queue/ledger clients, renewable leases, fingerprint helpers, artifact storage, suppression primitives, and local checks. The second foundation change, [PR #2](https://github.com/phuyalgaurav/bizdar/pull/2), is merged. The [first Person B slice](person-b-intelligence-status.md) adds an actual local K2 runtime and a scoring/ranking integration path; its independent quality gates remain open. See the [foundation status](shared-foundation-status.md) and [runtime guide](shared-runtime-contracts.md).

The user removed mandatory PR approval on 20 October 2026. Zero approvals and no last-push approval are required; security checks and the other main protections remain. Cross-role review/reproduction is recommended for technical evidence, not an extra mandatory GitHub approval rule. Removing that rule does not waive the product/model acceptance gates below.

## Before independent implementation

- Assign actual names to A, B, and C. C coordinates interfaces and integration; this does not make C the author of A/B's domain logic.
- Select existing deployment hardware, operating system, available memory/disk, and backup destination. Verify the selected K2 path on that hardware early. Hardware feasibility remains unresolved until measured; no paid fallback or alternate runtime model is assumed.
- Freeze one versioned first-release mission: supported services/offers, countries/languages, source/contact rules, profile, budgets, and delivery capacity. International discovery selects markets automatically within this scope; users do not hunt datasets, map columns, or approve every acquired business.
- Use separate clones/worktrees, development databases, and mutable data directories. Start short feature branches from the agreed shared baseline. Merge compatible contracts/schema before dependent workers.
- Review missing domain contract fields with the steward before coding against them. Existing v1 schemas are strict; missing behavior is not permission to silently redefine a field. C allocates append-only migrations. A coordinates Go dependency changes; C coordinates the Python lock and common runtime/configuration changes.
- Record sample definitions, audit rules, benchmark splits, primary metrics, and performance workload before final evaluation. No target may be changed after seeing the test result merely to obtain a pass.

## Person A — Autonomous discovery, acquisition, and identity

**Goal:** Starting with an empty business database and shipped bootstrap configuration, discover usable sources and deliver identifiable businesses plus captured evidence without dataset-specific human input.

**Own:** `cmd/bizdar-crawl/`, `internal/fetch/`, `internal/catalogs/`, `internal/frontier/`, `python/bizdar/{discovery,mapping,ingest,identity}/`, acquisition configuration/tests. Consume the shared queue, ledger, fingerprint, and artifact clients; do not create replacement implementations.

| ID | Required deliverable | Verification required for completion |
|---|---|---|
| A1 | Automatic STAC/CKAN/DCAT catalog discovery, linked-catalog traversal, private SearXNG client/query generation, and automatic market-cell selection | A fresh run accepts no dataset file/URL/ID or mapping intervention. It finds an unspecified usable dataset from each of two independently operated publishers, and separately reaches an unseeded catalog by following recorded publisher links. All three connector families have parser/pagination/error coverage. Live search returns usable candidates; an HTTP 200/JSON response alone does not pass. |
| A2 | Source admission, row-granularity checks, bounded previews, declarative mappings, schema drift handling, resumable ingestion | A frozen benchmark covers at least 60 candidate datasets, six independent publishers, and three countries, with publisher/schema-family holdouts. Aggregates, irrelevant tables, unknown/denied rights, changed schemas, malformed archives, and misleading metadata receive traceable dispositions. Useful-dataset and mapping audit targets below pass without rejecting every useful source. |
| A3 | Canonical businesses/locations, provenance, branch/account relations, reversible matching and official-domain resolution | Every accepted record links to its source/release/mapping/raw snapshot. Replay preserves canonical identity and does not duplicate logical records. Tests cover duplicate releases, common names, unrelated firms on similar domains, legitimate branches, corporate shared sites, merge reversal, and changed identity. Official-domain precision meets the independent audit target. A failed search/block remains unresolved, never “no website.” |
| A4 | Shared HTTP/browser/search admission, host backoff, SSRF protection, bounded parsers and decompression | All actual outbound work participates in the same global and host limits, including redirects, retries, robots, browser assets, range reads, and SearXNG engine work. Concurrent/crashed workers cannot overspend. DNS resolution, connection/redirect changes, browser subresources, local metadata endpoints, and the trusted private-service exception have adversarial tests. Zero observed private-network or policy bypasses. |
| A5 | Progressive domain inspection, source/search caching, deduplicated frontier, trap handling | Verify 8 → 20 → 50 attempted HTML-fetch ceilings per verified domain/refresh across branches. Test pagination/sitemap/faceted loops, duplicate content, stale cache, unchanged pages, 429/Retry-After, partial engine failures, and resource pressure. Domain branching cannot reset the allowance. Adaptive/deep behavior is compared with the simple baseline under equal budgets; extra fetches alone do not establish improvement. |
| A6 | Durable scheduler/replay, refreshes, bounded queues, acquisition telemetry | Kill a worker during download and ingestion, restart it, and show continuation without duplicate canonical outcomes or stale-worker publication. A dead root/search outage cannot stop healthy direct catalogs. Model-dependent work stays pending/unknown during K2 outage; deterministic permitted work can continue within bounded queues. Save discovery events, cursor checkpoints, config hashes, exact or conservatively reserved costs, and stop reasons. |

**A's handoff:** validated source/record/business/evidence messages, verified identity states, captured artifact references, mission/discovery/crawl checkpoints, and a single egress-control interface B can use for rendering. Search snippets are candidates, not evidence of a business defect. A owns capture provenance and acquisition decisions; B owns interpretation.

**A is complete for the first release only when A1–A6 pass, A's independent audits pass, and C reproduces A's part of the joint run.** Adaptive scheduling may remain at the verified simple baseline when its claimed advantage is unsupported; an unmeasured adaptive policy cannot be promoted as an improvement.

## Person B — K2, evidence interpretation, ranking, and evaluation

**Goal:** Turn A's evidence into supported service opportunities and reproducible ranked shortlists, while retaining missingness, uncertainty, contradictions, and model maturity.

**Own:** `python/bizdar/{evidence,models,features,ranking,evaluation}/`, model/ranking configuration, labeling tools, intelligence contracts and tests. Browser evidence analysis is B's work; every browser request must use A's admission path. C owns common schema/runtime changes.

| ID | Required deliverable | Verification required for completion |
|---|---|---|
| B1 | Pinned `IFM/K2-Type-0.9B` typed decision adapter on selected existing hardware | Run the actual checkpoint/decision path, not a mock or text-generation replacement. Save code/model/tokenizer/runtime revisions, device/precision, input length/question count, output distributions, warm-up, p50/p95 latency, and peak memory. Verify choice-confidence semantics and raw versus rounded values. Any CPU/MPS/quantization adaptation needs declared parity/tolerance tests. No silent Laya/GLiNER substitution. A hardware failure leaves this gate open. |
| B2 | HTML/PDF/rendered-evidence interpretation, deterministic measurements, contradiction/freshness handling, compact evidence packets | Each published claim references the correct business, capture, time, and supporting observation/location in the artifact. Tests cover wrong identity, stale/duplicate evidence, contradictory statements, broken/blocked/missing pages, language limits, truncation, prompt injection, and adequate websites. Model failure cannot create a neutral-looking need score or a fabricated defect. Supported-claim precision meets the audit target. |
| B3 | Schema-decision service used by A and service-specific provisional need/intent decisions | Inputs/outputs validate against the coordinated contracts. Mapping results select only supplied valid fields/options; arbitrary model output cannot grant source rights or execute transformations. Service decisions include supported severity/fit/intent or explicit unknown. Malformed output, option-order changes, constant-output behavior, and unsupported language cases are tested and reported. |
| B4 | Versioned feature snapshots, Need and Sales priority logic, one primary campaign opportunity per business/account, immutable rank input/output | All relevant permitted evidence before the cutoff is considered through explicit features/missingness; no future sales events leak into a prediction. First-release purchase probabilities and forecast cash remain null/provisional. Ties remain honest. For a saved cohort of N selected entries, positions are exactly 1…N with no duplicate business/position and correctly linked opportunity/prediction. Identical retained features/predictions/config produce identical ordering; UI pagination cannot rerank it. |
| B5 | Batch semantics, fenced result publication, replay and invalidation | B validates distribution bounds/sums, finite numbers, reference consistency, cutoff/model versions, uniqueness, and completeness before asking C's persistence layer to publish atomically. Failure halfway through publication exposes no partial rank. Corrections from A/C invalidate affected features/predictions and generate a new run while retaining historical provenance. A lost lease cannot attach domain results as current. |
| B6 | Independent labels, quality/ranking report, reproducible comparison harness | Use the planned 200-business feasibility sample for rubric development, then an independent locked evaluation corpus. Initial planning allocation is 800 business-service examples: 400 train, 150 validation, 100 calibration, 150 test; expand when class/event counts are insufficient. Double-label at least 20%, keep related accounts/domains/evidence together, and preserve time separation. Report claim precision, unknown/abstention coverage, actionable precision@20, ordinal/F1 metrics, and NDCG@20/50 against simple baselines. Pilot quality targets below pass. |

**B's first-release handoff:** a working K2 decision endpoint/library for A, structured evidence findings, versioned features/predictions, rank snapshots and sort reasons for C, and evaluation artifacts. A raw K2 confidence is never a calibrated purchase probability.

**B is engineering complete for the first release only when B1–B6 pass and real acquired evidence reaches a reviewed provisional shortlist.** The original model-superiority requirement additionally needs the later paired Laya gate below. Validated purchase/cash ordering additionally needs matured outcome data and the commercial gate.

## Person C — Persistence, runtime, product workflow, and integration

**Goal:** Run the shared stack reliably, store A/B outputs without breaking their semantics, expose a usable evidence-to-sales workflow, and reproduce the combined acceptance run.

**Own:** `migrations/`, `python/bizdar/{platform,api}/`, `internal/platform/`, common contracts/export/embedding tools, workbench, shared configuration/packaging, service lifecycle, platform/integration tests, backups, and Python dependency lock. A/B write domain operations against the agreed schema; C coordinates migrations and result-transaction boundaries.

| ID | Required deliverable | Verification required for completion |
|---|---|---|
| C1 | Domain schema, roles, migrations, fenced writes, transactional rank publication | An empty database migrates successfully; upgrading the agreed prior version retains records and rejects edited history. Add the discovery/evidence/feature/prediction/rank/outcome/audit tables needed by A/B. Tests verify foreign/reference consistency, opportunity ownership, one current record where required, immutable snapshots, exact money/currency, duplicate prevention, crash rollback, and stale-lease rejection for domain writes. Runtime roles do not require superuser access. |
| C2 | Reproducible private PostgreSQL/SearXNG/K2 process lifecycle and secrets | Start the stack from documented steps on the selected hardware, validate real readiness, stop/restart cleanly, and inject local secrets without committing/logging them. K2 loading is B's implementation; SearXNG query/engine accounting is A's integration. JSON search works privately and engine failures are observable. Services do not become a public open search proxy or expose the database/model endpoint. No billable provider, trial credit, purchased proxy, or substitute runtime is required. |
| C3 | Task-first API/workbench for automatically discovered leads | Starting automatic discovery requires no dataset input or per-record approval. A real user can filter stored leads, compare service needs, open source evidence, inspect missing/contradictory facts, understand provisional sort reasons, and view stable rank pagination. Identity/claim corrections call A/B operations, retain audit history, and trigger the right invalidation. Test meaningful browser interactions and direct routes; screenshots/HTTP 200 alone do not pass. |
| C4 | Current eligibility, business/account/campaign/domain/contact suppression, reviewed export | A newly suppressed target is immediately excluded when old lists are exported or acted on; reimport, identity linking, branch expansion, cache use, and database restoration do not clear it. Recheck actual per-row domain/contact/campaign context at use time. Tests cover all scopes and unresolved policy/identity/language states. The model/UI cannot override a hard exclusion. Escape untrusted page content and prevent spreadsheet-formula execution in exports. |
| C5 | Offer/campaign workflow, append-only sales/cost events, corrections and refunds | A reviewed test record moves through researched → reviewed → attempted → outcome. Save offer/channel/campaign, event/effective time, evidence, currency, payment/refund amount, operator minutes, delivery commitments, and estimated versus actual cost. Repeated submissions are idempotent; corrections/reversals retain history. Quotes/deposits/collected cash/contribution remain distinguishable. The first release does not automatically contact anyone. |
| C6 | Monitoring, backpressure visibility, deployment/backup/restore/retention runbooks | Surface queue age, source/model/search failures, unsupported states, remaining budgets, evidence freshness, memory/disk, and stop reasons. Perform an actual restore of PostgreSQL plus the corresponding artifact manifest on fresh storage; verify hashes, referential counts, ranks, and current suppression/deletion replay. Test worker/process restart and disk exhaustion without losing committed records. Document artifact orphan cleanup and rollback. |
| C7 | Combined test/release harness and measured system report | Run shared checks plus A/B/C domain tests, controlled replay, bounded live bootstrap, independent audits, browser workflow, resource tests, and recovery drill on the release commit. Measure shortlist API p95 under 500 ms at 10,000 candidates, and demonstrate recovery-point/recovery-time targets of 24 hours/4 hours. Freeze and meet the cohort refresh deadline before the run; hardware-dependent memory/disk/concurrency ceilings must be declared. Unmet targets stay open, not silently waived. |

**C's handoff:** a documented runnable stack, migrations/API/workbench, deployment/health/restore evidence, eligibility/outcome operations, and one combined acceptance report with links to A/B evidence.

**C is complete for the first release only when C1–C7 pass and A/B can run their handlers through the common stack.** A backup on the same physical disk cannot prove disk-loss recovery; absent separate existing storage, reliability remains pilot-only and that deployment gate stays unresolved. A/B should review C's boundary changes when available; the repository does not require a GitHub approval.

## Handshakes that must have one owner

| Boundary | Producer / owner | Consumer | Consumer acceptance |
|---|---|---|---|
| Discovery/mapping decision request | A defines the source inputs; B implements the decision adapter | A | Invalid field choices fail closed; unknown returns to deterministic refinement/defer; no source permission is inferred from confidence |
| Business/evidence packet | A | B and C | IDs, identity status, capture/source lineage, hashes and timestamps validate; unresolved identity cannot masquerade as verified |
| Browser acquisition | A implements egress admission; B implements rendering/analysis | B | Every navigation, redirect, asset, and retry is governed/accounted; rendering cannot bypass host/global limits |
| Findings/features/predictions/ranks | B | C | Valid references, maturity, eligibility inputs, unique saved ranks, explanation/evidence, and atomic publication |
| Identity/claim correction | C exposes the action; A owns identity and B owns inference invalidation | A/B | Auditable reversible change, affected outputs refreshed, historical records retained |
| Suppression/current eligibility | C | A/B and every export/action | Current scope/context rechecked; stale lists and restores cannot authorize suppressed actions |
| Shared schema/runtime/locks | C coordinates; A supplies Go dependency requirements | Everyone | Compatible versioned PR reviewed before dependent writes; existing applied migrations remain unchanged |

These interfaces must be written down before each consumer builds against them. Reuse existing strict v1 contracts where sufficient; missing domain fields require an explicit coordinated revision. They are not fully implemented merely because the initial structural schemas exist.

## Quality targets and how to judge them

The numeric targets below come from the existing [evaluation plan](../evaluation/model-and-sales-evaluation.md) and [operations plan](../operations/deployment-and-cost-plan.md). They remain policy targets, not measured results. For these initial precision gates, compare the **observed point estimate** with the target and also report numerator/denominator and a 95% Wilson interval. Passing the point estimate does not certify that the population's lower bound meets the target. Report abstentions, coverage, unsupported slices, all attempted runs, and failures; an empty or cherry-picked output cannot pass.

| Gate | Owner | Initial acceptance target / required disclosure |
|---|---|---|
| Dataset usefulness | A | At least 95% of admitted datasets pass the independent entity/usefulness audit; at least the two-publisher/new-catalog live demonstration also passes |
| Identity-critical mappings | A | At least 98% precision over accepted critical field assignments, with required-field coverage and abstentions |
| Official-domain matching | A | At least 98% precision on representative independently reviewed matches, including ambiguous and shared-domain cases |
| Evidence claims | B | At least 95% supported-claim precision, with missing/stale/contradictory claim counts |
| First shortlist usefulness | B | At least 80% actionable precision@20 under the frozen rubric; include random/cohort audits and retained coverage, not just selected showcase leads |
| Policy/private-network/suppression tests | A/C; B consumes the gates | Zero observed bypasses, fabricated published evidence, or suppression leaks in the defined adversarial/acceptance suite. Any occurrence blocks the affected publication/action. Zero observed is not proof of universal safety |
| Ranking improvement / Laya claim | B, later evidence gate | Predeclare the primary task/metric and meaningful margin. Existing ranking target is at least +0.05 absolute NDCG@20 over the strongest simple baseline, with a grouped interval. A separate fair paired Laya comparison must support any named superiority claim; report all tested language/task slices and regressions |
| API / recovery | C | p95 shortlist API under 500 ms at 10,000 candidates on declared hardware/workload; measured recovery point at most 24 hours and recovery time at most four hours |

An international scope does not mean every country/language has been validated. Report tested and unsupported slices. Set language/service activation gates before broadening automated interpretation or sales eligibility.

## Joint acceptance run — required before declaring the first release complete

C owns orchestration; each owner supplies/fixes their domain component. A cross-role reviewer reproduces the result from the documented commands and immutable inputs.

1. **Clean start:** use an empty business database, new runtime directory, release code/config hashes, selected existing hardware, and no billable credentials. Inputs contain only shipped catalog roots, policy rules, mission/service defaults, and budgets; no dataset-specific file, URL, ID, or mapping is inserted by a person.
2. **Discovery novelty:** demonstrate a usable new dataset from each of two independent publishers and a separately discovered catalog reached through recorded links. Preserve the complete discovery path and rejected-source reasons.
3. **Real ingestion:** acquire canonical businesses/locations with lineage, resolve supported official domains, and store complete verified artifacts. Validate source/mapping/identity audit targets independently after autonomous execution; the audit must not repair the run's inputs.
4. **Real K2 processing:** use the selected checkpoint to interpret real captured evidence, including unknown/contradictory examples. Preserve raw decisions, supported language, model/feature versions, cutoff, and evidence references. Inject K2 failure separately and observe pending/unknown rather than replacement/guessed scores.
5. **Automatic shortlist:** produce at least 20 distinct ranked businesses without per-record approval, enough to audit precision@20. Store one selected opportunity per ranked business/account scope, positions 1…N, explicit provisional maturity, honest ties, and null purchase probabilities. An earlier 10–20-business smoke test only verifies wiring; it does not satisfy the final quality/scale gates.
6. **Replay:** replay retained source events/artifacts and saved model/feature outputs. Compare canonical logical records and rank order, not incidental new run UUIDs or wall-clock timestamps. Model re-inference parity is evaluated separately under B's declared hardware/precision tolerances. Repeating ingestion must not duplicate canonical outcomes or budget settlement.
7. **Outage/recovery:** inject a dead catalog, malformed/aggregate source, schema change, search outage/partial engine failure, blocked host, and mid-task worker death. Healthy permitted sources continue; exhausted work pauses; stale workers cannot publish. Show bounded queues and actual recovery without supplying replacement datasets manually.
8. **Resource enforcement:** retain request/byte/CPU/time counters and reservation reconciliation from all transports. Under the deep profile, verify 8 initial / 32 maximum global outbound concurrency, 50,000 requests/day, 8 GiB/day, current sublimits, and shared domain stages; commissioning can use the lower bootstrap profile. The [canonical profile](../data-acquisition/search-and-deep-crawl-plan.md), including more restrictive unfamiliar-host limits, remains authoritative. Exact versus conservative search fan-out accounting is explicit. Counters, not configuration presence, establish enforcement.
9. **Product workflow:** a reviewer uses the actual workbench to inspect evidence, compare needs, correct an identity/claim, inspect the new result, create/review an export, and record an attempt/payment/refund/time-cost sequence with clearly marked test data. No automatic sending or fabricated revenue result is part of acceptance.
10. **Opt-out after ranking:** suppress a business/account/contact/domain/campaign after saving a shortlist; demonstrate its exclusion from old-list export/action, reimports, identity updates, caches, and the restored deployment. Recheck each row's real action context.
11. **Scale and capacity:** exercise the planned 1,000–5,000 automatically discovered-location cohort and the 10,000-candidate API workload, reporting useful yield, unknowns, time, peak memory/disk, retries, and all attempted runs. The cohort size is a planned capacity test, not a completeness claim. If coverage/resource limits prevent reaching it, report the shortfall and leave the scale gate unresolved; a 20-lead demonstration cannot substitute for scale verification.
12. **Restore and restart:** restore database/artifact manifests to a fresh runtime, verify integrity and current suppression/deletion replay, restart workers, and show continued useful work. Check the measured recovery targets and rollback steps.
13. **Evidence and release decision:** all applicable A/B/C first-release gates, quality targets, required code checks, and current protected-branch rules pass. Independent output audits remain required for quality claims; GitHub approval is not mandatory. The release report names open superiority/commercial gates and unsupported markets; they cannot be relabeled as achieved.

## Later gates required for the original accuracy and money claims

**Model-superiority gate — B leads, another person reviews.** Freeze business/account/domain-grouped and temporal test data, label rubric, primary metric/margin, hardware, evidence/token budgets, and calibration opportunity before evaluating. Compare the selected K2 pipeline with an appropriate Laya baseline and strong simple baselines using the same underlying evidence. Save paired predictions, task/language metrics, grouped intervals, raw/rounded outputs, p50/p95 latency and memory. Claim a practically meaningful gain only where the predeclared paired interval supports it; inconclusive/regression remains visible. Publisher benchmark numbers are not a Bizdar head-to-head result.

**Purchase/cash gate — B evaluates, C records outcomes, the business operator conducts authorized sales.** Start with a reviewed 50–100-contact feasibility pilot to test workflow/offer fit; it does not prove conversion lift. Collect real event/cost history, keep pre-contact features frozen, do not treat uncontacted or immature 90-day windows as negatives, and preserve account/campaign/time grouping. The planned 500–1,000 matured attempted opportunities and roughly 50 qualifying payments trigger evaluation, not automatic approval. A promoted purchase model must improve held-out Brier/log loss over an intercept-only baseline and show usable calibration. ECE at most 0.05 is a diagnostic target, not sufficient alone. Demonstrate contribution after refunds, delivery commitments and operator time through a prospectively designed, adequately sized policy comparison; quoted revenue and model forecasts do not pass.

These later gates cannot be completed using synthetic payments, teacher-generated sales labels, or a short technical test run. A working provisional pilot may run while they remain explicitly unresolved.

## Evidence required with every completion claim

Store runtime evidence under an ignored directory such as `data/acceptance/<run-id>/`; those paths are an evidence convention to implement, not files currently supplied. Publish only sanitized review reports to the repository. Do not commit raw contacts, secrets, model weights, database dumps, or fetched private data.

| Evidence | Required contents |
|---|---|
| `run-manifest.json` | Release commit and dirty-state flag; migration/contract/config/bootstrap hashes; model/tokenizer/runtime revisions; hardware/OS; mission/scope; profile; fixed inputs/cutoffs/seeds; budgets and refresh deadline; start/end; outcome/stop reasons |
| `discovery-audit.json` | Publisher/catalog/dataset paths, candidate/admission/mapping dispositions, canonical yields, novelty evidence, holdout definitions, counts/intervals/coverage, costs and failures |
| `model-and-ranking-evaluation.json` | Label/split hashes, raw predictions, feature/prediction/rank references, supported task/language scope, quality/abstention metrics, unique-rank/replay checks, latency/memory and declared tolerances |
| `resource-and-recovery-report.json` | Actual/reserved transport costs, host/global limits, search fan-out method, failure injections, lease recovery, partial-publication tests, restored manifests, suppression replay, API/load and recovery measurements |
| `workflow-verification.md` | Exact reproducible commands, browser actions/results, screenshots only as supporting evidence, marked synthetic sales events, correction/export/opt-out behavior, reviewer and date |
| `completion-decision.md` | Pass/fail/open per A/B/C gate; linked raw run evidence; unsupported scope; release/model/commercial decision; cross-role review and outstanding issues |

The existing commands remain mandatory foundation checks:

```sh
uv sync --locked
make check
make test-race
make contracts
make test-integration
make doctor
```

They currently verify the shared foundation; they do not implement or prove the live joint run. C must add/document actual domain, live-bootstrap, evaluation and restore commands as those capabilities land. A skipped live/model/restore test, a mocked adapter, an endpoint returning 200, or a README describing a feature cannot close that gate.

For each work item, the owner supplies implementation, tests, run evidence and an explicit decision. Another owner should review/reproduce the relevant boundary where available. C assembles the combined report and merge order; A or B should review C's own work. Follow the current required checks/protections. A repository merge does not itself certify the model, recovery, or commercial gates.
