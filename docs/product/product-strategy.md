# Product and market plan

## Objective and success definition

Help a small digital services operator spend limited sales time on businesses with a credible problem, a deliverable offer, and a reasonable path to payment. Track collected contribution per operator hour, time to first payment, and repeat purchase. Revenue promised, invoices raised, replies, and meetings are distinct events.

The user has selected international businesses and automatic dataset discovery. Hardware remains open. Bizdar starts with a service mission and automatically probes supported international market cells, selecting a bounded set for deeper enrichment from measured usable coverage, evidence quality, and acquisition cost. English is the initial evaluated language, not a permanent geographic boundary. The launch experiment compares two automatically selected metros and two suitable sectors; neither the US nor a particular city is presumed most profitable. Missing optional market preferences must not block discovery.

The selected stack is K2-Type for model decisions and private self-hosted SearXNG for web search. Discovery combines search with catalogs; progressive deep crawling follows useful public routes and stops or defers when evidence gain, source limits, or local resources require it. These choices are specified in the [search and deep-crawl plan](../data-acquisition/search-and-deep-crawl-plan.md).

## Buyer hypotheses to test

| Segment | Observable problem hypothesis | First offer | Why it may be commercially useful | Disqualifying evidence |
|---|---|---|---|---|
| Independent HVAC, plumbing, electrical, or roofing firms | Service pages lack a usable quote/contact path; relevant site failure | Repair the enquiry journey and key service pages | An enquiry can have meaningful business value | Closed, franchise-controlled marketing, no delivery fit, or recent suitable rebuild |
| Independent auto repair and specialist workshops | Poor mobile contact path, unclear services, unusable booking link | Booking/contact improvement | A specific fix is easier to scope and demonstrate | Booking is intentionally phone-only and works well; no relevant business complaint |
| Commercial cleaning and other local B2B operators | Weak service-area explanation and no clear quotation flow | Service-area and quotation pages | Repeat contracts can support ongoing services | Procurement-only model or existing agency exclusivity |
| Small accommodation and tour operators | Broken direct enquiry flow or unclear booking process | Direct enquiry improvements | Can support higher-value engagements | Seasonal closure, platform-only preference, licensing or delivery complexity |

These are hypotheses for stratified sampling. Do not hard-code industry stereotypes as “can afford us.” The planner initially samples these segments and selects two using source coverage and the service mission's delivery constraints. Restaurants, medical services, ecommerce, and enterprise procurement can be added later with their own offers and evidence requirements.

## Services and qualification

Maintain an explicit service catalog, with separate opportunities for each business-service pair:

- Website creation: only when absence is corroborated or a business requests a site. Unresolved discovery is not absence.
- Website repair and conversion: observable journey defects on an identified business site.
- Local search/content: documented on-page or business-information gaps. Missing tags do not establish low search rankings.
- Digital marketing setup/management: a relevant offer and business intent, with an existing usable destination or a staged improvement plan. Paid advertising spend belongs to the client's later service agreement, outside Bizdar's $0 tool budget.
- Maintenance/automation: observable maintenance needs or a directly stated workflow problem, not an invented operational diagnosis.

One business can have several needs. Select one primary offer for its next sales interaction to avoid duplicate or contradictory pitches.

## Required autonomous discovery journey

1. Start Bizdar with a service mission and resource budget; use visible defaults for optional geography/sector choices. No dataset file, URL, or dataset ID is requested.
2. Bizdar searches catalog roots, follows new catalog links, discovers current releases and datasets, and selects promising market cells.
3. It validates source policy and row-level usefulness, creates declarative field mappings, and ingests selected records. Rejected candidates do not block other sources.
4. It resolves business identities, finds corroborated official websites, collects service-specific evidence, and performs bounded follow-up research for uncertainty.
5. It publishes **Need** and **Sales priority** views with evidence, missingness, and score maturity. The initial commercial ordering is provisional; buying percentages require outcome validation.
6. It refreshes stale evidence, discovers new datasets, and adjusts acquisition effort using observed useful yield and the remaining budget. The user sees progress and researched opportunities without handling source files.

The workbench allows optional evidence inspection, identity correction, and comparison of offers. Reviewed sales actions and real reply/payment/cost/opt-out events provide outcome feedback; they are separate from the automatic acquisition loop. Weekly reports show collected contribution, hours, model errors, and source quality.

## Product contract

The first UI opens on discovered leads and discovery progress, with visible service-mission defaults and optional constraints. It needs a compact lead table, evidence panel, outcome form, and quality/operations page showing source health and coverage. It must not open on an upload form or ask for dataset URLs/column mappings. Server-rendered Python templates are sufficient; keep Go and Python as the application languages. A JavaScript frontend framework is optional future work, not a prerequisite for speed.

Lead rows show rank, business, location, best-fit service, top evidence, last verification, uncertainty/status, and next action. The detail page exposes all relevant evidence without requiring a long AI conversation. “Why this rank?” must distinguish an observed fact, a model inference, and a commercial assumption.

Required filters include country, region, sector, language, service, discovery/verification status, missing data, contact eligibility, source, last checked, campaign, and sales stage. Save filter cohorts alongside ranking snapshots.

## Boundaries

The tool does not guarantee clients, infer private revenue as fact, buy data, scrape authenticated accounts, generate guessed contact addresses, or auto-send outreach in its initial release. All acquired businesses remain represented in the database with appropriate lifecycle states; only sufficiently supported, eligible opportunities enter sales queues. “All businesses” means all businesses ingested in declared coverage, not a provably complete world directory.

## Product acceptance

An operator unfamiliar with a record can identify the business, inspect the evidence, understand uncertainty, and take a next action in under two minutes in a usability trial. Measure that trial; the time is a target. Every top-20 recommended lead has an evidence-backed service hypothesis and an appropriate contact route or an explicit research task. False identity, fabricated evidence, and suppression failures block rollout.

The acquisition acceptance test begins with no business rows and no user-supplied datasets. Bizdar must find useful sources, ingest records, and produce the first provisional shortlist itself. Unknown sources or identities become bounded automatic research/deferred states while supported records progress. Independent quality audits evaluate this run afterward; they cannot act as hidden manual ingestion steps.
