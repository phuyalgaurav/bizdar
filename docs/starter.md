# Bizdar: start here

Bizdar is a private business-research and sales workbench. It finds public business
records, checks which website belongs to each business, retains evidence of
service problems, and helps an operator decide which businesses merit further
research or an appropriate sales action.

The intended services are website creation, website repair, local search, and
digital marketing. The commercial objective is collected contribution after costs
and operator time. The current automated delivery path is narrower: it finds
corroborated businesses with repeatable faults in offered website contact, quote,
booking, or home paths. Research runs continuously, adding opportunities as current evidence qualifies them.

This guide describes the implemented repository. Read [current status](status.md)
for the dated verification and remaining gaps.

## What a user gets

The local web app shows acquisition progress, current repair prospects, saved
model-based shortlists, captured evidence, and operational holds. An operator can
inspect why a business appears, check its current eligibility, record a review,
export a reviewed selection, and record manual sales activity, payments, refunds,
costs, and opt-outs. The app does not send outreach.

A typical supported finding is: “This corroborated company's footer Contact link
returned 404 twice, while its header Contact route worked.” That is a diagnostic
finding, not an automatic sales target: the working Contact route is
counterevidence. It does not establish lost revenue, willingness to buy,
or a need to rebuild the entire site.

## The important distinctions

| Record or result | What it establishes |
|---|---|
| Imported business | A permitted source contains a business record. |
| Corroborated identity | Captured first-party website evidence matches the registry business under the identity policy. |
| Corroborated registered business | A current registry record and scoped directory evidence match. `business_verified` does not establish an official website or permission to contact. |
| Captured evidence | Retained bytes, source, time, and checksums that can be inspected and replayed. |
| Qualified repair prospect | Current identity plus all known offered customer paths repeatedly missing, without working, direct-contact, or unchecked alternatives. |
| Website build lead | A corroborated business has a short placeholder homepage with no offered product/service route, form, app control or embedded product. The concrete gap is an unlaunched website; buying intent is unknown. Very short pages can state this explicitly in ordinary body text, with the same operating-route and control exclusions. |
| No website listed | A captured business listing explicitly declares no website, matches the registry name and phone, and passes a complete counter-search. The card shows the exact field and source capture. |
| No website found | A registered business has no supplied website; complete name and phone searches find matching listings from two providers and no possible company site. This is a bounded search finding, with one-day evidence expiry. |
| Evidence review priority | The live qualified list ordered by verified problem, measured repair breadth, original proof expiry and stable IDs. Positions reference the replayed proof; they are not model scores or buying probabilities. |
| Provisional model rank | A reproducible ordering of supported assessments under a declared policy. |
| Sales eligibility | Current identity, evidence, route, policy, review, and suppression checks permit the proposed action. |
| Payment outcome | An operator-recorded, attributable monetary event. A score or quote is not a payment. |

Service need, purchase likelihood, and commercial priority are different concepts.
Purchase probabilities remain unknown until real outcome data and independent
validation support a model. Distinct rank positions do not justify inventing
different probabilities for businesses with equal evidence.

## How the parts connect

```mermaid
flowchart TD
    Config[Mission, source policies and resource limits] --> Controller[Continuous research engine]
    Controller --> Acquire[Go catalog search and bounded downloads]
    Acquire --> Ingest[Python mapping and ingestion]
    Ingest --> Businesses[(PostgreSQL business and source records)]
    Businesses --> Identity[Python identity research]
    Identity --> Search[SearXNG: Brave and DuckDuckGo]
    Identity --> Capture[Go public website capture]
    Capture --> Files[Private SHA-256 artifact store]
    Identity --> Audit[Customer-path HTTP audits]
    Identity --> Readiness[Explicit pre-launch homepage review]
    Readiness --> App
    Search --> Presence[Name and phone searches for a missing website]
    Presence --> App
    Capture --> Directory[Explicit missing directory website field]
    Search --> Directory
    Directory --> App
    Audit --> Delivery[Current repair qualification and daily delivery]
    Delivery --> App[FastAPI API and browser workbench]
    Identity --> Packets[Immutable score-job evidence packets]
    Packets --> Worker[Python score worker]
    Worker --> K2[Local K2 typed-decision server]
    Worker --> Assessments[Immutable service assessments]
    Assessments --> Rank[Provisional ranking and fenced publication]
    Rank --> App
    App --> Sales[Reviews, exports, sales ledger and suppression]
    Sales --> Businesses
    DB[(PostgreSQL queue, budgets and audit history)] --- Controller
    DB --- Capture
    DB --- Worker
    DB --- Rank
    Files --- Worker
```

Both database boxes represent the same PostgreSQL instance. Captured bytes live
in the separate filesystem store; search and model servers are private loopback
HTTP services. Python invokes the Go crawler as a subprocess using immutable
inputs and JSON reports.

The repair path runs acquisition → identity → HTTP audit → qualification →
delivery. Website creation results come from explicit placeholder homepages or
bounded searches that find no company website. The controller also submits
verified website captures and corroborated explicit directory website gaps to K2,
then publishes assessments that pass the matching creation or repair evidence
gate. A directory gap requires a registry identity, matching public business phone,
the captured missing website field, and a complete retained counter-search.
Search-only absence findings do not enter model ranks. Healthy sites and unknown
assessments stay out of those saved ranks. The live Opportunities queue gives all
current qualified findings a separate evidence review position. These paths establish
a service gap or research finding, not buying intent or permission to contact.

### 1. Configuration and orchestration

[config/runtime.toml](../config/runtime.toml) defines local endpoints, storage
headroom, and resource profiles. [The mission](../config/discovery/mission.v1.json)
currently selects Canada, Great Britain, and Australia, English, and four service
types, with contact disabled. International scope is the product goal; coverage
and language support are bounded by the actual adapters and evidence.

[daily.py](../src/bizdar/discovery/daily.py) revalidates retained prospects,
checks the current delivery count, respects active workers and resource holds,
and runs bounded stages. On macOS an owned launchd job can keep this loop running
through terminal closure and restart a crashed controller. It restarts at login and after a crash. Infrastructure must be available, and
the computer must be awake.

### 2. Source discovery, mapping, and ingestion

[The Python acquisition coordinator](../src/bizdar/discovery/pipeline.py)
invokes the [Go crawler](../cmd/bizdar-crawl/main.go) through a cached compiled
binary and consumes bounded JSON reports. The crawler visits bundled catalog
roots and permitted links, supporting CKAN, STAC, DCAT-style metadata, and bounded
public web capture. Catalog discovery alone grants no permission to ingest data.

Source policies admit supported distributions. Python validates CSV, JSON,
RDF/XML, and XLSX data and applies versioned declarative mappings. The ingestion
worker writes source releases, source records, and canonical businesses with
provenance through lease-fenced publication. An import begins with unresolved
website identity. See [acquisition](acquisition.md).

The York Region adapter imports the public 2024 business survey in complete
partitions using stable business IDs. It requests only business name, country,
general phone, declared website, province, municipality and postal code under
York Region's Open Data Licence. A declared URL saves discovery work; it still
needs a fresh identity check and an evidenced problem before becoming a lead.
The survey does not establish current trading or permission to contact.

The Strathcona County adapter imports scoped business-directory fields under the
county's Open Government Licence. Sixteen complete GUID partitions keep source
identity stable. The importer retains only the requested business name, address,
general phone, candidate website and coordinates. It derives Canadian country
coverage only when the retained coordinates fall within the reviewed Alberta
vicinity. Missing or inconsistent coordinates are quarantined. A directory row
still has unresolved identity and does not prove current trading or a website gap.

The Brampton adapter imports the public employer census under its publisher's
CC BY declaration. Complete partitions use persistent GUIDs, with general business
name, phone, address, declared website and operational flag. Only records marked
`YES` by the source and with consistent Brampton, Ontario and postal fields enter
research. This is a publisher declaration, not independent proof of activity.
Each site still needs identity and problem verification. The service's last edit
time does not establish when an individual business last confirmed its details.

Acquisition resumes permitted downloads left in a partial preview before
replaying older untouched metadata. It still advances the catalogue frontier
between download waves and rechecks the current source policy before capture.

### 3. Website identity and measured repair evidence

[research.py](../src/bizdar/discovery/research.py) searches business names through
the private SearXNG instance and inspects candidate sites through Go's transport.
The pinned search image caps provider responses and flags oversized responses as
errors. Go reserves the full versioned allowance first; cached reports retain
their original capture age and charges. See [search accounting](acquisition.md#search-reuse-and-accounting).
The site identity rule requires an owned business name plus either a supported
registry-phone match or an exact registry-supplied website host. Search snippets
and directory mentions do not establish first-party site identity.

[presence.py](../src/bizdar/discovery/presence.py) handles businesses without a
registry website and with a supported phone. The first search combines the
trading name and phone, dropping legal suffixes; a phone-only search checks for
sites missed by the name query. Both selected engines must respond successfully
to both searches. Every raw result is checked, including results beyond the
ten-candidate discovery shortlist. A possible company domain, empty response,
single-provider match or unavailable engine holds the result. Matching listings
from two providers, with the registered full phone visible in a matching result,
support the precise finding “No website found.”

[directory_presence.py](../src/bizdar/discovery/directory_presence.py) handles a
stronger, explicit declaration: an iBegin business information record with
“Website URL: n/a.” The scoped name, Canadian country declaration and full phone
must match the registry. The complete name-and-phone search must show matching
listings from at least two providers and no possible company website. A website
link in the field, ambiguous records, hidden fields, stale captures or partial
searches hold this route. Its card says “No website listed” and opens the exact
capture. This finding does not create a first-party website identity.

Research captures at most one supported directory listing per business when the
counter-search permits it, reusing a current capture without renewing its age.
The scoring stage also reviews retained unresolved records, so valid directory
evidence collected earlier can produce a finding without another download.
Both result paths replay the source revision, settled search accounting,
original captured bytes, suppression and one-day expiry before display. Their
stored proof links preserve the directory and raw search evidence for recovery.

[site_audit.py](../src/bizdar/discovery/site_audit.py) checks the verified entry
page and a bounded selection of source-linked customer paths. A confirmed missing
endpoint requires separate complete 404/410 observations at least two seconds
apart, with reconciled accounting. Reachable alternatives are retained. These
are source-HTML and HTTP measurements; the collector does not execute JavaScript
or prove that a form submits successfully.

New or changed website identities get audit priority over replaying earlier
audits after a code update. While identity research runs, audits use one worker
wave at a time so fresh captures can enter the next wave. The batch allowance
still caps total audit attempts, and retained sites remain eligible for refresh.

[delivery.py](../src/bizdar/discovery/delivery.py) replays that evidence against
current source, identity, freshness, and suppression state before publishing a
repair prospect. A single broken link with a working contact alternative does not
qualify. All known offered customer paths must be checked and repeatedly missing;
offered phone/email links and unchecked alternatives also hold qualification. Daily accounting uses Nepal time and deduplicates known business,
account, domain, and phone contexts. Refreshing the same business does not make it
a new daily delivery. See [daily delivery](operations/continuous-research.md).

### 4. Evidence interpretation, K2, and ranking

[intelligence.py](../src/bizdar/discovery/intelligence.py) connects corroborated
captures to stable score jobs. The controller runs bounded scoring batches before
catalog acquisition and after audits, so a slow catalog cannot starve retained
evidence. `bizdar score-sites --businesses 2` runs this handoff directly. Regional
English HTML tags use the English policy; missing or other language declarations
remain held. An empty ranking means no candidates passed both checks.

Branch records with the exact same company name, official URL, page bytes,
country, service, language and UTC cutoff date share one scoring attempt per processing recipe
while its representative identity remains current, for at most a day. Each
branch still needs its own verified identity. Failed jobs, expired or suppressed
representatives, changed content and distinct pages remain eligible. Assessments
are never copied to another business.
Duplicate scheduling markers rotate the queue so repeated branch pages cannot
hide a distinct page beyond the admission window; they grant no qualification.

[Evidence extraction](../src/bizdar/evidence/extract.py) handles retained HTML,
text, JSON, and bounded PDF extraction. Evidence packets preserve source spans,
capture lineage, missing data, and exact-text duplicate relationships. Source-HTML
counts are measurements, not automatically defects.

[The score worker](../src/bizdar/features/worker.py) claims a `score` job,
validates its business/source context, extracts its supplied artifacts, calls the
local typed-decision service, and saves an immutable assessment. The model service
shares one resident K2 instance between service decisions and schema decisions,
with bounded queues and deadlines. The catalog ingestion path currently uses
declarative mappings; a schema-decision endpoint does not imply that every import
uses model-driven mapping.

For directory gaps, `business_verified` means the registered business is corroborated;
its official website stays unresolved and its official URL/domain stays empty.
[The directory handoff](../src/bizdar/discovery/gap_scoring.py) replays the exact proof
before and after inference and before rank publication. It carries the original
proof expiry into the prediction. Third-party statements cannot establish buying
intent, and these predictions qualify only for website-creation need research.

[Provisional ranking](../src/bizdar/ranking/provisional.py) applies eligibility,
service severity, evidence freshness, and explicit tie-breaks. Sales-mode ordering
also considers supported intent. [Rank publication](../src/bizdar/platform/ranks.py)
replays inputs and atomically stores a saved list under the current job lease.
See [models](models.md) and [ranking](ranking.md).

[Review priority](../src/bizdar/ranking/reviews.py) orders the live qualified
queue independently of model inference. It preserves original proof references
and expiry, identifies equal problem indicators, and excludes expired findings.
The API returns the versioned, content-hashed snapshot alongside the ordered list.

### 5. Workbench and sales records

[The FastAPI server](../src/bizdar/api/server.py) serves a plain HTML/CSS/
JavaScript app from [api/assets](../src/bizdar/api/assets). There is no React
frontend or Node build step. Read and mutation operations use separate database
roles. Browser sessions, origin checks, and CSRF protect the private local UI.

Saved ranks remain historical. Current action eligibility is checked again before
review, manual-attempt recording, and CSV export. Sales and cost records are
append-only; corrections retain earlier versions. A pending-save mechanism retries
the original request ID after a lost response. See [workbench](operations/workbench.md)
and [sales](sales.md).

## Technologies and their jobs

| Technology | Use in this repository |
|---|---|
| Python 3.13 and uv | Orchestration, parsers, evidence, model adapters, API, operations, and dependency locking. |
| Go 1.25 | Bounded network transport, catalog adapters, static traversal, admission, and durable capture workers. |
| PostgreSQL 18.3 | Authoritative business data, jobs, leases, budgets, predictions, saved ranks, sales records, and audit history. |
| psycopg / pgx | Python and Go database clients. |
| Pydantic / JSON Schema | Typed messages and shared cross-language contracts. |
| IFM/K2-Type-0.9B | Pinned local typed classification/selection model; no hosted model API is required. |
| PyTorch, Transformers, safetensors | K2 loading and inference, including MPS on Apple Silicon and a CPU option. |
| FastAPI / Uvicorn | Separate private workbench and model HTTP servers. |
| SearXNG | Self-hosted metasearch over the configured Brave and DuckDuckGo engines. |
| Valkey | Disposable SearXNG cache; not Bizdar's job queue or business database. |
| Beautiful Soup / pypdf | HTML interpretation and bounded PDF text extraction. |
| SHA-256 filesystem artifacts | Immutable retained inputs, captures, assessments, and replay manifests. |
| Docker Compose | Local PostgreSQL, SearXNG, and Valkey services. K2 runs natively. |
| cryptography | Authenticated encrypted backups and hold journals. |
| pytest / Ruff / Go tooling | Tests, contract checks, formatting, lint, vet, and race checks. |

Required software/API provider spend is designed to be $0. Hardware, internet,
storage, power, and operator labor still cost resources. Valkey loss can discard
cache; PostgreSQL and the artifact store need coordinated backups.

## Where the code lives

| Path | Responsibility |
|---|---|
| `cmd/bizdar-crawl`, `internal/catalogs`, `internal/fetch`, `internal/frontier` | Go acquisition and capture. |
| `src/bizdar/discovery`, `mapping`, `ingest` | Pipeline control, identity, audits, delivery, mapping, and ingestion. |
| `src/bizdar/evidence`, `features`, `models`, `ranking`, `evaluation` | Evidence packets, assessments, inference, ranking, and evaluation. |
| `src/bizdar/platform` | Queue/budget clients, persistence, eligibility, sales, resources, and service control. |
| `src/bizdar/api` | Workbench HTTP API and browser assets. |
| `src/bizdar/recovery` | Encrypted backup, isolated restore, and current-hold replay. |
| `contracts`, `src/bizdar/contracts` | Exported wire schemas/fixtures and their editable Python definitions. |
| `db/migrations` | Append-only PostgreSQL schema and function history. |
| `config` | Application runtime, mission, source-policy, catalog, and model settings. |
| `infra` | Docker Compose and SearXNG service configuration. |
| `tests/unit`, `tests/integration`, `tests/model` | Fast unit checks, real-database integration, and opt-in pinned-model tests. |
| `tests/support`, `tests/fixtures`, `tests/helpers` | Shared test fixtures/paths, static inputs, and subprocess helpers. |
| `tools` | Documentation checks, runtime acceptance, and the disposable PostgreSQL harness. |
| `data`, `models`, `dist` | Ignored private data, model files, and generated builds. |

## Run it and learn more

From the repository root, the non-service checks are:

```sh
uv sync --locked --extra intelligence --extra workbench --extra recovery
make doctor
make check
```

Follow [local runtime](operations/local-runtime.md) to initialize services, apply
migrations, install/start K2, and open the workbench. Use `--runtime-root` when
the source checkout and an existing private runtime live in different directories;
do not initialize a second database simply to run newer source.

Use [developer workflow](development.md) for the full folder tree and `make`
commands. Read [database](database.md) and [runtime contracts](runtime-contracts.md) before
changing workers or persistence. Read [governance](governance.md) before changing
acquisition permissions or contact actions. [Evaluation](evaluation.md) explains
what tests prove and what still needs independent quality or live acceptance.

The current system has real acquisition, evidence, model, persistence, and operator
flows. Sustained useful yield, independent model/ranking quality,
broader market coverage, and production deployment acceptance remain open.

## Choosing RAM and parallel workers

Start continuous research with a 16 GiB concurrency budget:

```sh
uv run --extra intelligence --extra workbench --extra recovery bizdar engine start --ram-gb 16
uv run --extra intelligence --extra workbench --extra recovery bizdar engine status
```

Research and site audits now process independent businesses in parallel, up to
eight active I/O tasks. Research and auditing share one executor and borrow idle
capacity from each other. Completed tasks refill slots immediately, and new
verified captures notify scoring while slower research continues. Each worker owns its database
connection and evidence handle. Available
RAM can lower that number. `--ram-gb` sizes admission; it does not reserve memory
or enforce an operating-system memory limit. `--workers 1` selects serial work.
K2 inference remains serial. Search cooldowns and website limits still apply to
all workers together. See [the resource rules](operations/continuous-research.md#parallel-work-and-ram).
