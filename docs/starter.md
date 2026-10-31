# Bizdar: start here

Bizdar is a local lead-research system for selling website services. Its job is
to find a real business with a concrete problem we can solve, retain the proof,
and put that finding in front of an operator. It runs acquisition and research
continuously while the computer is awake and its services are available.

The implemented automated findings concern website creation and repair. The
configured mission also names local search and digital marketing, but those
labels do not imply equivalent automated qualification coverage. The workbench
records reviews and manual sales activity; it does not send outreach.

## What counts as a lead

| Finding | Required evidence |
|---|---|
| Broken customer paths | A corroborated company site with repeat 404/410 measurements of all known offered customer-action paths. Working contact routes, offered phone/email, forms, and unchecked alternatives hold automatic qualification. |
| Unlaunched website | A corroborated short homepage explicitly saying the site is not launched, with no offered working product/service route, app, form, or embedded product. |
| No website listed | A captured supported directory record explicitly declares a missing website, matches the registered business and full phone, and passes a complete independent counter-search. |
| No website found | Complete name/phone searches corroborate the business through matching listings from two providers and find no possible company site anywhere in the raw results. This is a bounded search finding with one-day expiry. |

An empty website column, failed download, thin JavaScript page, directory entry,
or search outage does not qualify. “No website found” does not establish that a
business has no digital presence anywhere. A legitimate site with one broken
footer link and a working contact page is not an automatic repair target.

Imported records are research inventory. Qualified findings are evidence-backed
research leads. Neither proves buying intent, permission to contact, lost
revenue, or willingness to pay. Current yield and failures are recorded in
[benchmark.md](../benchmark.md); model and ranking accuracy still need independent labels.

## How everything connects

```mermaid
flowchart TD
    Config[Mission, source policies, resource limits] --> Engine[Python continuous controller]
    Engine --> Crawler[Go catalog acquisition and HTTP capture]
    Crawler --> Ingest[Python validation and mapping]
    Ingest --> DB[(PostgreSQL: businesses, jobs, budgets, history)]
    DB --> Research[Python identity research]
    Research --> Search[Private SearXNG and bounded fallback]
    Research --> Crawler
    Crawler --> Artifacts[Private content-addressed evidence files]
    Research --> Gaps[Website audits and presence checks]
    Gaps --> Qualified[Current qualified findings]
    Artifacts --> Score[Python score worker and local K2]
    Score --> Rank[Validated assessments and saved ranks]
    Gaps --> Rank
    Qualified --> UI[FastAPI and browser workbench]
    Rank --> UI
    UI --> Workflow[Reviews, CSV exports, manual sales ledger]
    Workflow --> DB
```

Python coordinates stages and invokes the Go executable with immutable inputs
and JSON reports. PostgreSQL owns mutable state and coordination. The filesystem
holds captured bytes and immutable packets referenced by hash. Search, model,
and workbench servers are separate local HTTP services.

## Components and their responsibilities

| Part | What it does | Code |
|---|---|---|
| Controller | Revalidates findings, schedules bounded work, observes holds, and supervises the continuous loop. | [discovery/daily.py](../src/bizdar/discovery/daily.py) |
| Acquisition | Discovers catalog metadata, admits licensed distributions, downloads complete bounded inputs, and feeds ingestion. | [discovery/pipeline.py](../src/bizdar/discovery/pipeline.py), [cmd/bizdar-crawl](../cmd/bizdar-crawl), [internal/catalogs](../internal/catalogs) |
| Transport | Validates destinations, controls redirects and response sizes, enforces shared host spacing, and records spending. | [internal/fetch](../internal/fetch) |
| Mapping and ingestion | Applies versioned field bindings, quarantines invalid rows, and imports source-scoped businesses with provenance. | [mapping](../src/bizdar/mapping), [ingest](../src/bizdar/ingest) |
| Identity research | Uses declared URLs or search to match a captured company's owned name with its registered domain or full phone. Directory mentions alone cannot establish an official site. | [discovery/research.py](../src/bizdar/discovery/research.py), [identity.py](../src/bizdar/discovery/identity.py) |
| Problem checks | Measures customer paths, detects explicit placeholder homepages, and checks bounded missing-website evidence. | [site_audit.py](../src/bizdar/discovery/site_audit.py), [readiness.py](../src/bizdar/discovery/readiness.py), [presence.py](../src/bizdar/discovery/presence.py), [directory_presence.py](../src/bizdar/discovery/directory_presence.py) |
| Qualification | Replays proof against current identity, source policy, expiry, and suppression before showing a finding. | [discovery/delivery.py](../src/bizdar/discovery/delivery.py) |
| Model handoff | Creates immutable score jobs from eligible captured evidence and publishes assessments only after the relevant measured service gate passes. | [discovery/intelligence.py](../src/bizdar/discovery/intelligence.py), [gap_scoring.py](../src/bizdar/discovery/gap_scoring.py) |
| Evidence and inference | Extracts bounded text and source spans, runs typed local model decisions, and stores immutable assessments. | [evidence](../src/bizdar/evidence), [features/worker.py](../src/bizdar/features/worker.py), [models](../src/bizdar/models) |
| Ranking | Orders supported assessments and atomically publishes saved lists. The live evidence-review order is separate from model ranks. | [ranking](../src/bizdar/ranking), [platform/ranks.py](../src/bizdar/platform/ranks.py) |
| Workbench | Shows progress, findings, evidence, saved lists, reviews, exports, and recorded sales outcomes. | [api/server.py](../src/bizdar/api/server.py), [api/assets](../src/bizdar/api/assets) |
| Shared persistence | Implements queue leases, budgets, publication, eligibility, suppression, and append-only accounting. | [platform](../src/bizdar/platform), [db/migrations](../db/migrations) |
| Recovery | Creates encrypted coordinated snapshots and restores into quarantine with current hold replay. | [recovery](../src/bizdar/recovery) |

## Technologies

| Technology | Role |
|---|---|
| Python 3.13, uv | Application, workers, model integration, API, and locked dependencies. |
| Go 1.25, pgx | Catalog adapters, bounded public HTTP transport, durable acquisition jobs, and shared SQL coordination. |
| PostgreSQL | Authoritative businesses, provenance, queue leases, budgets, ranks, reviews, and ledger. |
| FastAPI, Uvicorn, Pydantic | Local HTTP services and validated request/response contracts. |
| HTML, CSS, JavaScript | Packaged workbench frontend; no React or Node build step. |
| PyTorch, Transformers, safetensors | Native local `IFM/K2-Type-0.9B` inference; MPS on Apple Silicon or CPU. |
| SearXNG, Valkey | Self-hosted search aggregation and search cache. Provider availability still limits throughput. |
| BeautifulSoup, pypdf | Static HTML interpretation and bounded PDF text extraction. The crawler does not render JavaScript or submit forms. |
| Docker Compose, macOS launchd | Local infrastructure containers and owned native model/engine supervision. |

There is no required paid search/model API or hosted application backend. The
anonymous search fallback has a finite quota; it is not unlimited search capacity.

## Configuration and storage

- [config/runtime.toml](../config/runtime.toml): service endpoints, selected resource profile, storage headroom, and model revision.
- [mission.v1.json](../config/discovery/mission.v1.json): Canada, Great Britain, Australia; English; contact disabled.
- [source-policy.v1.json](../config/discovery/source-policy.v1.json) and [catalog roots](../config/catalog-bootstrap/roots.v1.json): reviewed acquisition scope and permissions.
- [config/models](../config/models): pinned checkpoint manifest and model settings.
- `data/`: ignored private runtime credentials, artifacts, state, exports, and acceptance receipts.
- `models/`, `.cache/`, `dist/`, `.venv/`: ignored weights, caches, generated binaries/packages, and environment.

Public business inventories currently include reviewed Ontario registry sources
and York Region, Brampton, and Strathcona municipal datasets. A source row starts
with unresolved identity. Survey dates, publisher status flags, and service edit
timestamps do not establish current trading or a website problem.

## Run and inspect it

Follow [local runtime](operations/local-runtime.md) for first installation,
migrations, and model setup. With the private stack ready:

```sh
uv run --extra intelligence --extra workbench --extra recovery bizdar engine start --ram-gb 16 --workers 8
uv run --extra intelligence --extra workbench --extra recovery bizdar engine status
uv run --extra intelligence --extra workbench --extra recovery bizdar serve --ram-gb 16 --workers 8
```

Open `http://127.0.0.1:8765/`; no access-token entry is needed. The workbench is a
trusted local operator tool. It creates a local session and protects mutations
with origin and CSRF checks. It is not commissioned as a public multi-user service.

`--ram-gb 16` sizes concurrent task admission; it does not reserve 16 GiB or impose
an OS memory limit. Independent research and audits share up to eight I/O workers;
K2 inference remains serial. Shared cooldowns, budgets, and per-site limits apply
across workers. See [continuous research](operations/continuous-research.md).

Start development with `make setup`, `make doctor`, and `make check`.
[Developer workflow](development.md) maps the repository and test commands.
[Database](database.md) and [runtime contracts](runtime-contracts.md) explain the
boundaries to preserve when changing workers.

## Current limits

Useful-lead yield and model ranking quality remain open acceptance work. The
latest recorded 100-second windows produced zero fresh qualified leads; imports,
healthy-site audits, and empty ranking snapshots do not satisfy that goal.
[Benchmarks](../benchmark.md) retain the measured results and repeat protocol.

Coverage depends on reviewed sources, supported identity/language rules, static
HTTP evidence, and available search providers. Sustained production load, broad
international coverage, fully restricted acquisition/identity writers, and
production backup/deployment commissioning remain unfinished. Tests demonstrate
software behavior, not conversion rates or independently measured lead accuracy.
