# Shared foundation: implemented interfaces and handoff

**16 October 2026.** This is the first implementation slice for the shared work identified in the [three-person plan](three-person-delivery-plan.md). It supplies executable boundaries for the parallel workstreams. It does not implement an autonomous discovery engine or complete the product milestones.

## Available now

| Shared surface | Implemented behavior | Consumer |
|---|---|---|
| Versioned wire contracts | Eleven Draft 2020-12 schemas generated from Python definitions; shared valid/invalid examples checked in Python and Go | A/B/C |
| Queue | Idempotent enqueue, nonblocking concurrent claim, token/expiry fencing, bounded attempts, explicit failure scheduling, expired-lease recovery, atomic completion plus follow-up enqueue | A/B workers |
| Resource ledger | Transactional request/byte reservations, replay checks, bounded one-time settlement, no automatic refund after a crash | A network workers and search integration |
| Initial PostgreSQL schema | Three checksummed migrations; business/location/source/artifact identifiers, jobs, budgets/reservations, suppressions; transactional replay and drift rejection | A/B/C domain persistence |
| Suppression gate | Current business/account/campaign/domain/contact filtering, account ancestry, unknown-ID exclusion, immediate use-time filtering of historical lists | C exports and A/B consumers |
| Shared configuration | Validated K2 identity/revision, fixed private service origins, deep/bootstrap resource profiles, ignored-secret template, private SearXNG settings baseline | A/B/C |
| Developer tooling | Dependency locks, CLI export/check/doctor/migrate commands, Go contract checker, real disposable PostgreSQL integration runner, local checks and PR template | All three developers |

`contracts/contract-versioning.md` describes the wire guarantees and ownership. The schemas cover structural/conditional invariants; domain code must still establish factual evidence, entity identity, applicable calibration, and batch rank uniqueness. SQL constraints are not a substitute for model/source evaluation.

## Run the checks

Use Python 3.13 and Go 1.25 or compatible Go tooling. The checked environment used Python 3.13.6 and Go 1.25.6; dependency versions are in `uv.lock` and the two Go module locks.

```sh
uv sync --locked
make check
make test-integration
make doctor
```

`make check` runs lint/format checks, schema drift/fixture validation, Go vet/tests, and Python tests outside the PostgreSQL integration marker. `make test-integration` starts real PostgreSQL 18.3 on an allocated loopback port, runs the database tests in randomly named schemas, stops the server, and removes its temporary data. It downloads pinned community test binaries on first use, caching the archive under ignored `.cache/`; it does not start Docker or install a persistent PostgreSQL service. A separately provided `BIZDAR_TEST_DSN` is also supported for manual runs, but it must point to a disposable test database where creating/dropping test schemas is appropriate.

To apply the migrations to a developer's own empty database, set `BIZDAR_DATABASE_URL` explicitly and run `uv run bizdar migrate`. Each developer uses a separate database. Connection strings are not printed by `doctor`; that command validates configuration and explicitly reports that services were not probed. It does not establish K2/SearXNG/PostgreSQL availability.

For contract work:

```sh
uv run bizdar contracts
make contracts
```

Review changes to generated artifacts and their fixtures together. Strict v1 readers reject unknown fields, so coordinated versioning is required even for some additive changes. The initial source/contract set is ready for team review rather than assumed approved by absent consumers.

## Verification performed

Executed Python and Go checks against the same 25 synthetic valid/invalid contract fixtures. Executed PostgreSQL tests covering concurrent claims, locked-row skipping, stale-token rejection before/after recovery, atomic follow-up rollback, migration replay/drift/rollback, source-license constraints, concurrent budget exhaustion, idempotent settlement, crash reservation retention, inactive windows, partial-settlement rejection, and suppression scope/rechecks.

The initial SQL permission test caught a null-sensitive constraint and was corrected before the implementation commit. These results concern worker/database/interface behavior only. Fixture payments and model decisions are synthetic; no business was discovered, contacted, scored by K2, or converted into revenue by this slice.

## Boundaries that remain open

- **A:** the Go queue client, catalog/SearXNG clients, query scheduling, actual source admission/mapping/ingestion, identity resolution, host budgets, streaming limits, asset store, and search-engine/transport accounting.
- **B:** actual K2 loading/serving, hardware parity, evidence parsing/rendering, need/rank algorithms, semantic batch validation, calibration, and model comparison.
- **C:** live SearXNG/optional Valkey deployment and secret injection, service health probes, API/workbench, sales ledger, complete eligibility policies, release packaging, and backup/restore drills.

The remaining logical tables in the database plan are not implemented yet. Existing ledger tests do not prove enforcement in a crawler that does not exist. Private SearXNG configuration is parsed/checked, not started or upstream-tested. K2 is selected and pinned but has not been downloaded or run. The full autonomous bootstrap acceptance gate remains open.

## Suggested next independently owned tasks

1. **A:** implement a Go database queue adapter and one catalog worker against these contracts/functions; emit captured source/business fixtures without changing the common job fields.
2. **B:** implement the selected K2 decision adapter against the schema-decision/evidence contracts, starting with hardware/output correctness and no alternate-model substitution.
3. **C:** finish private SearXNG process lifecycle/secret checks and health reporting, then the minimal evidence workbench against the agreed records.

Merge or coordinate this shared baseline before those tasks change its interfaces. Each task has its own branch and domain paths. Changes to common scalars, migrations, runtime configuration, and dependency locks go through the designated steward.
