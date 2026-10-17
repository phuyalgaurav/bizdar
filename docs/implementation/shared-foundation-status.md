# Shared foundation: implemented interfaces and handoff

**Updated 17 October 2026.** The shared work identified in the [three-person plan](three-person-delivery-plan.md) now includes Python/Go runtime clients and byte storage. It supplies executable boundaries for the parallel workstreams. It does not implement an autonomous discovery engine or complete the product milestones. The [runtime contract guide](shared-runtime-contracts.md) specifies the APIs, error behavior, fingerprint algorithm, storage semantics, ownership, and rollout.

## Available now

| Shared surface | Implemented behavior | Consumer |
|---|---|---|
| Versioned wire contracts | Eleven Draft 2020-12 schemas generated from Python definitions; shared valid/invalid examples checked in Python and Go | A/B/C |
| Queue | Python and Go clients using authoritative SQL transitions; idempotent enqueue, preserved extensions, nonblocking concurrent claim, renewable token/expiry-fenced leases, bounded attempts, explicit failure scheduling, recovery, atomic completion plus follow-up enqueue | A/B workers |
| Resource ledger | Python and Go clients; transactional request/byte reservations, preserved metadata/replay checks, bounded one-time settlement, no automatic refund after a crash | A network workers and search integration |
| Job identity | Versioned, byte-framed snapshot/recipe fingerprints with common Python/Go vectors; avoids serializer-dependent identity | A/B/C producers |
| Artifact bytes | Python and Go stores with one content-addressed layout, bounded streams, atomic create-only publication, deduplication and verified reads | A captures, B evidence/model inputs, C evidence access |
| Initial PostgreSQL schema | Four checksummed migrations; business/location/source/artifact identifiers, jobs, budgets/reservations, suppressions; transactional replay and drift rejection | A/B/C domain persistence |
| Suppression gate | Current business/account/campaign/domain/contact filtering, account ancestry, unknown-ID exclusion, immediate use-time filtering of historical lists | C exports and A/B consumers |
| Shared configuration | Validated K2 identity/revision, fixed private service origins, deep/bootstrap resource profiles, ignored-secret template, private SearXNG settings baseline | A/B/C |
| Developer tooling | Dependency locks, CLI export/check/doctor/migrate commands, Go contract checker, real disposable PostgreSQL integration runner, local checks and PR template | All three developers |

`contracts/contract-versioning.md` describes the wire guarantees and ownership. The schemas cover structural/conditional invariants; domain code must still establish factual evidence, entity identity, applicable calibration, and batch rank uniqueness. SQL constraints are not a substitute for model/source evaluation.

## Run the checks

Use Python 3.13 and Go 1.25 or compatible Go tooling. The checked environment used Python 3.13.6 and Go 1.25.6; dependency versions are in `uv.lock` and the two Go module locks.

```sh
uv sync --locked
make check
make test-race
make test-integration
make doctor
```

`make check` runs Python/Go lint/format checks, schema drift/fixture validation, Go vet/tests, and Python tests outside the PostgreSQL integration marker. `make test-race` runs Go's race detector. `make test-integration` starts real PostgreSQL 18.3 on an allocated loopback port, runs database and Python/Go interoperability tests in randomly named schemas, stops the server, and removes its temporary data. The Python integration harness compiles a Go worker probe and executes the actual Go adapters against the same database and artifact directory. It downloads pinned community test binaries on first use, caching the archive under ignored `.cache/`; it does not start Docker or install a persistent PostgreSQL service. A separately provided `BIZDAR_TEST_DSN` is also supported for manual runs, but it must point to a disposable test database where creating/dropping test schemas is appropriate.

To apply the migrations to a developer's own empty database, set `BIZDAR_DATABASE_URL` explicitly and run `uv run bizdar migrate`. Each developer uses a separate database. Connection strings are not printed by `doctor`; that command validates configuration and explicitly reports that services were not probed. It does not establish K2/SearXNG/PostgreSQL availability.

For contract work:

```sh
uv run bizdar contracts
make contracts
```

Review changes to generated artifacts and their fixtures together. Strict v1 readers reject unknown fields, so coordinated versioning is required even for some additive changes. The initial source/contract set is ready for team review rather than assumed approved by absent consumers.

## Verification performed

Executed **48 Python tests outside PostgreSQL and 32 real PostgreSQL/interoperability tests**, plus Go tests/vet/race checks. Both languages check the same 25 synthetic wire fixtures and four fingerprint vectors. Database coverage includes mixed-language concurrent claims, token/expiry fencing, heartbeat after a blocked row lock, metadata including integers above 2^53, atomic follow-up rollback, bounded retries, migration replay/drift/rollback and upgrade from the original three migrations, source-license constraints, concurrent budget exhaustion, cross-language immutable settlement, crash reservation retention, and current suppression scope/rechecks. Shared operations reject outer transactions that would retain locks or stale snapshots.

Artifact tests cover concurrent duplicate publication in both implementations, empty content, bounded writes/reads, interrupted streams, temporary-file cleanup, corruption detection without overwrite, symlink/special-file rejection, and Python/Go byte interoperability. These are local macOS results using POSIX filesystems, not Linux execution, power-cut durability, or deployed multi-machine storage evidence.

The initial SQL permission test caught a null-sensitive constraint and was corrected before the implementation commit. These results concern worker/database/interface behavior only. Fixture payments and model decisions are synthetic; no business was discovered, contacted, scored by K2, or converted into revenue by this slice.

## Boundaries that remain open

- **A:** catalog/SearXNG clients, query scheduling, actual source admission/mapping/ingestion, identity resolution, host budgets, network/decompression streaming limits, capture provenance writes, and search-engine/transport accounting. Consume the existing Go queue/ledger/artifact clients.
- **B:** actual K2 loading/serving, hardware parity, evidence parsing/rendering, need/rank algorithms, semantic batch validation, calibration, and model comparison.
- **C:** live SearXNG/optional Valkey deployment and secret injection, service health probes, API/workbench, sales ledger, complete eligibility policies, domain result transactions, artifact retention/recovery, release packaging, and backup/restore drills.

The remaining logical tables in the database plan are not implemented yet. Existing ledger tests do not prove enforcement in a crawler that does not exist. Private SearXNG configuration is parsed/checked, not started or upstream-tested. K2 is selected and pinned but has not been downloaded or run. The full autonomous bootstrap acceptance gate remains open.

## Suggested next independently owned tasks

1. **A:** implement one catalog worker using the shared Go queue/ledger/store; emit captured source/business fixtures without changing the common job fields. Coordinate fenced provenance writes with C.
2. **B:** implement the selected K2 decision adapter against the schema-decision/evidence contracts, starting with hardware/output correctness and no alternate-model substitution.
3. **C:** finish private SearXNG process lifecycle/secret checks and health reporting, then the minimal evidence workbench against the agreed records.

Merge or coordinate this shared baseline before those tasks change its interfaces. Each task has its own branch and domain paths. Changes to common scalars, migrations, runtime configuration, and dependency locks go through the designated steward.
