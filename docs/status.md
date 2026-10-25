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
  controller publishes research rankings only after current measured repair
  qualification and model checks; empty lists remain valid empty results.
- Website build review leads cover explicit short pre-launch homepages under
  current corroborated identity. They have their own counts and evidence, and
  remain separate from repair qualification and purchase-intent model ranks.
  Current policy excludes functional forms, app controls, embedded products,
  hidden service navigation and fragment routes. Missing directory fields and
  unsuccessful searches do not qualify absence-of-website leads.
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

The concrete-website-gap update passed `make check`: 588 unit tests, lint and
format checks, documentation links, 29 shared contracts, and Go tests/vet.

The disposable PostgreSQL suite passed 292 tests with 14 explicit opt-in skips in
215.31 seconds, with actual pinned K2 and an independent recovery peer enabled.
The suite ran on a private sparse APFS test volume to retain the ordinary storage
headroom guard. The first host-temp run hit that guard; it was not a passing run.
The production guard and resource budgets were not reduced. The subsequent
stricter placeholder policy also passed 10 focused integration tests and its
additional unit regressions. Daily refresh/legacy replay passed its broader
identity suite; lead visibility independent of diagnostic sample limits also
passed 11 focused API/readiness integration tests. The service-specific creation/repair
rank publisher and policy-aware catalog replay passed 19 focused tests and the
full suite. Live K2 creation checks remained unknown and were not forced into
rankings. The permitted direct Belfast feed currently returns 404, so it adds
no business yield.

Regression coverage includes a working main Contact route beside a broken footer
link, offered phone/email, unchecked and external alternatives, forms, legacy
proof exclusion, and restricted SQL publication. Fully checked missing customer
paths still qualify in synthetic fixtures. These checks establish this exclusion
behavior, not population lead quality or new useful-business yield.

The new tests exercise identity → score queue → retained assessment → restricted
rank publication, negative-site exclusion despite a high model score, suppression
clearing the current list, regional English and unsupported languages, recovery
of a committed catalog probe, bounded preview resume without repeated downloads,
and continued site work when acquisition fails. See [benchmarks](../benchmark.md)
for the separate timed live result and its coverage limits.

The earlier repository integration also verified migration immutability, locked
packaging in a fresh environment, Go race checks, and actual-model tests. Applied
migration files remain unchanged; `0022` adds the stricter target predicate.
Raw outputs remain private under ignored `data/acceptance/`.

The live Pump Shop evidence replays as a working alternative with two offered
phone/email options. The local UI shows it as “Not a target”; Opportunities
excludes it. The stricter migration is applied and automatic research is resumed.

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
