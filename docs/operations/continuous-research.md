# Continuous research

The controller continuously runs acquisition, identity checks, website audits,
qualification, and bounded K2 scoring. It keeps working after any number of
results. The list shows current findings across days; there is no daily result
quota. Historical `daily_*` names remain in code and database tables.

## Start, stop, and status

```sh
uv run --extra intelligence --extra workbench --extra recovery bizdar engine start --ram-gb 16 --workers 8
uv run --extra intelligence --extra workbench --extra recovery bizdar engine status
uv run --extra intelligence --extra workbench --extra recovery bizdar engine restart
uv run --extra intelligence --extra workbench --extra recovery bizdar engine stop
```

Use the same `--runtime-root` for every command when source and runtime differ.
On macOS an owned launchd job continues after terminal/browser closure, restarts
a crashed controller, and starts at login. The computer must be awake and its
infrastructure available. Other platforms use `engine run` in the foreground.

Status verifies the exact managed process, source path, code/config/dependency
signature, and a heartbeat no older than 45 seconds. A saved state file alone
cannot prove the engine is running. Source changes require a fresh process; the
watch loop exits at a boundary for managed restart. Job definitions contain no DB
credentials. The local workbench also provides origin/CSRF-protected engine controls.

## Scheduling and holds

Each cycle revalidates retained findings, waits for active stage owners, and
runs bounded acquisition/research/audit/scoring/publication. Completed nonempty
batches continue after one second. Ready work uses its actual queue availability;
empty frontiers and resource holds use the configured idle interval. Defaults
are two batches of twelve identities and a five-minute idle interval.

Intake prioritizes expired placeholder refresh, never-checked records, then
revisits. Declared-website and phone/search lanes have independent bounded queue
capacity, so held searches cannot block all direct-site admissions. The production
controller reserves two batches per lane; a 50-business batch permits 100 pending/
running jobs in each lane. Each admission pass still obeys its batch limit.

Retained proof and exact search-cache replay precede new requests. Deferred jobs
keep their real provider/budget deadline while other ready work continues.
Single-provider search may discover a site; it cannot establish absence alone.
Gap-discovery searches select registered name/phone matches for research, never
qualify them from snippets. Capture/report failures remain transport holds rather
than website defects. Unexpected programming errors hold the controller.

The [acquisition guide](../acquisition.md) defines current source, transport,
provider, and replay rules. Budget days use UTC; legacy delivery accounting uses
Nepal time. Neither restart nor refresh clears reservations, provider quotas,
domain-page counters, or original evidence expiry.

## Qualification

Current findings replay source policy/fields, business identity, original
artifacts/accounting, expiry, and suppression before display.

| Finding | Gate |
|---|---|
| Repair | Current official-site identity; separate complete 404/410 observations of the same final customer endpoint at least two seconds apart; distinct reconciled request reservations; all known offered customer paths checked and missing. Working paths, offered phone/email, forms, external contact routes, and unchecked alternatives hold qualification. |
| Placeholder build | A short corroborated homepage explicitly declares a site-wide pre-launch state without offered service/product routes, app controls, forms, embedded products, or hidden/fragment alternatives. |
| Explicit missing website | A supported captured directory field explicitly declares no website and matches registered name/full phone/country; complete independent counter-search finds matching listings and no possible company site. |
| Search-only missing website | Complete name/phone coverage from independent providers, matching listing publishers, visible registered phone, and no possible company site in any raw result. |

The HTTP audit checks the verified entry and at most two offered same-site
customer links, retaining source, final URLs, bytes, times, and request IDs.
Aliases reaching one endpoint count once. Failures, denials, rate limits, and
incomplete transfers remain inconclusive. A later 200 is counterevidence.
Static reachability does not establish successful form submission or lost revenue.

Repair publication uses the restricted worker function
`bizdar_publish_daily_delivery`; readers/operators cannot publish it. Acquisition
and identity still need fully restricted writer interfaces. New proof may refresh
an existing business without resetting its first-discovery history. Known account,
domain, and phone aliases are deduplicated; expired or contradicted proof disappears.
Missing-website and placeholder findings expire after one day, without age renewal
on replay. Missing registry fields and failed searches never establish absence.

## Scoring and ordering

Verified captures and corroborated explicit directory gaps enter bounded score
jobs through [intelligence.py](../../src/bizdar/discovery/intelligence.py). A
placeholder or directory gap selects website creation; ordinary site evidence
selects repair. The controller services retained scoring work around acquisition
and audits so a slow catalog need not starve existing evidence.

K2 assessments remain unknown when evidence is unsupported. Saved model ranks
require a supported assessment and current measured qualification for that service.
Search-only absence has no model rank. The live Opportunities list has a separate
[evidence review order](../ranking.md): repair faults, explicit missing fields,
unlaunched homepages, then search-only findings, preserving proof references and
expiry. A review position is not a model score or buying probability.

## Parallel work and RAM

`engine`, `research`, `audit-sites`, and `serve` accept `--ram-gb 16` and
`--workers 8`. Research and audits share one fair executor across businesses and
can borrow idle slots. Completed tasks refill slots immediately; new verified
captures notify scoring before the entire batch finishes. Total audit/model quotas
still apply across repeated drain passes. Each I/O worker owns its DB connection
and artifact handle; SQL leases and stage ownership prevent duplicate coordinators.

The planner allows 4 GiB for model/runtime and 512 MiB per I/O worker, clamps the
budget to physical RAM, leaves at least 1 GiB currently available outside the
worker allowance, and recalculates admission before tasks. At most eight I/O
workers run concurrently. Low memory holds new work. K2 inference stays serial.

The flag is a concurrency planning budget, not reserved RAM or an OS RSS limit.
Docker/PostgreSQL/model processes remain separate. All threads share provider
holds, per-host spacing, and SQL spending; extra workers cannot shorten cooldowns.
Stage JSON/status report budget, admitted workers, peak in-flight tasks, and
submitted work. Use `--workers 1` for a controlled serial comparison.

## Inspect or run a bounded stage

```sh
uv run --extra intelligence bizdar research --businesses 6 --ram-gb 16 --workers 8
uv run --extra intelligence bizdar audit-sites --businesses 6 --ram-gb 16 --workers 8
uv run --extra intelligence bizdar deliver
uv run --extra intelligence bizdar score-sites --businesses 2
```

These can consume real network allowance. `--no-wait` on research drains ready
work without sleeping for held providers. Use Operations for queue/resource holds
and [benchmark.md](../../benchmark.md) for measured yield. Readiness, raw imports,
and empty saved ranks do not demonstrate useful leads.
