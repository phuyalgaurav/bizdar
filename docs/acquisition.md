# Acquisition, identity, and evidence

[Starter](starter.md) gives the system map. Acquisition scope comes from the
[mission](../config/discovery/mission.v1.json),
[source policy](../config/discovery/source-policy.v1.json), and
[catalog roots](../config/catalog-bootstrap/roots.v1.json).

## Import pipeline

`bizdar discover` invokes the coordinator in
[pipeline.py](../src/bizdar/discovery/pipeline.py):

1. Freeze mission, policy, configuration, and processing recipe as artifacts.
2. Run the Go catalog frontier over permitted CKAN, STAC, DCAT-style JSON, or bounded RDF/XML metadata. Commit durable checkpoints and resume pending previews rather than dropping them on timeout.
3. Check source permission and supported distribution/schema before downloading.
4. Validate CSV, JSON, RDF/XML, or XLSX with versioned mappings. Quarantine malformed or contradictory rows; do not guess missing identity fields.
5. Enqueue immutable ingestion packets and replay their source/mapping/policy context before lease-fenced publication.

Already queued ingestion drains before new catalog work. Preview cursors and
policy hashes allow incomplete work to resume and reviewed policy changes to
reconsider retained metadata. Source-scoped IDs make repeat imports idempotent.
A committed source record is inventory with unresolved website identity.

| Reviewed source family | Important import rule |
|---|---|
| Ontario licence/registration data | Retain public business fields, require supported status/expiry, reject individual-person files. Literal website `N/A` means missing metadata only. |
| Ontario licensed meat plants | Import the complete reviewed CSV, preserving plant IDs and public phones; derive country only from consistent Ontario/postal/source evidence. |
| York Region business survey | Complete stable-ID partitions under the publisher's licence. Declared URLs remain candidates for current identity checks. |
| Brampton employer census | Complete GUID partitions under the publisher's CC BY declaration; require its operational flag and consistent locality/postal fields. |
| Strathcona business directory | Sixteen complete GUID partitions under the county's Open Government Licence; request only scoped business fields and require consistent retained coordinates for Canadian coverage. |

Only exact reviewed metadata, origins, fields, and mappings are admitted. A catalog
listing, HTTP 200, publisher status flag, or recent service edit time does not
prove permission, current trading, or a website gap. Old recipes retain their
original serialized rules. Acquisition/identity still use the local commissioning
writer; fully restricted producer deployment remains open.

```sh
uv run --extra intelligence bizdar discover --pages 24 --previews 8 --jobs 8
uv run --extra intelligence bizdar research --businesses 6 --ram-gb 16 --workers 8
```

These commands consume real shared allowances. Append `--runtime-root` to reuse
an existing private runtime from another checkout.

## Transport and durable progress

[internal/fetch](../internal/fetch) rejects private/special destinations, unsafe
schemes/ports, credentials in URLs, mixed DNS, and unapproved redirects. Responses,
decompression, navigation, and artifact writes are bounded. It enforces shared
per-host spacing/cooldowns, domain-page stages, and SQL request/byte/kind budgets
before dispatch. Uncertain reservations remain charged after interruption.

Host admission stores at most 10,000 entries. At capacity it reclaims valid expired
records or never-dispatched entries only while their host mutex is idle. Claimants
verify the opened mutex still matches its filesystem entry before dispatch. The
v2 upgrade requires all outbound slots idle; active requests and future provider
holds remain protected. SQL spending and domain-page usage are separate ledgers.

Durable catalog/static-web modes in [cmd/bizdar-crawl](../cmd/bizdar-crawl) bind
inputs, budgets, recipes, navigation, events, and attempt history. Checksum/lineage
replay and SQL lease fences reject stale publication. An interrupted request may
repeat without refunding uncertain spending. Static capture does not execute
JavaScript, submit forms, or enforce robots directives; source permission and
transport restrictions are separate controls.

## Business and website identity

[research.py](../src/bizdar/discovery/research.py) first replays current proof
without renewing its age. Otherwise it checks a registry-declared URL or searches
through private SearXNG. Captured owned-name evidence must match either the exact
registry-supplied host or a supported full registered phone. Phone normalization
covers CA/US, GB, and AU. Numbered legal names, guessed aliases, snippets, and
directory mentions cannot establish a company's official site.

Candidate selection prioritizes declared URLs, full phones, then business titles.
Known directory profiles are not company websites. Embedded company links remain
candidates and counterevidence even when their capture fails. Explicit legal/
operating aliases are parsed; initials and unrecorded aliases are not invented.
Publication rechecks source, identity revision, bytes, expiry, suppression, and lease.

Missing-website findings use separate proof. An explicit supported directory
field must match registered name/phone/country and pass a complete counter-search.
Search-only findings require complete name and phone searches with independent
provider coverage. Every raw result is checked, including results outside the
capture shortlist. Partial results, a possible company domain, stale or unfunded
responses, and a missing provider hold qualification. A missing registry column
alone establishes nothing. See [qualification](operations/continuous-research.md#qualification).

## Search reuse and accounting

[search_cache.py](../src/bizdar/discovery/search_cache.py) reuses exact queries
only after replaying immutable inputs/bodies, actual Go parser output, engines,
timestamps, and settled SQL accounting. Complete results last at most 24 hours;
partial/unknown completion lasts at most 15 minutes. Reuse neither renews evidence
nor refunds spending. Historical proof versions retain their original coverage.

SearXNG uses explicit Brave/DuckDuckGo engines. The pinned bounded profile permits
one request per engine, 2 MiB raw/decoded bodies, 64 KiB headers, no redirects or
engine retry loop, and a 512 KiB local JSON envelope. Overflow is an error. New
two-engine v2 captures conservatively reserve two requests and 6.5 MiB plus the
oversize-detection byte; old v1 receipts retain their original 18 MiB accounting.
Upstream wire size is unknown, so local JSON size is not substituted for traffic.

Provider errors create shared durable holds. Default protection delays are an
hour for CAPTCHA, 15 minutes for rate limits, and 24 hours for denial; recognized
reCAPTCHA/Cloudflare errors retain longer holds. These normalized-error fallbacks
are not measured Retry-After headers. Cached scheduling hints never extend them.

The anonymous Exa fallback admits at most 40 attempts per 24 hours, reserves its
full bounded allowance, and retains original MCP bytes/accounting. Denials hold
the endpoint for at least 24 hours, honoring longer Retry-After. It may discover a
positive company site. Current directory proof may pair complete Exa and Brave
captures, with matching query context and original earliest expiry; Exa never
counts as DuckDuckGo. No quota reset, signup, or unbounded fallback is automatic.

## Evidence interpretation

[evidence/extract.py](../src/bizdar/evidence/extract.py) extracts bounded HTML,
text, JSON, and PDF text with offsets, capture lineage, missingness, and hashes.
Exact duplicate text contributes one observation while retaining provenance.
HTML link/form/heading counts do not establish visual quality, accessibility,
rendered visibility, or a broken user journey.

[Continuous research](operations/continuous-research.md) explains HTTP audits and
qualification. [Runtime contracts](runtime-contracts.md) defines queue, artifact,
and spending invariants; [local runtime](operations/local-runtime.md#limits-and-troubleshooting)
describes operating limits.
