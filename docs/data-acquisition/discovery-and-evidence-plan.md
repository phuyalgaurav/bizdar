# Discovery, verification, and evidence plan

## Coverage contract

Store acquired records and their provenance in PostgreSQL. Publish counts by source release, geography, sector, and verification stage. Never label the database “all global businesses”: online-only firms, home-based services, new businesses, and poorly mapped regions will be underrepresented.

Bizdar finds its own datasets and selects city/sector slices automatically using the [autonomous source-discovery plan](autonomous-source-discovery.md). That plan owns catalog search, market selection, admission, mapping, source scheduling, and refresh. This document covers the resulting business records and evidence. Measure useful identity and contact coverage before widening the planner's budget. A larger source count is not necessarily a larger set of sellable opportunities.

## Source portfolio

| Source | Intended use | Access and quality boundary |
|---|---|---|
| Self-hosted SearXNG | Search for datasets/catalogs, official websites, businesses, and explicit public buying/timing evidence | Search results are candidates; capture underlying sources, corroborate identity, and count upstream engine traffic |
| Overture Places | Primary international business/location seeds, candidate sites and contact fields | Read regional/column-filtered extracts; retain release, source IDs, and per-source licenses |
| Business-owned public websites | Identity, current services, public business contact routes, and website findings | Respect source policy and robots; facts must point to captured evidence |
| Open government business/license data | Automatically discovered supplemental business inventories and corroboration | Catalog metadata plus row samples establish granularity; registration does not prove active trade |
| Permitted trade associations/directories | Automatically discovered targeted supplemental sources | Auto-admit under compatible documented use/access profiles; isolate unfamiliar or ambiguous policies |
| Common Crawl | Optional historical URL/site discovery for known candidates | Historical leads need live verification; archive access does not grant rights to republish source content |
| First-party replies and sales results | High-value intent and actual outcomes | Sales feedback is separate from automatic inventory acquisition; preserve origin, date, campaign, and permitted purpose |
| OpenStreetMap | Optional additional coverage | Separate provenance and assess ODbL obligations before combining/exporting |

Overture provides free regional access and recommends bounded downloads. Its current Places documentation describes `taxonomy`/`basic_category` replacing older category fields, and source confidence measures existence rather than buying intent. Pin a release and inspect its actual schema; do not copy an old `categories.primary` query into a new importer. [Places guide](https://docs.overturemaps.org/guides/places/), [data access](https://docs.overturemaps.org/getting-data/)

Retain the applicable notices from [Overture attribution and licensing](https://docs.overturemaps.org/attribution/). Keep original source lineage even when several records are merged. Common Crawl's underlying content can retain third-party rights. [Common Crawl terms](https://commoncrawl.org/terms-of-use)

Self-hosted SearXNG is the selected unattended web-search service, alongside direct catalog access. No required Google Maps scraping, paid search API, purchased lead list, residential proxy, social-login session, or trial-credit dependency. Search engine outages fall back to permitted catalog/cached acquisition, not a demand for user-provided datasets. Public Nominatim is not a bulk business-discovery backend. [Nominatim usage policy](https://operations.osmfoundation.org/policies/nominatim/)

## Ingestion

1. Discover source metadata, distribution links, release versions, and market coverage automatically; validate permissions and bounded previews, then persist the source policy decision, mapping, selected region, and download budget.
2. Read only useful columns and selected partitions/row groups where possible. Remote predicate pushdown does not guarantee tiny downloads; count transferred bytes and stop at the budget.
3. Stage records with original IDs and hashes. Normalize strings, Unicode, domains, phone formats, country codes, and categories while preserving raw values.
4. Reject invalid shapes to a quarantine table. Missing optional fields remain null with a reason.
5. Match canonical businesses and locations; persist source mappings before scheduling enrichment.
6. Reconcile removed source records as source-level disappearance. Do not automatically mark the business closed.

## Identity resolution

Distinguish a legal/business account from its physical branches. A shared domain can serve many valid locations; it is not a globally unique business key. A call-center phone is not sufficient to merge branches.

Candidate blocking uses country/region, normalized phone, registrable domain, name tokens, and coarse location cells. Pair features include name/address similarity, compatible categories, geographic distance, exact contact overlap, and known franchise relationships. Initially require two independent corroborating attributes for automatic domain attachment; ambiguous or conflicting matches trigger bounded automatic corroboration, then remain unresolved. Optional human corrections improve coverage but do not block other records.

Calibrate automated match thresholds on labeled pairs. Optimize false-merge avoidance, then evaluate missed matches separately. Preserve reversible `entity_links` and merge history. Avoid blind transitive clustering: A≈B and B≈C does not guarantee A=C when strong identifiers conflict. Parent/branch resolution must also define the sales account to prevent contacting the same owner repeatedly.

An official site requires relevant brand and location/contact corroboration. Directory pages, marketplaces, social profiles, scraped mirrors, parked domains, and unrelated same-name businesses remain distinct candidate types. HTTP 200 and a similar name are insufficient.

## Website states

Use `verified_active`, `verified_broken`, `social_only_observed`, `not_found_after_bounded_search`, `unresolved`, and `blocked`. “Not found” records the exact search procedure and sources attempted. Only direct business confirmation can justify a stronger “business confirms no website” claim.

Website creation need is unknown when discovery is unresolved. An existing active website may still have repair, conversion, content, or marketing opportunities.

## Deep crawl policy

The selected target is the `deep` profile in the [search and deep-crawl plan](search-and-deep-crawl-plan.md): start at eight global outbound requests in flight and adapt toward 32 after profiling; inspect 8 → 20 → 50 useful HTML pages per verified business domain when new relevant evidence continues to appear. Domain-wide allowances cover all branches together. Unfamiliar hosts retain one active request and at least two seconds between starts; documented source-specific limits override defaults.

Deep-profile ceilings are 50,000 total outbound requests, 8 GiB transfer, 20,000 business HTML responses, 1,000 catalog responses, and 500 SearXNG query-page calls per day. Every sublimit sits inside the global request/byte cap; search fan-out and browser assets count too. Bootstrap limits remain available for constrained machines. These are unmeasured planning ceilings, not performance claims. HTML retains a 15-second response deadline, three redirects, and a 2 MiB decoded-body cap; datasets/documents have explicit format-specific bounds.

Prioritize homepage, contact, relevant services, locations, service areas, prices, dated announcements, case studies, and booking/quote landing pages. Use sitemap/navigation traversal, selective public document parsing, duplicate/trap detection, and rendered inspection to improve useful coverage. Do not submit forms, book appointments, create accounts, download media libraries, or perform intrusive security tests. A browser may inspect a button's target without completing its transaction.

Retry transient network/5xx failures at most twice with jitter and bounded backoff. Honor Retry-After, pause a host after repeated 429/403 results, and do not evade blocks. Cache robots decisions with a bounded expiry; on ambiguous robots retrieval failure, defer access rather than assuming permission. [Robots Exclusion Protocol](https://www.rfc-editor.org/rfc/rfc9309)

## Evidence and freshness

Each observation needs a source URL/record ID, fetch time, source publication time when known, content hash, language, extractor version, evidence span or technical measurement, and a status: observed, inferred, contradicted, or unknown. Repeated syndicated text is one evidence cluster, not several independent confirmations.

Proposed refresh windows: active buying request 7 days or its stated deadline; website defect/contact route 14 days; site identity 30 days; slow-changing business attributes 90 days. Recheck the primary claim and contact route before a sales action, ideally within 72 hours. Expired evidence becomes stale and may lose queue eligibility.

Preserve capture timestamps separately from event dates. A newly fetched old hiring post is not a new growth signal. Store changes and contradictions; do not overwrite the historical evidence used in past predictions.

## Signal dictionary

| Signal group | Examples | Interpretation limit |
|---|---|---|
| Digital need | Broken quote link, unreadable mobile navigation, missing relevant service explanation | Needs a relevant service and validated identity |
| Activity | Current opening hours, dated business updates, active service pages | Evidence of activity, not audited revenue |
| Timing/intent | Explicit supplier request, expansion announcement, first-party request | Classify whether it concerns buying, selling, hiring, or historical activity |
| Capacity proxies | Branch count, published service prices, team information | Never turn proxies into asserted revenue or budget |
| Contactability | Public business email, business phone, usable contact route | Deliverability and permission are separate; DNS/MX does not prove mailbox delivery |
| Negative evidence | Closed, good existing solution, recent rebuild, refusal, owner outside target | Must be considered alongside positive evidence |
| Unknowns | No accessible site, sparse source record, unsupported language | Missingness is a feature and review reason, not a bad-business label |

## Acceptance

Audit a random sample as well as the top-ranked records. Report identity precision, official-domain precision, duplicate rate, evidence support rate, source freshness, unresolved rate, and per-region coverage. A source outage must increase unknowns, not generate a sudden population of high-need leads. No current source has been imported or validated in this planning task.
