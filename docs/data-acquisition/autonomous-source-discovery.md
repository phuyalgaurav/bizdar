# Autonomous source discovery and acquisition

**Planning revision: 14 October 2026. Status: specification, not implemented.**

## Product contract

Bizdar discovers datasets and businesses itself. Starting with an empty business database, a bundled catalog bootstrap manifest, and a service mission, it must find current datasets, validate them, ingest usable records, resolve identities, collect business evidence, and publish a ranked shortlist. The ordinary workflow requires no uploaded CSV, supplied dataset URL, hand-selected dataset ID, or per-dataset mapping exercise. Missing optional preferences use visible defaults.

A mission describes services Bizdar can sell, supported languages and delivery regions, resource limits, and desired queue capacity. The default mission explores international website repair/build and local marketing opportunities, initially using evaluated English-language processing. Market cells are country × metro area × sector × language. Their discovery is automatic; enabling outreach still follows the separate sales policy. An unknown selling price blocks cash forecasts, not source discovery or provisional need ranking.

Ship versioned **catalog entrypoints**, provider access profiles, service taxonomy, geographic boundaries/identifiers, query dictionaries, and parser contracts. These are application dependencies like a search engine's starting index, not a list of businesses the user must gather. Both new datasets inside known catalogs and newly linked catalogs must be discoverable. The finite reachable source graph is the coverage boundary; no claim of complete worldwide search is made.

## End-to-end control loop

```mermaid
flowchart TD
    M[Service mission and resource budget] --> C[Automatic market and coverage planner]
    C --> D[Catalog search and linked source discovery]
    D --> P[Metadata and access policy validation]
    P --> S[Bounded schema and row preview]
    S --> V[Business granularity and mapping validation]
    V --> I[Automatic regional ingestion]
    I --> E[Identity resolution and business evidence]
    E --> R[Service need and ranked shortlist]
    R --> F[Quality and sales feedback]
    F --> C
    V --> Q[Quarantine this candidate]
    Q --> D
    D --> N[New catalog links and scheduled refreshes]
    N --> D
```

The scheduler runs a bounded cycle, checkpoints, and resumes at its next scheduled time. Completion of a cycle never means the source universe is exhausted. A full queue reduces acquisition effort while retaining refresh and small discovery probes.

## How sources are found without paid search

Self-hosted **SearXNG** is the selected web-search service; **K2-Type** is the selected typed model. Search complements structured catalogs and can introduce new catalog roots, datasets, businesses, and official-site candidates. The [search and deep-crawl plan](search-and-deep-crawl-plan.md) defines search deployment, query families, and current acquisition profiles. Catalog acquisition continues during search outages.

| Mechanism | Automatic behavior | Boundary |
|---|---|---|
| Self-hosted SearXNG | Search versioned query families, inspect ranked URL candidates, expand publishers/catalogs, and resolve business sites | Underlying engine availability and terms still apply; snippets require source verification and upstream requests consume budget |
| Overture STAC | Follow catalog links, resolve latest release, select Places assets intersecting target bounds, freeze release and asset manifest for the run | A latest pointer is resolved once per run; it must not change midway through ingestion |
| CKAN Action API | Issue bounded `package_search` queries, inspect `package_show` metadata/resources, paginate with stored cursors, and follow publisher/catalog links | Check JSON `success`, public access, provider terms, and duplicates; API availability differs by portal |
| DCAT / DCAT-US | Parse advertised catalog feeds and distributions, spatial/temporal metadata, publisher and license references; discover linked catalogs | An `accessURL` can be a landing page, not a downloadable table |
| Dataset JSON-LD and sitemaps | Detect structured dataset descriptions and catalog links on permitted publisher pages; queue relevant distributions and related publishers | A search-looking page or `Dataset` annotation alone does not prove reusable business data |
| Focused HTML crawling | Explore relevant paths on admitted catalog/publisher sites when structured metadata is incomplete | Use bounded frontier and adaptive scheduling; do not turn the entire web into an unbounded crawl |
| Business/source cross-links | Follow evidenced official URLs, location pages, and permitted association links to expand candidate coverage | Separate publisher, directory, company, and branch identities |

Technical references: [Overture catalog access](https://docs.overturemaps.org/getting-data/cloud-sources/), [CKAN API](https://docs.ckan.org/en/2.12/api/), [DCAT 3](https://www.w3.org/TR/vocab-dcat-3/), [DCAT-US](https://resources.data.gov/resources/dcat-us/), [schema.org Dataset](https://schema.org/Dataset).

The bootstrap manifest needs multiple independent roots and an expected response shape, connector type, policy revision, health status, and last successful probe for each. It must contain roots that cover multiple countries; geography is not inferred from a `.com` suffix. Linked catalog discovery admits only publicly routable HTTP(S) destinations after network and access-policy checks. A newly encountered host with ambiguous terms can be deferred while known permitted sources continue.

**Read-only metadata probes on 14 October 2026:** Overture's `https://stac.overturemaps.org/catalog.json` returned a STAC catalog with latest release `2026-09-23.1`. Canada's `https://open.canada.ca/data/en/api/3/action/package_search?q=business&rows=1` returned `success=true`; its first result concerned counts/types of child-care businesses, illustrating that keyword hits can be aggregates. The attempted `https://catalog.data.gov/api/3/action/package_search?q=business%20licenses&rows=1` returned HTTP 404 and is not an accepted working bootstrap endpoint. These checks establish metadata responses only, not dataset permissions, row quality, or a functioning ingestion pipeline.

## Automatic market selection

Begin with an equal-budget reconnaissance across supported country/sector cells. Select candidate metros from geospatial/catalog coverage metadata and a bundled, license-recorded geographic index; users do not type cities to make the system work. Prefer areas with usable entity data, supported processing language, relevant services, and manageable acquisition cost. Keep a minimum exploration allocation for under-observed cells.

Initially compare **observed usable business yield**, evidence completeness, freshness, duplication, and processing cost. These are acquisition measures, not estimates of local wealth or likelihood of buying. Once appropriately matured sales outcomes exist, use the ranking plan's contribution estimates and uncertainty to inform allocation. Attribute outcomes to account, offer, and acquisition lineage; do not assume the last source touched caused a sale.

Keep discovery eligibility separate from contact eligibility. A market can be researched while contact policy is unresolved. Unsupported languages can contribute factual structured records but cannot receive unsupported K2 interpretations. Automatically choose another supported cell rather than forcing every country into the selected model's English scope. Do not silently substitute another runtime model.

## Query planning and preview refinement

Generate queries from versioned service/sector synonyms, publisher vocabularies, geography identifiers, and dataset types such as establishments, active premises, business licenses, and commercial locations. Include explicit negative tests for counts, economic aggregates, research samples, dissolved-only registers, procurement transactions, and household records. These may provide context but are not automatically lead inventories.

Use lexical metadata retrieval first; an optional local encoder can retrieve synonyms if measured recall warrants it. K2-Type classifies short evidence packets into bounded decisions: `business_entities`, `aggregate_statistics`, `other_entities`, or `unknown`; geography match; current/historical status; and candidate field meanings. It must select supported evidence or abstain. It does not invent dataset URLs, credentials, executable parsers, license permissions, or conversion probabilities.

For each promising candidate, inspect title, publisher, update time, schema, field descriptions, and a deterministic row sample together. Retain row/column relationships and units. If the sample contradicts the title, use the mismatch to refine the query with observed terminology. Permit at most two refinement attempts per candidate in a cycle; then defer/reject it and continue. This is Bizdar's constrained adaptation of recent table-retrieval research, not a reproduction of an unrestricted LLM agent.

## Admission gates and automatic schema mapping

All gates return a structured reason and evidence references:

1. **Acquisition policy:** source access profile, dataset/distribution license, relevant personal-data restrictions, robot/access limits, and intended use are compatible with an approved policy rule. Missing metadata is unknown, not permission. Known compatible policies auto-admit; no per-dataset confirmation is needed. Novel ambiguous terms quarantine only that candidate.
2. **File safety and budget:** accepted format, public endpoint, bounded size, parse depth, redirects, and decompression. Initial formats are CSV, JSON/JSONL, GeoJSON, and Parquet/GeoParquet. XLSX and PDFs can be deferred; no macros, code execution, or model-generated Python/SQL from source content.
3. **Entity granularity:** rows identify establishments or business accounts. Monthly counts by industry, tender transactions, and duplicate license renewals must not become one business each.
4. **Usable identity:** name plus sufficient location or stable registry/website evidence to resolve the entity. Contact fields are optional. Registration alone does not establish present trading activity.
5. **Mapping correctness:** candidate matches use names, descriptions, types, units, and sample values. Deterministic aliases/types retrieve likely fields; K2 can select among candidates and `unknown`. Validate coordinates, country, date semantics, URL format, identifier uniqueness, and sampled consistency before activation.
6. **Quality/cost feasibility:** sample-based missingness, duplicate estimates, date coverage, and expected transfer cost fit the mission. Leading rows alone are not a representative sample; use deterministic sampling across partitions/pages where feasible and record sampling bias otherwise.

A mapping is a versioned declarative specification using reviewed transformations such as trim, date parsing, country normalization, and field projection. Store the source schema fingerprint and mapping revision. Unsupported or ambiguous required fields stop that dataset; optional unresolved fields remain null. Safe additions of optional columns can pass automatically; changed meanings/types of required columns force resampling. A confidence number from K2 cannot override failed type or identity checks.

For remote Parquet, inspect metadata and use projected columns and region filters where supported. Account for footer requests, range requests, compression, and scanned row groups; pushdown is an optimization, not a promise of negligible transfer. Stage validated rows, apply reversible canonical matching, then enqueue enrichment automatically. Do not run remote dataset scripts.

Network ownership must be enforceable: the baseline Go fetcher stages bounded permitted files locally for Python/DuckDB. For efficient remote range reads, add a tested asset gateway that exposes only registered asset IDs, mediates requests through Go's policy/budget ledger, caches byte ranges, and preserves the correct range-response semantics. DuckDB and browser workers must not bypass network restrictions by making unmetered direct requests. If that integration is unavailable, disable direct remote scanning and defer oversized assets; do not claim network caps that only cover the main crawler.

## Adaptive crawl scheduling

Use a simple round-robin source scheduler first as a measured baseline. The candidate improvement is an adaptation of sleeping-bandit crawling: an arm is a provider/query family for catalog search, or a provider/DOM-link-template group for HTML exploration. An arm sleeps when its frontier is empty, its host is rate-limited, its policy is unresolved, or its budget is spent. Select only awake arms; do not multiply blocked arms by zero and accidentally select them when all useful scores are negative.

For an initial bounded algorithm, a completed probe has an equal maximum request/byte/CPU allowance. Define `r_i = min(v_i, 100) / 100`, where `v_i` is the number of newly resolved usable business entities attributable to that probe within the evaluation window. This bounded reward avoids rewarding raw files, rows, or repeated copies. The cap of 100 is a tunable design choice; report unclipped counts separately. Cost varies even under equal caps, so compare both reward and actual bytes/CPU/wall time.

After one round-robin probe of each admitted arm, a candidate priority is:

`U(a) = mean(r_a) + alpha * sqrt(2 * log(1 + N) / n_a)`

Here `n_a` counts completed reward observations, `N` counts all such observations, and `alpha` is chosen on development replays before a held-out comparison. Use stable arm IDs for ties and store the choice trace. This is an engineering heuristic motivated by the crawling paper; delayed outcomes, changing sources, adaptive samples, and unequal costs prevent importing its performance claims or a generic UCB guarantee.

An arm with no completed feedback stays in the bounded exploration pool; never divide by zero or assume its pending reward. Newly discovered arms receive the same initial probing treatment within the exploration allowance. Fit and compare policies separately for catalog discovery and entity acquisition because their immediate observations differ.

Catalog metadata can be processed before entity-level reward is available. Track `pending`, `observed`, and `censored` feedback separately; unfinished enrichment is never a zero. Cap outstanding probes per arm at two so uncompleted work cannot monopolize the queue. A metadata-only round may use valid novel distribution discovery as a separately labeled intermediate signal, never mixed numerically with the business-yield reward. A 24-hour maturity deadline is an initial scheduling parameter: incomplete feedback becomes censored and remains excluded until resolved.

Deduplicate before crediting yield, assign an entity's first-discovery credit once using persisted event order, and record other sources as corroborators. Later merge corrections amend reward history. This attribution favors early discovery, so source usefulness also reports incremental evidence added to known businesses. Recheck a small sample of low-yield sources on a slower schedule to avoid permanent starvation after a temporary outage. Monetary source ranking waits for actual sales evidence.

## Resource and continuation policy

The canonical `bootstrap` and selected `deep` profiles are in the [search and deep-crawl plan](search-and-deep-crawl-plan.md). The following discovery-specific limits remain inside that profile's global request/byte cap:

| Resource | Limit and behavior |
|---|---|
| All outbound requests and transfer | Bootstrap: 10,000 requests/2 GiB per day; deep: 50,000 requests/8 GiB. Count search-engine fan-out, retries, robots, APIs, browser assets, and range reads |
| Catalog discovery | Bootstrap 500/deep 1,000 metadata/API/HTML responses per day; no more than 25 per new host per cycle unless a validated provider profile permits more |
| Business HTML | Bootstrap 5,000/deep 20,000 responses per day; progressive domain depth follows the canonical profile, not an unconditional five-page cap |
| Web search | Bootstrap 100/deep 500 SearXNG query-page calls per day, subject to upstream accounting and source limits |
| Candidate preview | At most 200 rows, 8 MiB transferred per candidate per cycle, and two refinement attempts |
| Active acquisition | At most four simultaneous market cells and two pending probes per arm |
| Frontier | Bootstrap 20,000/deep 100,000 pending normalized URLs per mission; expire/deprioritize redundant entries before admitting more |
| Bootstrap refresh | Daily health/latest checks within budget; rescan unchanged metadata weekly with conditional requests when possible |

These limits are feasibility defaults, not throughput claims. Some useful datasets will exceed the preview limit or lack efficient slicing; defer them and continue other candidates. Reserve 10% of request budget for new-source exploration, 20% for stale-evidence refresh, and 70% for productive discovery/enrichment; unused portions may be borrowed and every borrow is recorded. Provider rate limits and disk/memory controls always override allocations. Label this a starting policy and tune it on measured yield.

## Failure handling and reproducibility

Source state transitions are `discovered → metadata_validated → policy_allowed → sampled → mapping_validated → active`; branch to `deferred`, `quarantined`, `rate_limited`, `unavailable`, or `retired` with reasons and next-check time. Maintain policy, transport, schema, and quality statuses separately; one composite state cannot erase an unresolved gate.

New failures pause the affected source/release only. Try another distribution of the same dataset, another provider, or another mission cell. Never switch to a paid source or ask the user to supply a replacement as the normal recovery path. If every permitted route is exhausted, publish an honest coverage-shortfall report and schedule bounded rechecks; do not fabricate leads or spin forever.

Persist mission hash, bootstrap revision, catalog responses, query/cursor history, discovered-link parentage, policy decisions, preview sample hashes, mappings, exact dataset releases, worker/model versions, random seeds, and scheduler event order. Deterministic replay uses captured inputs and ordered events. A fresh live crawl can legitimately differ because the internet changed; hashes alone cannot restore deleted source contents. Respect retention limits and mark replay incomplete when required artifacts expire.

## Required first-release demonstration

On a fresh database with **no user dataset inputs**, discover a current release, find a previously unspecified dataset, automatically map and ingest usable business rows, enrich records, and publish provisional ranks. Separately prove traversal to a previously unspecified catalog through recorded links. The [evaluation plan](../evaluation/model-and-sales-evaluation.md) defines holdouts, budgets, failure injection, and precision checks. Catalog search success or a manually prepared CSV does not pass this gate.
