# Continuous research

This path runs acquisition, registry/site corroboration, customer-path HTTP audits,
current repair qualification, and bounded K2 assessment batches. Saved model ranks
admit candidates passing both the measured repair gate and model checks; see
[ranking](../ranking.md). Empty and unknown results remain visible as such.

Opportunities also includes **website build leads with placeholder homepages**. A short, corroborated
homepage must explicitly declare a site-wide pre-launch state in its title or
main heading, with no substantive product/service route offered. Forms, app
controls, embedded products, hidden navigation and fragment-based product routes
prevent automatic admission. Feature
announcements, thin JavaScript pages, failed captures and ordinary business
websites do not qualify from those signals alone. The original captured page is
available in the lead's details, alongside the concrete problem: the homepage
has not launched. Buying intent remains unknown. A missing directory field,
failed fetch or inconclusive search does not establish that a business has no
website or no digital presence, and does not qualify it for Opportunities.

These leads are separate from confirmed repair delivery and model-ranked service
assessments. Automatic scoring selects `website_creation` for a current
placeholder homepage and `website_repair` otherwise. Model-ranked research
publication requires both a supported assessment and the matching service's
current measured gap. Publication rechecks that gate after a queued job resumes.
An unknown model assessment does not become a ranked entry; no buying probability
is invented. The combined list is named “Website problem research”; historical
repair-only lists retain their original meaning. The live Opportunities list uses
`website-review-priority-v1`: confirmed customer-path failures first (more failed
categories/endpoints first), then explicit missing website fields, unlaunched
homepages, and search-only website findings. Original proof expiry orders equal
problem indicators; stable business IDs break remaining ties. Each business gets
one position, bound to its replayed proof reference. Expired findings disappear.
The API exposes this content-hashed `evidence_review` snapshot and its count
separately from saved K2 ranks. This is a research work order, with no invented
severity, buying intent or purchase probability. The API exposes
`confirmed_repair_count` and `website_build_review_count` separately. Build reviews
expire after one day and disappear on changed identity/source, suppression, or
failed evidence replay. Retained evidence never receives a fresh timestamp merely
because it was reviewed again. The ordinary score stage reviews up to 50 existing
corroborated captures per invocation without extra website requests.

Identity research uses a registry's explicit website when present, including
businesses without a registered phone. The registered domain and an owned name
must match; legal/operating-name labels are parsed as aliases. Otherwise the
independent registry-phone and owned-name rule still applies. Old identity proofs
replay their original policy version. Neither method establishes current trading
status or contact permission.

## Run bounded stages

From a configured source checkout with the private infrastructure already running:

```sh
uv run --extra intelligence bizdar research --businesses 6 --ram-gb 16
uv run --extra intelligence bizdar audit-sites --businesses 6 --ram-gb 16
uv run --extra intelligence bizdar deliver
uv run --extra intelligence bizdar score-sites --businesses 2
```

For a separate runtime, append `--runtime-root /path/to/existing/runtime` to each
command. Research and audit can make real requests through shared admission.
Delivery replays retained proof and uses the restricted worker's
`bizdar_publish_daily_delivery` function. Reader/operator roles cannot publish;
workers have no direct table-write grants. Acquisition/identity still use the
local commissioning writer, so their restricted deployment gate remains open.

## Audit and qualification

The audit checks the verified entry and at most two offered same-site customer
links. It retains link source, target/final URL, source HTML, complete transport
reports, times, request IDs, and response evidence. External, credentialled,
parameterized, destructive, and explicitly hidden links are excluded. Ordinary
sites use their home entry; verified Wix path-based sites preserve the exact
entry path. Older manifests replay their original version's selection.

A current repair prospect requires:

- Current replayed registry/site identity, source fields/release/policy, identity
  revision, supported context, and unexpired evidence.
- No applicable suppression or closed/disputed operating state.
- Separate complete 404/410 observations of the same final endpoint, at least
  two seconds between responses, with different final request reservations.
- Shared-ledger reconciliation for every contributing fault hop and at least one
  reachable checked path retained as context.
- Exact replay of the immutable audit and measurements.
- All known offered customer-action paths checked and repeatedly missing. A
  reachable customer path, offered phone/email link, or unchecked alternative
  prevents automatic target qualification. Forms and external contact routes also
  remain unverified alternatives. Technical faults remain inspectable
  even when the business is excluded from Opportunities.

Aliases reaching the same missing endpoint count once. Transport failures,
rate limits, access denials, and incomplete transfers remain inconclusive.
A later 200 is counterevidence. HTTP reachability does not prove form submission,
rendered visibility, business impact, or lost revenue. Buying intent stays unknown
and purchase probability null. Ordering is defined in [ranking](../ranking.md).

Fresh reusable reports preserve original timestamps; replay does not renew proof.
Unchanged source/recipe inputs can enter a new identity-research job after one
day. Current pending/running jobs retain their retry deadlines and are never
duplicated merely because a day passed. Each refresh has a content-addressed UTC
day in its input, while old job inputs still replay without that additive field.
Expired placeholder leads receive refresh priority, followed by never-checked
and least recently researched businesses. Within each priority band, intake
interleaves registry-supplied websites with phone/search candidates. Refill
accounts for both lanes already occupying the bounded queue, so waiting searches
cannot consume every new slot while direct website checks remain untouched.
The controller reserves two batches per lane: at most 100 direct-site jobs and
100 phone/search jobs pending or running. A full search lane cannot block
admission into an available direct-site lane. New jobs still interleave within
their research priority, and each admission pass keeps its original batch limit.
This adds no active workers and preserves old attempts, reservations and retry
deadlines. The direct intake API retains its original one-batch default.
Website capture uses the selected runtime profile's largest domain-page stage:
8 for bootstrap and 50 for the bundled deep profile. The durable domain counter
still advances through 8, 20 and 50 without resetting previous attempts. SQL
allowances, registrable-domain grouping and per-host spacing continue to apply.
One deferred search no longer stops the ready-work pass. Its claim keeps the
original provider deadline while workers continue with other ready jobs, including
cached identities and direct sites. A pass stops at its result quota, an empty
ready queue, a resource hold, or three times the batch size in deferrals. With
`--no-wait`, the coordinator returns after draining ready work rather than sleeping
for a blocked provider.
When the combined query is deferred, identity discovery tries DuckDuckGo and then
Brave separately through the same Go admission and accounting path. The selected
request and engines remain in the immutable search lineage. If both are held,
discovery is rescheduled for the earlier provider deadline; each provider's actual
gate remains authoritative. A single-provider response may find a site for normal
name/phone corroboration; it cannot establish website absence by itself. Directory
proof v4 can use separately funded, complete Brave and DuckDuckGo captures of the
same business query. Each original response must remain fresh and pass replay;
all raw results still undergo the company-site counterevidence checks. If the
second provider is held, the fenced job retains its directory capture and retries
at that provider's real deadline, without refetching or renewing the listing.
Partial results and a missing provider remain ineligible. Resource holds propagate.
Name matching introduced in identity v3, presence v8 and directory proof v5 reads
explicit operating/trading aliases joined to a legal suffix, such as `LTD.O/A`,
and separates joined words such as `WellDrilling`. It does not guess business
aliases or expand initials. Historical versions retain their earlier name/query
semantics, including independent-provider coverage. Full phone matching, scoped
directory fields and all raw company-site counterevidence remain required.
When both original search providers are held, a validated registry business with
a public phone can use the anonymous Exa MCP fallback for positive site discovery,
including when no directory hint exists. An Exa-first directory capture still
needs the independently funded Brave counter-search; a held counterpart leaves
the job pending at its actual deadline and preserves the original capture age.
The native Go transport allows one fixed HTTPS POST, a 512 KiB response and 64 KiB
headers, with no redirects, credentials or automatic signup. It keeps original
MCP bytes with the parsed results, reserves the full 3 MiB allowance and validates
the same SQL lineage on replay. A durable private quota admits at most 40 attempts
per 24-hour window, including uncertain attempts; provider denial/rate limits
hold that endpoint for at least 24 hours and honor longer Retry-After values.
This finite free fallback does not promise continuous unlimited search. Its
parser preserves horizontal rules inside page text instead of mistaking them
for provider result headers. Malformed headers and incomplete envelopes still
fail closed; all later results and embedded website links remain available for
counterevidence. Existing failed receipts keep their original conservative
charges and cannot be retroactively treated as settled captures. Its
results never count as DuckDuckGo. Historical proof versions through v5 retain
their original provider requirements. Directory proof v6 / presence v9 can pair a
complete, independently funded Brave response with Exa for the same business
query when DuckDuckGo is held. Every raw result and embedded company link remains
counterevidence; the captured explicit missing field, registry phone, two matching
listing publishers and original earliest expiry are still required. Missing,
partial, unfunded or mismatched responses cannot qualify a finding.
Fresh gap-discovery queries and retained priority hints focus on businesses that
have never qualified. Previously qualified businesses remain eligible for ordinary
identity refresh; their source evidence, suppression state and original expiry
are not changed. Republishing or requalifying an old business is not a new lead.
Presence v10 / directory proof v7 additionally recognize numbered Openbiz
`industry`, `region` and `general` profile paths only when the result explicitly
names its Canadian company-directory publisher, plus scoped Canada411 business
search paths. Canada411 shares the YellowPages publisher identity for coverage
counts. Arbitrary roots, custom subdomains, unknown paths/query parameters and
embedded company links remain counterevidence. This classifies a publisher only;
Openbiz registration, financial and missing-website claims are not imported as
business facts or used in place of the captured iBegin field and registry phone.
Historical proof versions retain their old publisher membership.
Gap discovery can also fall back to anonymous Exa when both original providers
are held. Its results only choose registry-matched businesses for research; they
cannot qualify a lead. The same quota, host holds, funding and immutable replay
apply. Business-specific absence proof still needs complete independent coverage.
Discovery looks up registered names and full phones before broad city/trade
queries, prioritizing businesses without a recent identity outcome. A matching
directory snippet may omit the website field and still select a page to capture.
An explicit positive or ambiguous website field is not a missing-website hint.
The actual captured missing field and complete counter-search remain mandatory
for qualification. Existing query history, capture age and expiry are retained.
Workers remember explicit Go host-cooldown reports in a bounded process-local
cache, scoped to the egress state directory, search origin and provider set.
They check retained query results first; otherwise a known hold avoids another
process launch until its original deadline. These scheduling hints contain no
business evidence, never extend a deadline, and clear on restart. Actual requests
still pass Go admission and the shared ledger.
If a capture process returns no usable acquisition report, only that identity job
retries; other ready businesses continue. Uncertain reservations stay charged.
Audits retain the previous proof and record an unavailable report as a transport
hold, never a new website fault or an expiry renewal. Unexpected programming
errors still hold the controller rather than becoming negative evidence.
Website captures prioritize registry/directory-supplied URLs, matching full phones,
then matching business titles. At most one unbound host is kept as a fallback for
generic titles. Reviewed profile paths on Canadian Business Phonebook, The Local
Business Directory and City Business Listing are skipped as website candidates,
so research does not follow the publisher's About/Contact pages. Embedded company
website links remain candidates. These capture-only roles do not change historical
absence policies: all raw results, including skipped hosts, remain counterevidence.
For an untrusted search URL, contact-page expansion stops if the captured page
has no matching ownership declaration. Registry/directory-supplied website URLs
retain normal expansion, and a matching owner with a missing phone can still
reach its contact page. Redirects to recognized directory profiles stop expansion.
Previously unresolved zero-capture records retain preference only within the
revisit band; they cannot outrank never-checked businesses. An expired placeholder capture cannot
reuse its longer-lived identity to avoid making a real new website capture.

Before ordinary intake, up to two Canada/Ontario directory queries look for
explicit missing-website snippets. The initial plumbing and well-drilling scopes
advance to city/trade scopes derived from the current registry. Declared Ontario
cities or the bounded Ontario-postal address shape choose search scopes only;
they do not assert location or qualify a lead. Completed scopes are skipped until
the original response expires, and live hints remain queued across batches.
An unchanged registry capture or identity-check progress does not restart the
rotation. The original query age also survives a changed source cohort: fresh retained
responses, including former zero-match responses, are re-matched against current
registry phone indexes. Towns with unassessed records get scope priority; the
reviewed plant registry supplies a meat-business scope. Missing city information
does not prevent ordinary research. Only
an unambiguous registry name and full-phone match gets queue priority. The snippet
does not qualify a lead: the worker still captures the scoped directory field and
checks the complete business-specific search. Queries use the same SearXNG cache,
SQL allowance and host cooldowns. An unavailable hint search leaves ordinary
research available. The reviewed N49 `/biz/` pages are treated as directory
profiles; other N49 paths and unknown company hosts still block absence claims.
Presence v3 and explicit-directory v1 proofs retain their historical replay rules.
An unfunded or never-dispatched capture emits a hold without replacing the current
site observation. Completed audits can still be qualified before the controller
reports the remaining resource hold. A newer actual contradictory/inconclusive
audit, changed identity/source, suppression, or expiry can invalidate current proof.

Research intake counts existing pending/running jobs for the current recipe
in each lane before adding work. A full lane cannot accumulate another batch;
the independent lane may still accept work within its own bound. Deferred search
reports retain their actual retry time;
the controller distinguishes that backlog from missing inputs and wakes at the
shared cooldown deadline, with a one-second minimum scheduling pause to avoid spinning.
Normal idle polling and all request/byte/storage guards still apply.

Explicit missing-website listings use a separate proof from website identity.
The supported iBegin record must name the registered business, corroborate its
full phone and country, and explicitly show `Website URL: n/a`. A complete
counter-search must contain two matching listing providers and no company site.
One supported listing can be captured through the existing Go transport or
replayed from current retained bytes. Research can fetch a matching iBegin listing
from any position in a funded search response, including partial searches or ones
containing unknown sites. This gathers evidence only: a listed website becomes
a candidate for ownership verification; a missing field still needs the complete
counter-search above before it can qualify. A later capture, changed identity/source,
suppression or one-day expiry removes the finding. The score producer prioritizes
these captures for website-creation research under `business_verified` identity,
with no official URL/domain and no first-party buying intent. Proof is replayed
before and after inference and before publication; the original expiry is retained.
A model rank still requires a supported assessment. Both current directory cases
returned unknown in the recorded live check. The card exposes the exact declaration
and retained source.

## First discovery and refresh

Research keeps working after any number of results. A business is first discovered
once; current evidence can be refreshed on any later day without creating another
business or resetting its first-discovery history. Known account, domain, and phone
duplicates remain excluded. The opportunity list includes current evidence across
days, not a daily quota. Old internal delivery-table names remain for compatibility.

## Supervised controller

```sh
uv run --extra intelligence --extra workbench --extra recovery bizdar engine start --ram-gb 16
uv run --extra intelligence --extra workbench --extra recovery bizdar engine status
uv run --extra intelligence --extra workbench --extra recovery bizdar engine restart
uv run --extra intelligence --extra workbench --extra recovery bizdar engine stop
```

Use the same `--runtime-root` on every command for a split checkout. macOS uses
an owned launchd job in the current GUI login, with bounded crash restart. It
continues after ordinary CLI/browser closure. It registers an owned login LaunchAgent and restarts after a crash. It cannot
work while the computer sleeps; PostgreSQL/SearXNG must be available. On other platforms native
supervision reports unavailable; `engine run` repeats in the foreground. The older
`daily` command remains a compatibility alias.

A cycle first revalidates and publishes ready prospects. It waits for active stage owners and otherwise runs
bounded acquisition/research/audit/publication. Defaults are two batches of at
most twelve identities and a five-minute interval. It checks configured storage
and available memory before new stages. Per-phase admission allows retained
search work to proceed without a fresh search reservation when affordable;
remaining page captures still need their own allowance.

Request/byte and typed search/HTML/catalog ceilings remain authoritative in SQL.
Known-unfunded identity jobs defer to the budget-window boundary rather than
rapidly exhausting retries. Search fan-out is conservatively charged; uncertain
reservations remain spent/held through lease expiry or restart. Budget days are
UTC, distinct from Nepal delivery days. No automatic refund or cap increase is
used to fill a target.

`status` verifies exact process identity, source directory, managed definition,
a current code/config/contract/dependency signature, and a private heartbeat no
older than 45 seconds. Code changes require a fresh process; the watch loop exits
at a boundary for launchd restart. A job definition contains no DB credentials.
The web control supports authenticated, origin/CSRF-checked start/stop.

Inspect [current status](../status.md) and Operations for useful yield and holds.
Readiness or a recovered process does not establish a new useful business.

## Parallel work and RAM

`engine`, `research`, `audit-sites`, and `serve` accept `--ram-gb 16` (the default)
and `--workers 8`. The engine passes these settings to its research and audit
stages. Within each engine batch, research overlaps auditing, delivery and serial
K2 scoring. Both I/O stages share one executor and one fair, RAM-aware admission
queue. Either stage can borrow idle slots, while the combined active work stays
within the admitted limit. Dashboard-started engines use the settings supplied to `serve`; launchd
retains the engine settings across login and restart. To change an already running
engine, stop it and start it with the new flags.

Identity jobs and site audits run in bounded Python thread pools across businesses.
Each worker owns its database connection and artifact-store handle. Job claims
still use the shared SQL queue and lease fences. Only one coordinator can run each
stage, so another CLI invocation cannot silently create a second pool.

The planner allows 4 GiB for the model/runtime and 512 MiB per I/O worker, clamps
the requested budget to physical RAM, and leaves at least 1 GiB of currently
available host memory outside the worker allowance. It recalculates admission
before each new task, with at most eight active I/O workers. Insufficient memory holds new
work. These are conservative concurrency allowances, not an OS-enforced RSS cap
or an instruction to allocate all 16 GiB. Docker, PostgreSQL and native K2 remain
separate processes. K2 assessment stays at one worker.

Stage JSON and engine status expose `parallel` with the effective budget, admitted
workers, peak in-flight work and submitted task counts. `--workers 1` permits serial runs for
comparison. Shared search cooldowns, per-host admission, source policies and SQL
budgets remain authoritative across all threads. More threads overlap independent
work; they cannot shorten a provider's enforced cooldown.

Completed nonempty batches continue after one second instead of taking the idle
five-minute pause. Pending work uses the queue's actual earliest availability or
running lease deadline. Provider cooldowns still determine when searches can run;
a genuinely empty frontier and resource holds retain the configured idle interval.

Completed tasks are consumed as they finish, allowing a fast result to free a slot
while another business is still waiting on transport. A new verified capture
notifies the site/scoring stage before the whole research batch finishes. The
batch retains its total audit-attempt and model-job quotas across these drain
passes. K2 still runs serially, and repeated score-pass counters are accumulated
instead of reporting only the final pass. Holds stop new dispatch while already
accepted, lease-fenced work drains.

## Licensed business intake

The Ontario Select Licence and Registration Data business files use a reviewed
schema profile. It preserves legal/trading names and public business phones,
records an optional website's literal `N/A` as missing metadata, and checks
licence status and expiry against the retained capture date. Expired, unsupported
and malformed rows are quarantined. Bailiff appointments may explicitly declare
no expiry; an issued licence needs a valid expiry date. Individual-person files
are rejected before download. The recipe binds its evaluation date for replay;
research and current identity checks also reject licences that have since expired.
No missing registry field alone establishes a website gap. Reviewed Ontario
registry queries precede broad catalogue searches in a new metadata cycle.
An unstarted cycle gets its first probe before retained metadata replay, keeping
newly configured sources moving while preserving the replay backlog.
The reviewed website column also contains bare hostnames. A versioned binding
adds HTTPS to those candidates and retains the exact source declaration; public
host validation and owned-site corroboration still apply. Older bindings retain
their original strict URL semantics when replayed.
