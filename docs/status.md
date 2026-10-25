# Current implementation and open work

Snapshot: 25 October 2026. This is a dated engineering record, not a live dashboard.
Use the workbench and `bizdar engine status` for current runtime state.

## Verified scope

- Catalog acquisition, policy-gated mapping/ingestion, shared budgets and leases,
  retained artifacts, and bounded static website capture are implemented.
- The first timed benchmark began with 1,390 imported businesses and no current
  qualified repair prospects. Imports are not leads. Current evidence is still
  concentrated in Canadian registries, without broad international coverage.
- Continuous operation replaces the former three-result daily quota. Catalog
  acquisition commits durable probes, identity research yields on shared search
  cooldowns, and retained captures enter bounded K2 assessment batches. The
  controller publishes research rankings only after current measured creation
  or repair qualification and model checks; empty lists remain valid empty results.
- Website build review leads cover explicit short pre-launch homepages under
  current corroborated identity. They have their own counts and evidence, and
  remain separate from repair qualification and purchase-intent model ranks.
  Current policy excludes functional forms, app controls, embedded products,
  hidden service navigation and fragment routes. Missing directory fields and
  unsuccessful searches do not qualify absence-of-website leads.
  A separate “No website found” path now requires complete name and phone
  searches, matching listings from two providers, a visible full registered-phone match,
  and no possible company site
  anywhere in either raw response. Source, accounting, exact retained responses,
  suppression and one-day expiry are replayed before display. These findings
  currently have no model rank. Search cooldowns preserve pending work.
  Explicit iBegin `Website URL: n/a` records now have a separate “No website
  listed” route with scoped name/phone/country matching and a complete
  counter-search. Retained unresolved captures can qualify without refetching;
  the source and search-body links remain in the proof for recovery.
  The score worker now admits those explicit directory captures for website-creation
  need research under separate registered-business identity, with original proof
  expiry and repeated replay checks. Official URL/domain remain empty. The first
  recorded live run produced unknown assessments and no model-ranked entries.
  New research intake is bounded by the current backlog, and cooldown deadlines
  trigger a bounded retry rather than an unnecessary full idle interval.
  Registered website research no longer requires a registry phone when the
  supplied domain and owned business name independently match.
- The former Pump Shop target was a false positive for sales qualification: its
  footer Contact endpoint was missing, but its main Contact page, phone and email
  were available. The HTTP observation was real; promoting it to a target was too
  weak. The corrected policy retains the diagnostic and holds automatic targeting
  when working, direct-contact, or unchecked alternatives exist. Legacy targets
  require fresh policy-v2 proof; this is a precision correction, not new yield.
- K2 serving, evidence scoring, provisional ranking, fenced persistence,
  authenticated operator flows, suppression, reviewed export, and encrypted
  isolated recovery have executable implementations and integration tests.
- Continuous research has owned macOS launchd supervision and login startup.
  Research requires an awake computer and available infrastructure.

## Latest combined checks

`make check` passed 621 unit tests, lint/format checks, documentation links,
29 shared contracts and Go tests/vet. The disposable PostgreSQL suite passed
317 tests with 14 explicit opt-in skips in 228.16 seconds, including actual pinned
K2 and an independent recovery peer. Private sparse APFS test storage preserved
the ordinary storage guard. Production limits and applied migrations 0001–0022
were unchanged. Source/wheel packaging also passed.

Coverage includes working contact alternatives beside a broken footer link,
strict placeholder detection, creation/repair score publication, suppression,
source changes, daily refresh, policy-aware catalog replay, search-accounting
replay, missing-website counterevidence beyond the discovery shortlist, lease
fencing and phone-search cooldown recovery. Search country names now distinguish
Canada from California; directory hosts are excluded from company-site identity.
The queue coalesces absent priority flags so checked healthy sites cannot outrank
missing-site research merely because they have more diagnostic history.

The Pump Shop remains excluded. Passing these regressions is not an independent
lead-accuracy measurement. Live K2 creation answers remained unknown; the direct
Belfast feed returned 404. The latest 28.954-second run completed all five bounded commands and increased
current leads from two to three. Limlaw Well Drilling Inc. was newly qualified
from retained explicit missing-website evidence and corroborated after timing.
No new businesses were imported; no model rank was produced for the new directory
lead. One score job remained pending at the snapshot. This is improved lead yield,
not a completed fresh-cohort or ranking-quality demonstration. See
[benchmarks](../benchmark.md) for the raw-count summary and limits. Evidence stays
under ignored `data/`.

## Remaining product and deployment work

1. Demonstrate sustained useful yield under resource limits, with independent
   identity/service-evidence checks and continued refresh.
2. Broaden source, market, language, and service coverage. Current evidence is
   concentrated in one registry; static HTTP faults cover only part of service need.
3. Complete acquisition/identity publication through restricted fenced writer
   interfaces. Exercise the connected handoff on sustained newly acquired cohorts,
   beyond retained evidence and synthetic integration cases.
4. Independently evaluate need/intent/ranking on frozen held-out data. Purchase
   probabilities, comparative model superiority, and commercial lift are unproven.
5. Commission production hardware, all-producer memory/backlog admission,
   database-volume pressure behavior and sustained load.
6. Establish separate-device scheduled backups, current hold-journal replication,
   production-size recovery targets, and broader privacy/deletion acceptance.

These gaps are separate from software integration. Passing tests or reusing
cached evidence does not create additional qualified prospects.
