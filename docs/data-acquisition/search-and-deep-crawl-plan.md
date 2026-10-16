# Self-hosted SearXNG search and deep business crawling

**Selected design: 16 October 2026. Status: documentation, not a running service.** Use **IFM/K2-Type-0.9B** for typed model decisions and **self-hosted SearXNG** for web search. Combine search with direct STAC/CKAN/DCAT discovery; catalog APIs and web search supply complementary coverage.

The crawl objective is maximum useful public-business evidence within measured resources and source access rules. Increase breadth, follow relevant site structure deeply, inspect rendered journeys, and refresh changes. Authentication bypass, CAPTCHA evasion, exploit probing, sensitive-data harvesting, and disruptive request floods are outside this lead-generation design. A blocked page remains blocked/unknown while other sources progress.

## Search deployment and configuration

Run a private SearXNG instance on existing resources. Pin its source revision or image digest and record its AGPL license/notices. It is a separate service alongside PostgreSQL and the K2 runtime; its metasearch results still depend on upstream engines and their access limits. Self-hosting removes a mandatory paid search API, not upstream outages, blocking, or hardware cost. [Project/license](https://github.com/searxng/searxng), [installation](https://docs.searxng.org/admin/installation-searxng.html).

Use its documented `/search` HTTP endpoint with JSON explicitly enabled under `search.formats`; disabled formats can return 403. Select engines, language, and pagination according to the installed revision. Search syntax and time filters are not supported identically by every engine. Treat result ordering as discovery evidence, not a measured business ranking. [Search API](https://docs.searxng.org/dev/search_api.html).

Configuration requirements:

- Bind to loopback or an authenticated private network. The base URL is trusted runtime configuration, never a URL supplied by fetched content. Public crawling retains its private-address prohibition; a dedicated internal-service client reaches the configured local search and model endpoints without allowing arbitrary local targets or redirects.
- Enable only a reviewed set of accessible engines requiring no paid API key, purchased proxy, trial balance, or subscription. Start with at most three engines per query, chosen by actual useful coverage/availability. Do not claim that a named engine will always remain accessible.
- Cap search jobs, pagination, engine fan-out, timeouts, and outbound connection pools. Preserve engine suspension/backoff on 429, CAPTCHA, or access denial. Disable automatic proxy/source-IP rotation and immediate retry storms; schedule a later bounded recheck instead. [Search settings](https://docs.searxng.org/admin/settings/settings_search.html), [outgoing settings](https://docs.searxng.org/admin/settings/settings_outgoing.html).
- Keep incoming instance protection distinct from upstream throttling. The documented SearXNG limiter uses Valkey. If enabled, include Valkey in the local service/dependency manifest and configure access for Bizdar's private client. A private caller must not be mistaken for a public interactive browser or create unthrottled upstream work. [Limiter](https://docs.searxng.org/admin/searx.limiter.html).
- Load runtime secrets from ignored environment/local files; examples use descriptive placeholders. Disable unnecessary image proxying, favicons, and ancillary fetches unless counted and needed.

These are configuration requirements, not a complete deployable `settings.yml`; validate exact keys against the pinned release rather than copying an untested configuration.

## Automatic query families

| Search family | Examples of the intent | What happens to results |
|---|---|---|
| Dataset/catalog discovery | Geographic business registers, establishment lists, active premises, downloadable entity inventories | Discover catalogs/distributions, inspect metadata and samples, apply admission/mapping gates |
| Official website resolution | Business name plus known city/address/phone fragments | Corroborate identity; keep directory, social, parked, and official-site candidates distinct |
| Sector/market expansion | Sector/service synonyms plus supported cities and service areas | Add unresolved candidates and market coverage probes; do not fabricate missing identity fields |
| Buying/timing evidence | Explicit requests for website/marketing suppliers, public procurement notices, expansion/reopening announcements | Validate date, buyer identity, live deadline, service relevance, and whether the page requests or sells services |
| Targeted gap investigation | Already discovered business plus relevant service/booking/location concepts | Find public routes and counter-evidence; distinguish inaccessible from absent |

Python generates queries from versioned templates and observed vocabulary. K2 selects relevance, buyer-versus-seller intent, field semantics, and evidence sufficiency from supplied options. It does not invent URLs or generate arbitrary tool code. Record the template, normalized query, locale, requested engines, page, response hash, received result URLs, engine attribution when available, errors, and model/config revisions.

Cache by query + locale + engine configuration + pagination. Initial TTLs are seven days for slowly changing catalog queries and 24 hours for website/timing queries; explicit freshness requirements can shorten them. Reuse captured responses for replay. A snippet is a discovery hint: fetch and validate the underlying page before promoting a claim. An empty result or failed engine never proves a business lacks a website.

## High-coverage crawl strategy

1. **Discover structure:** inspect robots and advertised sitemaps, public navigation, structured data, canonical/hreflang links, relevant site search results, and pagination. Stream large URL lists and keep the most useful frontier entries instead of loading an entire index into memory.
2. **Expand relevant routes:** contact/about, services, locations/service areas, quotation/booking landing pages, prices, case studies, dated news, and public supplier requests. Traverse linked public pages to a normal depth of four; treat off-site platforms as separate origins with their own policy, identity, and budgets.
3. **Escalate by information gain:** begin with eight useful pages, expand to 20, then up to 50 HTML pages per verified business domain per refresh when new supported claims, relevant routes, or location identities keep appearing. This replaces the old universal five-page limit. Stop early after two five-page batches add no relevant nonduplicate evidence. Multi-branch sites need a domain-wide cap so one corporate website cannot receive a fresh allowance for every branch.
4. **Render selectively:** render evidence-bearing pages when static HTML cannot resolve a material question. Inspect navigation, public contact/quote affordances, and mobile layout. Cache/deduplicate scripts and assets; block nonessential tracking/media. Interaction may expose public content but must not send messages, submit forms, book, purchase, or trigger state changes.
5. **Inspect useful documents:** optionally parse up to five linked public business PDFs per domain, each at most 8 MiB and 25 pages, in a resource-limited parser. Prioritize service brochures, location information, and relevant dated notices. Do not accumulate unrelated document archives or retain unnecessary personal details.
6. **Prevent traps:** detect calendars, faceted combinations, repeated path/query patterns, infinite pagination, soft 404s, and near-duplicate content. Preserve meaningful query/version parameters while preventing combinatorial expansion. Internal links and sitemaps do not override access rules.
7. **Refresh incrementally:** use conditional requests where supported, content/semantic hashes, source update signals, and claim-specific freshness. New relevant changes receive attention before unchanged boilerplate.

K2 evaluates compact evidence packets after extraction, including negative evidence and unknowns. Source novelty is measured by new usable entities or supported claims, not page count. More pages can improve evidence coverage but cannot by itself establish buying intent, private revenue, or conversion probability.

Domain stage ceilings count attempted HTML document fetches, including duplicate/error attempts and retries, rather than only successful useful pages. Browser subresources and sitemap/robots requests have their own counters inside the shared global budget. Cache hits reuse existing artifacts without spending a fresh network allowance. Retain search captures under the evidence-retention policy; a cache freshness TTL does not require indefinite storage for replay.

## Resource profiles

This table is the canonical profile definition, superseding the earlier universal five-page/5,000-page defaults. Limits are proposed ceilings to test on the selected hardware, not measured capacity or permission to exceed provider limits. Default target is `deep`; start at its low concurrency and increase only after resource/error checks pass. Use `bootstrap` for compatibility tests and constrained machines.

| Resource | Bootstrap | Deep target |
|---|---|---|
| Concurrent outbound requests across the stack | 8 | Start at 8; adapt up to 32 |
| Unfamiliar business host | One active request, at least 2 seconds between request starts | Same; higher rates require documented host permission/profile |
| Total outbound requests/day | 10,000 | 50,000 |
| Total transfer/day | 2 GiB | 8 GiB |
| Business HTML responses/day | 5,000 | 20,000 |
| Catalog metadata/API responses/day | 500 | 1,000 |
| SearXNG query-page calls/day | 100 | 500, starting at 100 during commissioning |
| Concurrent local search calls / engines per call | 1 / at most 2 | 2 / at most 3 |
| Browser pages active at once | 1 | Start at 1; at most 2 after profiling |
| Business HTML pages per verified domain/refresh | 8 | Progressive 8 → 20 → 50 |
| Pending frontier entries per mission | 20,000 | 100,000 with bounded priority and expiry |
| Retained evidence artifacts | 20 GiB cap | 40 GiB cap only if existing disk permits |

All sublimits sit inside the global request/transfer limits, including retries, redirects, robots, browser assets, engine requests, and range reads. HTML uses a 15-second response deadline, three redirects, and a 2 MiB decoded-body cap. Larger allowed dataset/PDF formats have separate bounded parsers and transfer deadlines. Search page calls are not equivalent to outbound engine requests: one SearXNG call may make several provider requests.

Use a shared egress/budget layer and telemetry for Go, browser traffic, range reads, and SearXNG's upstream traffic. A transport pool limit inside SearXNG does not enforce a cross-process budget. HTTPS CONNECT accounting can bound connections and transferred bytes but cannot claim exact HTTP request counts inside encrypted reused connections; exact request accounting requires a tested engine-transport hook or equivalent instrumentation. Until exact accounting exists, admit only tested engine adapters with conservative per-query reservations, disable their immediate retries/extra fetch features, and stop at reserved caps. Label accounting conservative rather than exact. Defer adapters whose maximum work cannot be bounded; do not silently exclude search from the global budget.

Raise global concurrency one step at a time only when latency/error rate, host backoff, disk, memory, database leases, and K2 queue age remain acceptable. On pressure, halve concurrency and postpone expensive rendering/deep passes. Daily budgets do not auto-increase. Independent hosts provide breadth without concentrating load on one small business site.

## Failure behavior and acceptance

If search is unavailable, continue catalog-based acquisition and cached results; queue unresolved web searches with reasons. If K2 is unavailable, continue deterministic discovery/ingestion paths already validated by rules, mark model-dependent work pending, and do not replace it with GLiNER/Laya or guessed scores. Bounded queues prevent infinite accumulation.

Demonstrate a fresh database through self-hosted search and direct catalogs to resolved businesses and provisional K2-backed ranks. Separately show catalog continuation during a search outage and pending model work during a K2 outage. Test JSON format disabled, partial engine failure, empty results, poisoned snippets, pagination loops, engine fan-out accounting, host backoff, sitemaps, JavaScript-only evidence, duplicate branches, and opt-out persistence.

Compare the eight-page baseline with progressive 20/50-page crawling at matched budgets. Report useful entity/claim yield, official-domain precision, supported-claim precision, bytes/requests, K2 time, additional actionable opportunities, and duplicate/unknown rates. Deep mode is justified by better usable evidence at acceptable cost; no accuracy or throughput result is claimed by this plan.

## Three-person handoff

- **A owns** the SearXNG client, query/frontier logic, engine health interpretation, upstream budget integration, and Go crawl escalation.
- **B owns** K2 serving/adapters, evidence extraction, rendered-page analysis, and model/rank evaluation.
- **C owns** SearXNG/Valkey process packaging and private access configuration, PostgreSQL migrations, service health/telemetry views, and combined acceptance tests.

C maintains the runtime SearXNG configuration; A proposes engine/query requirements, and B consumes captured evidence. This preserves the [three-person ownership boundaries](../implementation/three-person-delivery-plan.md).
