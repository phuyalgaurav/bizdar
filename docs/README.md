# Bizdar implementation plan

**Planning baseline:** 16 October 2026. **Owner:** project operator. **Implementation status:** shared foundation implemented; domain workers pending. **Market:** international. **Hardware:** undecided.

## Product decision

Build an autonomous source-discovery and lead-generation engine with a PostgreSQL evidence database and ranked sales workbench. Bizdar finds catalogs and datasets, selects useful market cells, validates and maps records, and continuously enriches and ranks businesses. No user-provided dataset, source URL, or manual import is required. Every recommended lead must answer: which business is this, what problem is observable, which service fits, what makes the timing credible, how can the business be appropriately contacted, and what evidence supports the recommendation?

The system must distinguish three different quantities:

1. **Service need:** severity of an observed, service-specific gap.
2. **Purchase likelihood:** probability of a defined sales outcome under a specified offer and contact policy, once real outcomes support estimation.
3. **Commercial priority:** expected collected contribution after delivery, collection, and sales costs, subject to available capacity.

A business can have severe need and low commercial priority. A functioning website does not exclude a business from conversion or marketing services. “Willing to buy” remains inferred unless the business has directly expressed relevant intent.

## Main decisions

| Requirement | Planned decision | Evidence required before calling it successful |
|---|---|---|
| Automatically find datasets and businesses | Bundled catalog roots, linked-catalog discovery, STAC/CKAN/DCAT metadata, bounded previews, automatic mappings, adaptive source scheduling | Fresh database reaches ranked leads without user dataset inputs; held-out datasets/catalogs are discovered and invalid sources are skipped |
| PostgreSQL contains the businesses and their data | Canonical businesses, locations, source observations, contacts, service opportunities, predictions, rank snapshots, and outcomes | Identity audit, provenance coverage, integrity checks, and restore drill |
| Actual ranking, with unique positions | Learned need and outcome models; explicit provisional cold start; deterministic total ordering within each saved cohort | Better top-of-list quality and commercial results than simple baselines |
| Selected System 1 model: K2-Type | IFM/K2-Type-0.9B is the required runtime decision model; Laya/GLiNER are comparison baselines | Hardware/adapter correctness, evidence accuracy, and held-out Laya comparison; selection does not establish superiority |
| Self-hosted search and deeper crawling | Private SearXNG plus direct catalogs; progressive 8/20/50-page inspection and resource-adaptive breadth | Useful evidence gain, search-engine availability, upstream fan-out accounting, and no access-control bypass |
| $0 required software and APIs | Local inference and PostgreSQL; open data; no mandatory paid search, SaaS, proxy, or model provider | Dependency/license manifest and a run without billable services |
| Python + Go | Go manages fetching and scheduling; Python manages extraction, features, ML, and the operator API | Measured profiles, bounded resources, cross-language contract tests |
| Revenue-oriented production work | Small market pilot, specific offers, real sales outcomes, recovery and observability | Collected contribution and operator time, not a large scraped row count |

The user has selected **IFM/K2-Type-0.9B** and **self-hosted SearXNG**. The [model plan](models/system-one-model-plan.md) documents the pinned model, hardware limitations, and comparison protocol; comparison models do not replace the selected runtime automatically. The [search and deep-crawl plan](data-acquisition/search-and-deep-crawl-plan.md) defines search integration and the current resource profiles. Published model results use different suites; do not compare them as one leaderboard.

## Documentation map

| Folder | Purpose |
|---|---|
| [product](product/product-strategy.md) | Market scope, buyer hypotheses, operating workflow, and product requirements |
| [architecture](architecture/system-architecture.md) | Component boundaries, Go/Python responsibilities, contracts, and failure handling |
| [data-acquisition](data-acquisition/discovery-and-evidence-plan.md) | Discovery, source permissions, identity matching, crawling, and evidence quality |
| [autonomous source discovery](data-acquisition/autonomous-source-discovery.md) | Catalog search, automatic market selection, source admission, mapping, adaptive frontier, and continuation |
| [search and deep crawling](data-acquisition/search-and-deep-crawl-plan.md) | Self-hosted SearXNG, query families, K2 handoffs, progressive depth, adaptive concurrency, and canonical resource profiles |
| [database](database/postgres-schema-plan.md) | Relational schema, invariants, indexing, transactions, and rank storage |
| [ranking](ranking/ranking-algorithm.md) | Need prediction, cash priority, uncertainty, unique ranks, and cold start |
| [models](models/system-one-model-plan.md) | Model selection, local inference, specialization, and Laya comparison |
| [evaluation](evaluation/model-and-sales-evaluation.md) | Labeling, offline evaluation, sales experiments, and promotion gates |
| [sales](sales/offers-and-revenue-plan.md) | Offers, contribution economics, sales stages, and delivery capacity |
| [operations](operations/deployment-and-cost-plan.md) | Installation plan, resource budgets, security, backups, and incident response |
| [governance](governance/data-and-outreach-policy.md) | International contact rules, retention, source rights, and suppression |
| [implementation](implementation/implementation-roadmap.md) | Sequenced milestones, acceptance criteria, and implementation backlog |
| [research](research/research-and-sources.md) | Primary research and technical sources, licenses, and claim limits |
| [autonomous discovery research](research/autonomous-discovery-research.md) | Recent crawling/table-discovery papers, concrete adaptations, and limits of their evidence |
| [decisions](decisions/architecture-decisions.md) | Accepted architectural decisions, assumptions, risks, and open choices |

The ranking implementation also has a dedicated [feature and label contract](ranking/feature-and-label-contract.md), defining inputs, missing data, provenance, and sales outcome labels.

For a three-person build, use the [team ownership and parallel delivery plan](implementation/three-person-delivery-plan.md). It assigns acquisition, intelligence, and product/platform owners, shared contract stewards, and the first integration sequence.

The [three-person completion checklist](implementation/three-person-completion-checklist.md) defines each owner's deliverables, quality targets, evidence bundle, and the shared live acceptance run required to call the first release complete.

The [Person B implementation status](implementation/person-b-intelligence-status.md) covers the first working K2 runtime/scoring worker, provisional ranking, actual local checks, and remaining independent quality/economic validation.

The [shared foundation status](implementation/shared-foundation-status.md) records executable contracts, migrations, worker primitives, local verification, and the remaining domain work. Planning targets in the following sections are not completed product capabilities.

The [shared runtime interfaces](implementation/shared-runtime-contracts.md) define the implemented Python/Go queue and budget clients, renewable leases, job fingerprint framing, artifact storage, and their ownership. Reuse these before adding domain workers.

## Intended first release

Starting from an empty business database, Bizdar automatically discovers current datasets and newly linked catalogs, checks access and usefulness, maps their fields, ingests business records, resolves identities, collects website/intent evidence, and publishes service-specific ranked shortlists. It selects and refreshes market cells within the mission's resource and delivery constraints. The user receives researched leads, can inspect or correct evidence, and records actual sales outcomes. Dataset uploads and per-source human onboarding are not prerequisites. A failed source is isolated while discovery continues elsewhere.

Initial workload is 1,000–5,000 automatically discovered locations with sampled independent quality audits. These are planning bounds, not throughput claims. Enrichment is progressive: cheap checks across the cohort, detailed inspection for promising or uncertain cases, and fresh verification before outreach. Normal acquisition and provisional ranking do not wait for each record to be reviewed. Rankings replay from retained input snapshots and exact model/configuration versions; an opt-out removes eligibility immediately, including at export from old lists.

## What cannot be promised at planning time

- No public signal proves a business's available budget or willingness to pay. Record evidence and uncertainty separately.
- No fixed weights, LLM-generated number, or extra decimal places make a score empirically accurate.
- Unique **rank positions** are required. Different probabilities for genuinely indistinguishable leads are not mathematically defensible.
- Zero provider spending is feasible on existing resources. Zero total economic cost and free, unlimited global coverage are not.
- A local model benchmark does not establish actual profit. Sales outcomes require a prospective pilot and time for payments to mature.

## Reading and execution order

Read product → autonomous source discovery → evidence acquisition → ranking → models → evaluation first. Then use architecture, database, operations, and governance to implement the relevant milestone. The delivery plan gives pass/fail gates. All numeric operating limits are proposed defaults unless explicitly attributed to a source or labeled as a locally observed fact.

The first engineering milestone proves the autonomous path from catalog discovery to ranked leads with no user dataset inputs. Later gates evaluate need accuracy, the Laya comparison, and collected commercial contribution. Automatic outreach is a separate product decision and is not required to make acquisition autonomous.
