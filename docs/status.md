# Current implementation and open work

Snapshot: 24 October 2026. This is a dated engineering record, not a live dashboard.
Use the workbench and `bizdar engine status` for current runtime state.

## Verified scope

- Catalog acquisition, policy-gated mapping/ingestion, shared budgets and leases,
  retained artifacts, and bounded static website capture are implemented.
- The recorded live import contains 629 Ontario licensed well-contractor business
  records from one publisher. This is neither 629 qualified leads nor broad
  international coverage.
- The recorded supervised run reached 84 corroborated/audited sites and one
  current qualified repair prospect. A later controller check still showed one
  current opportunity and a shared transfer-budget hold. Continuous operation
  now replaces the former three-result daily quota.
- The qualified sample was The Pump Shop: repeated missing footer Contact endpoint,
  with reachable alternatives. A separate browser inspection confirmed that
  specific path. Buying intent remains unknown. This is one sample, not an
  independent cohort-quality estimate.
- K2 serving, evidence scoring, provisional ranking, fenced persistence,
  authenticated operator flows, suppression, reviewed export, and encrypted
  isolated recovery have executable implementations and integration tests.
- Continuous research has owned macOS launchd supervision and login startup.
  Research requires an awake computer and available infrastructure.

## Latest combined checks

After the repository-layout change, the standard checks passed 555 unit tests,
Go tests/race/vet/format, 29 shared contract fixtures, lint/format, documentation
links, locked dependencies, and source/wheel builds. A second `make check` passed
in a fresh Python environment. Seven actual pinned-K2 tests also passed.

The disposable PostgreSQL suite passed 269 tests with 14 explicit opt-in skips in
195.71 seconds, with actual K2 and an independent recovery peer enabled. Its private
sparse APFS fixture and both test clusters were removed afterward. The original 20 migration SQL files retain their exact bytes. Migration `0021`
removes the result cap and permits cross-day evidence refresh without duplicating
first discovery.

The built wheel imported and ran its configuration CLI from a fresh environment
outside the checkout, with browser assets present. The source distribution included
the new source/database/infrastructure paths and excluded private data, model
weights, and environments. The restarted authenticated workbench rendered its
existing evidence and current prospect, and its owned controller resumed the
existing budget hold. These checks did not create another useful delivery.

The skipped public-network recovery, browser harnesses, native supervision,
disk-exhaustion, and declared API-load drills were not rerun by that database suite.
The direct workbench observation above is separate from those synthetic browser
harnesses. Raw outputs remain private under ignored `data/acceptance/`.

## Remaining product and deployment work

1. Demonstrate sustained useful yield under resource limits, with independent
   identity/service-evidence checks and continued refresh.
2. Broaden source, market, language, and service coverage. Current evidence is
   concentrated in one registry; static HTTP faults cover only part of service need.
3. Complete acquisition/identity publication through restricted fenced writer
   interfaces, and the full autonomous acquisition-to-model-shortlist handoff.
4. Independently evaluate need/intent/ranking on frozen held-out data. Purchase
   probabilities, comparative model superiority, and commercial lift are unproven.
5. Commission production hardware, all-producer memory/backlog admission,
   database-volume pressure behavior and sustained load.
6. Establish separate-device scheduled backups, current hold-journal replication,
   production-size recovery targets, and broader privacy/deletion acceptance.

These gaps are separate from software integration. Passing tests or reusing
cached evidence does not create additional qualified prospects.

The continuous-research/UI update passed 557 unit tests and 269 PostgreSQL tests
with 14 explicit skips. It also passed lint, contracts, and Go checks. Real browser
inspection verified opportunity details, captured evidence, navigation, and owned
engine pause/resume. The login LaunchAgent is installed; a physical reboot and
post-login infrastructure availability have not been tested.
