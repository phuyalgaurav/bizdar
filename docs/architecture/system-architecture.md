# Architecture and implementation boundaries

## Design

Use a single-host modular application with PostgreSQL as the system of record. Independent Go and Python worker processes share versioned contracts and short database transactions. Keep large source captures on a local content-addressed filesystem, with hashes and metadata in Postgres. Do not introduce Kubernetes, Kafka, a separate vector database, or a distributed agent framework for the pilot.

```mermaid
flowchart TD
    M[Service mission and resource budget] --> S[Coverage planner]
    S --> Q[Private self-hosted SearXNG]
    Q --> A[Catalog search and linked source discovery]
    S --> A[Catalog search and linked source discovery]
    A --> V[Policy, schema, and sample validation]
    V --> B[Automatic mapping and regional ingestion]
    B --> P[(PostgreSQL)]
    P --> C[Go scheduler and bounded HTTP crawler]
    C --> D[Content-addressed evidence files]
    C --> P
    D --> E[Python extraction and System 1 decisions]
    P --> E
    E --> F[Features and calibrated outcome models]
    F --> G[Immutable ranking snapshots]
    G --> P
    P --> H[Operator workbench]
    H --> I[Reviewed sales actions and recorded outcomes]
    I --> P
    P --> S
    P --> J[Offline evaluation and model promotion]
    J --> F
```

## Ownership

| Component | Language / technology | Responsibility |
|---|---|---|
| Mission and source planning | Python, PostgreSQL state | Select market cells, expand queries, evaluate coverage/yield, schedule adaptive probes and refreshes |
| Web search | Private self-hosted SearXNG; Go client | Find datasets, catalogs, official sites, and public timing/intent signals; cache responses and account for upstream fan-out |
| Catalog discovery | Go HTTP workers and STAC/CKAN/DCAT/HTML adapters | Find releases, dataset distributions, and new catalog links; persist cursors, budgets, and discovery lineage |
| Admission and regional ingestion | Python, DuckDB, Arrow where needed | Validate row granularity and permissions, infer declarative mappings, read selected columns/regions, stream validated batches to PostgreSQL |
| Fetch and scheduler | Go standard HTTP stack, pgx, HTML parser | URL normalization, robots policy, DNS/network safety, retries, content limits, job leases |
| Browser inspection | Python Playwright | Render the small subset needing JavaScript; mobile screenshots and non-submitting journey checks |
| Extraction and features | Python, Pydantic, HTML parsing, selected K2-Type runtime | Evidence spans, categorical decisions, deterministic numeric features, uncertainty; comparison models remain offline |
| Ranking and evaluation | Python, CatBoost, scikit-learn; optional TabICLv2 | Supervised outcomes, calibration, snapshot generation, evaluation reports |
| Operator API/UI | Python FastAPI and templates | Review, corrections, query/filter/export, outcome entry, local authentication |
| Storage and queue | PostgreSQL 18 baseline | Relational integrity, job ownership, evidence metadata, forecasts, sales history |

Choose supported stable Python and Go releases at implementation and pin them after model/runtime compatibility checks. Latest release numbers are not a performance strategy. The inspected PostgreSQL stable documentation currently resolves to version 18. [PostgreSQL documentation](https://www.postgresql.org/docs/current/sql-select.html)

Lighthouse is an optional external audit executable with a Node/Chromium dependency. Its local audit results can supplement the Python/Go pipeline; it is not a third application backend or a mandatory paid API. [Lighthouse overview](https://developer.chrome.com/docs/lighthouse/overview)

## Contracts

Every job has `job_id`, `job_type`, `schema_version`, `entity_id`, `input_fingerprint`, `available_at`, `attempt_count`, `lease_token`, and `deadline`. A payload references evidence and records rather than embedding arbitrary full pages. Contracts live in a future `contracts/` directory with fixtures consumed by both languages.

Every extraction result includes the exact source artifact hash, extractor revision, language, source offsets, claim type, normalized value, raw model score if any, and a validation status. Go does not calculate a second independent commercial score. Python owns feature definitions and ranking logic.

Discovery jobs additionally reference `mission_id`, `discovery_run_id`, `catalog_id`, parent link/query, pagination cursor, policy revision, request/byte allowance, and source release where known. Job types cover catalog search, linked-catalog probing, metadata validation, distribution preview, mapping validation, ingestion, and source refresh. Nullable business/entity references are expected before a business exists. Python selects the next source task; Go enforces transport and host budgets for every worker. See the [discovery contract](../data-acquisition/autonomous-source-discovery.md).

Python parsers read staged local files by default. Remote Parquet optimization requires a validated Go-mediated asset/range gateway with the same network safety and budget accounting; otherwise oversized assets are deferred. Browser network isolation must likewise cover subresources and redirects. A library's internal HTTP client is not an exemption from global request/byte limits.

SearXNG is an explicit additional network-owning service. Its upstream engine traffic participates in the shared egress budget through tested instrumentation/conservative reservations; one local query is not one upstream request. Fixed private search/model endpoints use a separate trusted-service client; arbitrary fetched URLs cannot reach local services. The [search and deep-crawl plan](../data-acquisition/search-and-deep-crawl-plan.md) owns fan-out accounting, progressive 8/20/50-page inspection, and adaptive concurrency profiles.

Transaction boundary: claim a job, commit, perform network/ML work outside the transaction, then commit the result and follow-up jobs atomically. A unique operation key makes repeated delivery idempotent. An expired lease can be reclaimed; stale workers cannot complete a reclaimed job because completion checks the lease token. Files are written to temporary paths then renamed atomically before referencing them in committed metadata. A cleanup routine finds unreferenced files.

Processing is **at least once**. Business records, evidence artifacts, and ranking membership are protected by explicit uniqueness constraints. Do not claim exactly-once HTTP requests or exactly-once delivery across crashes.

## Pipeline states

Source progression: `discovered → metadata_validated → policy_allowed → sampled → mapping_validated → active`. Source failures branch to deferred/quarantined states with scheduled retry or replacement discovery. Known compatible sources progress automatically; unsupported sources never block the whole mission.

Business progression: `discovered → normalized → identity_unresolved/identity_verified → enriched → scored_provisional/scored_validated → shortlist_ready`. Contact eligibility and human sales review are independent gates. Automatic matching resolves supported identities; unresolved cases trigger bounded corroboration, then abstention or optional correction.

Each dimension is stored separately: website discovery state, business operating state, enrichment state, score maturity, and contact eligibility. A single status string must not imply all dimensions passed. A lead can be scored for need while its contact permission remains unresolved.

Blocked sources create `source_unavailable`, `rate_limited`, or `policy_blocked` results. They do not create a claim that a business has no website. Browser or model failure returns an explicit error and retry/review decision, not a neutral-looking score.

## Efficiency strategy

- Reuse a pooled HTTP transport; respect a shared per-host request budget across workers.
- Fetch cheap HTML before rendering. Skip unchanged content with conditional requests where supported; expand relevant site inspection progressively when new evidence continues to appear.
- Cache SearXNG results by query/locale/engine configuration and suspend failing engines without changing to paid search or evading their blocks.
- Cache extraction by artifact hash + model revision + schema version; cache deterministic features by code/config revision.
- Batch and length-bucket model inputs. Keep models resident within a fixed memory budget; avoid loading a model per lead.
- Recompute only affected opportunities when evidence or offer economics change.
- Store one prediction per business-service-channel-offer context, not one arbitrary company-wide scalar.
- Deduplicate dataset distributions and regional candidates before enrichment; preserve legitimate branches.
- Cache validated mappings by source schema fingerprint; check changed source semantics before reuse.
- Slow expensive acquisition when the evidence-backed lead queue reaches capacity; retain bounded new-source exploration and evidence refresh without waiting for manual review.

## Future repository layout

The shared implementation contains `python/bizdar/contracts/`, `python/bizdar/platform/`, `internal/platform/`, generated/embedded `contracts/`, `migrations/`, shared runtime/search configuration, `cmd/bizdar-contracts/`, and tests. Go/Python queue, ledger, artifact storage, and fingerprint operations are shared runtime modules. Domain paths still to build include `cmd/bizdar-crawl/`, `internal/{fetch,catalogs,frontier}/`, `python/bizdar/{discovery,mapping,ingest,evidence,features,models,ranking,api}/`, and `config/catalog-bootstrap/`. Runtime data stays in ignored `data/`. See the [shared foundation handoff](../implementation/shared-foundation-status.md) and [runtime interfaces](../implementation/shared-runtime-contracts.md) for implemented behavior and limits.

## Acceptance

Kill a worker mid-fetch and mid-commit; recover without duplicate canonical outcomes. Exhaust a host budget and observe a pause. Re-run identical source artifacts without repeated model inference. Complete a bounded cohort on one machine without unbounded queues, memory growth, or network calls from an inference worker.

Start with an empty business database and no uploaded dataset or dataset-specific configuration. Discover, map, ingest, enrich, and rank automatically. Inject a dead bootstrap root, aggregate-only dataset, changed schema, and exhausted host quota; other permitted sources must continue. Replay captured discovery events and source snapshots separately from a fresh live run.
