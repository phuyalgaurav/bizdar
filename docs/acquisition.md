# Acquisition, identity, and retained evidence

Read [starter.md](starter.md) for the system map. The source configuration is
[mission.v1.json](../config/discovery/mission.v1.json),
[source-policy.v1.json](../config/discovery/source-policy.v1.json), and
[catalog roots](../config/catalog-bootstrap/roots.v1.json).

## Acquisition stages

Preview progress and completion are bound to the current source-policy hash.
When a reviewed rule changes, the coordinator replays already committed catalog
metadata under the new policy instead of permanently skipping an earlier held
source. The current direct Belfast catalog identifies Belfast City Council as
publisher; its rule is distinct from the older UK catalog's OpenDataNI record.
Both require the declared OGL licence and the approved distribution origin.

The licensed-meat-plant rule additionally restricts approval to the complete
Ontario registry CSV URL; its overlapping animal/subset exports are not separate
business inventories. The reviewed Windows-1252 bilingual schema uses mapping v5,
preserves plant IDs/public phone fields, and derives Canada only from Ontario
province, a valid Ontario postal code and Canadian source coverage. Missing or
contradictory country evidence is quarantined. A missing website column makes no
absence claim. Older mapping recipes keep their original serialized shape and
country-derivation rules.

`bizdar discover` runs the coordinator in
[pipeline.py](../src/bizdar/discovery/pipeline.py):

1. Freeze the mission, policy, configuration, and processing recipe as artifacts.
2. Run the Go catalog crawler against bounded configured roots and permitted
   linked catalogs. CKAN, STAC, DCAT-style JSON, and bounded RDF/XML have adapters.
   By default, commit one durable catalog checkpoint per invocation and preview
   its new events immediately. The frontier resumes on the next invocation;
   `--pages` bounds the cycle, while `--catalog-jobs` bounds this batch. Use
   `--catalog-jobs 0` to run the whole frontier at once.
   Committed probes remain pending until their previews reach ingestion. Bounded
   preview batches retain a candidate cursor and skip already admitted captures;
   a timeout cannot silently discard the remaining distributions.
3. Check explicit source policy before previewing a supported distribution.
4. Validate and map supported CSV, JSON, RDF/XML, or XLSX through versioned rules.
   Catalog metadata and an HTTP 200 alone establish neither permission nor valid
   business rows. Unsupported mappings remain held rather than guessed.
5. Enqueue immutable ingestion packets. The Python ingestion worker replays the
   original source, mapping, policy, and mission before publishing source releases,
   source records, business identities, and locations under the active lease.
   Already queued ingestion is drained before new catalog requests.

Source-scoped identities make a repeated import idempotent. Source/business
records retain original provenance and meaningful operating status. They start
with unresolved website identity. Direct acquisition and identity writers still
use the local commissioning administrator; deployment through fully restricted
producer interfaces remains unfinished.

```sh
uv run --extra intelligence bizdar discover --pages 24 --previews 8 --jobs 8
uv run --extra intelligence bizdar research --businesses 6
```

Append `--runtime-root /path/to/existing/runtime` to reuse a private runtime. These
commands can make real public requests and consume the shared allowance.

## Transport and recovery

[internal/fetch](../internal/fetch) owns network safety and admission. It rejects
private/special destinations, unsafe schemes/ports, credentialled URLs, mixed
DNS, and unapproved redirect destinations. Responses and decompression are
bounded. Per-host admission, cooldown/backoff state, global SQL budgets, and
shared domain allowances limit transport before dispatch. Shared host admission
keeps at most 10,000 host entries. At capacity it reclaims only expired, valid
records or never-dispatched entries whose host mutex is idle. A waiting claimant
must verify that its opened mutex still matches the current filesystem entry
before admission. Future provider holds and active requests remain protected;
SQL and domain-page usage are separate and unchanged. The v1-to-v2 lock upgrade
requires every outbound slot to be idle and preserves existing deadlines.
Artifact headroom is
checked before allowance is spent and again when bytes are published.

The configured domain stages are 8, 20, and 50 attempts. A stage is an admitted
ceiling, not a promise to inspect every page or automatic permission to escalate.
The identity capture input currently uses the eight-attempt baseline.

`cmd/bizdar-crawl` also exposes durable catalog and static-web queue modes:
`--enqueue-cycle` / `--work-jobs` and `--enqueue-web-cycle` / `--work-web`. Use
`go run ./cmd/bizdar-crawl --help` for exact inputs. Their checkpoints bind
immutable mission/input/budget/recipe references, navigation frontier, committed
events, and attempt history. Replay validates lineage and checksums before
continuing. Expired workers cannot publish a successor. An interrupted HTTP
attempt can repeat; uncertain reservations remain charged.

Static navigation follows a bounded same-domain link set. The production
collector does not render JavaScript, submit forms, or implement a general browser
crawler. Current direct capture does not enforce robots directives; source-policy
approval and transport restrictions are separate implemented checks.

## Identity research

[research.py](../src/bizdar/discovery/research.py) first attempts to replay
current retained identity proof. Reuse preserves the original capture and expiry.
It is recorded separately from new corroboration.

Otherwise, a searchable trading name produces an exact query through fixed-origin
SearXNG with explicit Brave and DuckDuckGo engines. Search candidates are inspected
through the Go transport. [identity.py](../src/bizdar/discovery/identity.py)
requires a full supported registry-phone match and a matching ownership
declaration from `og:site_name`, qualifying own-site organization JSON-LD, or
copyright text. Numbered legal names without usable trading names and directory
matches do not establish an official site. Current phone normalization supports
CA/US, GB, and AU; this is not arbitrary-country identity resolution.

Known directory results can disclose a company website in their snippet text,
including a bare domain after a “Website” label. The worker reads the complete
bounded result set, retains the originating directory link, and prioritizes up to
ten deduplicated website capture candidates. A snippet never verifies identity;
the same registry-phone and captured ownership checks still apply. The v5 bounded
absence policy treats these links as counterevidence even when the linked capture
fails. Legacy findings also pass this current counterevidence fence before being
shown. Snippets without website links establish no absence on their own.

Broad gap discovery also preserves an exact matching iBegin listing URL in the
immutable research job, alongside a content-addressed original search report.
The worker replays that report's input, raw bytes, settled reservation and original
expiry before using the URL to choose a directory capture. Older queued discovery
checks recover their URL from the retained report without repeating the search.
This allows a listing omitted by the business-specific query to be inspected.
The captured name, full phone, country and explicit website field still have to
match; admission still checks the complete independent business-specific query.
A linked company website or incomplete search prevents an absence finding.

The v6 presence policy recognizes scoped PhonePages, CanadaPages, CanadaRegistry,
Nexdu, reverse-lookup and Kijiji profile URLs. It also recognizes named OGWA
directory PDFs and regional Westoba category indexes whose search title explicitly
identifies a business/company directory. Unknown paths and custom subdomains
remain unresolved. These describe the publisher, not a missing company website.
The publisher roles are supported by [CanadaRegistry](https://canadaregistry.ca/),
[Nexdu](https://www.nexdu.com/ca), [CanadaPages](https://www.canadapages.com/yt/cities/),
[reverse lookup](https://www.411reverselookup.ca/), [Kijiji](https://www.kijiji.ca/)
and [OGWA](https://ogwa.ca/); scoped profile templates are also retained in original
search captures. PhonePages currently returns a publisher error, so its classification
uses the retained business-profile URL/template, never that failed HTTP response.
Embedded company links remain counterevidence, including links in matching
association snippets. Directory proof v3 uses presence v6; proof v2 keeps presence
v5 and proof v1 keeps presence v3. Old findings never gain new publisher coverage.
Presence v7 keeps v6's publisher membership and permits complete, separately
captured Brave/DuckDuckGo responses for the same query. Directory proof v4 binds
both immutable reports and body paths, replays each original reservation, and
expires at the earliest original capture. The worker retains a scoped directory
capture while waiting at the other provider's actual cooldown deadline. One
provider, partial results, stale evidence or a possible company site still cannot
qualify an absence finding; no combined response or timestamp is synthesized.

Publication replays source fields, identity revision, artifact bytes, current
source policy, suppression, and lease state. A stale worker cannot turn a
previously inspected page into current proof.

## Search reuse and accounting

[search_cache.py](../src/bizdar/discovery/search_cache.py) reuses exact retained
queries only after checking immutable input/body bytes, original settled SQL
accounting, timestamps, engines, and output from the actual offline Go parser.
Healthy complete reports expire within 24 hours; partial or unknown engine
completion expires within 15 minutes. Indexing a report never renews its time.
Legacy recovery also checks the body reference bound by the original immutable
job result. A hit makes no new search request and does not refund old charges.

Upstream wire bytes are unknown. Search therefore retains conservative per-engine
request and byte charges; local JSON size is not substituted for upstream traffic.
New two-engine captures reserve 2 requests and 6.5 MiB plus one local oversize
detection byte. The pinned search-only image enforces 2 MiB raw/decoded bodies,
64 KiB headers and one application request per engine, with redirects and the
SearXNG retry loop disabled. The local JSON envelope is capped at 512 KiB. An
overflow is an engine error, never a truncated successful response. The Go caller
checks the bounded profile before reserving; a missing/older image does not spend
allowance or fall back to the old route. The guarded endpoint and captured JSON
both identify the profile.

Capture version `local-business-search-run-v2` binds these limits and charges.
Legacy v1 captures still replay with their original 18 MiB allowance and timestamps;
the logical query input/cache key is unchanged. No historical charge is refunded
or rewritten. The configured operating ceilings are described in the
[local runtime guide](operations/local-runtime.md#limits-and-troubleshooting). The
search-kind ceiling counts query pages separately from engine fan-out. Per-phase
preflight holds an unfunded query/capture; the SQL reservation remains authoritative
if another worker spends allowance after the preflight.

The image uses libcurl's [size enforcement](https://curl.se/libcurl/c/CURLOPT_MAXFILESIZE_LARGE.html)
plus bounded response buffers. Its startup tracker-list download is disabled;
provider URLs are retained without that optional tracking-parameter rewrite.

## Evidence interpretation

[evidence/extract.py](../src/bizdar/evidence/extract.py) converts retained HTML,
text, JSON, and bounded PDF into versioned normalized text. PDF extraction runs
in a bounded subprocess. Packets preserve text offsets, original artifact IDs,
capture times, official-domain/language context, and missingness. Exact repeated
text contributes one canonical observation while retaining repeated-capture
provenance. Near-duplicate fact resolution is not implied by exact deduplication.

HTML structure records source-level links, forms, fields, headings, images,
metadata, and related counts. These observations do not establish visual quality,
rendered visibility, accessibility conformance, or a failed user journey by
themselves. Incomplete coverage triggers unknowns/abstention rather than a fabricated
service need.

Customer-path measurement and daily publication are described in
[daily repair delivery](operations/continuous-research.md). Queue, artifact,
and spending invariants are in [runtime contracts](runtime-contracts.md).

Provider protection errors also update the durable shared host deadline. CAPTCHA
responses hold that provider for at least one hour; rate-limit responses for
15 minutes, and access-denied responses for 24 hours. Specific reCAPTCHA and
Cloudflare CAPTCHA errors retain seven- and fifteen-day holds. These are
conservative fallback delays from SearXNG's normalized errors, not measured
Retry-After headers. The gate applies across processes before another reservation
or query, including when every selected engine failed. Partial captures retain
the full conservative charge and remain ineligible as website-absence evidence.
Offline cache replay does not renew a provider cooldown.
