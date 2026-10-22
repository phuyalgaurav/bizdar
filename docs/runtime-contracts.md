# Shared worker, artifact, and budget contracts

All workers use one PostgreSQL queue and spending ledger. Go clients live in
[internal/platform](../internal/platform); Python clients live in
[platform](../src/bizdar/platform). Their wire definitions come from
[src/bizdar/contracts](../src/bizdar/contracts), with generated JSON schemas
and cross-language fixtures in [contracts](../contracts).

Validate external messages with `contracts.Validate` in Go or `validate_message`
in Python. Go struct unmarshalling alone can discard unknown fields. Generic Go
JSON metadata requires exact-number decoding (`UseNumber`) to avoid rounding
integers above 2^53. Schema validity does not establish factual evidence or policy.

## Queue lifecycle

Use a dedicated idle autocommit connection. Public queue/ledger methods reject an
existing transaction; the Go connection is not safe for concurrent goroutines.
Lease renewal during external work needs its own connection.

1. Persist immutable input and processing-recipe bytes; compute their fingerprint.
2. Enqueue a `JobEnvelope` with explicit maximum attempts. Replaying the same
   type/fingerprint returns the original job ID and schedule only if its immutable
   inputs and metadata match.
3. Claim a supported job type with a 1–3,600-second lease. SQL uses
   `FOR UPDATE SKIP LOCKED`. A null type filter means all types; an empty filter
   means none.
4. Perform external work outside a transaction. Renew well before expiry. Renewal
   uses server time and the active token, never shortens a lease, and cannot revive
   an expired claim.
5. Publish immutable result bytes, then finish with the reference and current
   token. Completion and bounded follow-up enqueue commit atomically.
6. On failure, provide a bounded error kind, retryability, and offset-aware
   availability time. Reaping recovers expired claims within the attempt limit.

Domain writers must combine their authoritative writes with lease validation and
completion in one designed fenced transaction. Writing result tables and later
calling `finish` separately is insufficient. Losing a lease can leave unreferenced
files, but cannot authorize business-state publication. Do not hold queue-row locks
during network or model calls.

| Failure | Meaning and response |
|---|---|
| SQLSTATE `BZ001`, `InputConflictError` / `ErrInputConflict` | Same idempotency identity with different inputs; fix the inputs or fingerprint. |
| SQLSTATE `BZ002`, `StaleLeaseError` / `ErrStaleLease` | Discard this worker's publication and dependent writes. |
| SQLSTATE `22023` or schema error | Fix invalid arguments/metadata. |
| Deadlock/serialization failure | Retry the whole short operation with identical idempotency inputs and a bounded policy. |

A lost acknowledgement is not proof of failure. Inspect authoritative state before
reconciling a completion; do not blindly create another result.

## Job fingerprint v1

Both languages hash the same framed bytes:

```text
SHA256(
  ASCII("bizdar-job-fingerprint-v1") || 0x00 ||
  frame(job_type) || frame(payload_ref) || frame(snapshot_sha256) ||
  frame(recipe_sha256) || frame(entity_id_or_empty) || frame(mission_id_or_empty)
)
frame(s) = uint32_big_endian(len(UTF8(s))) || UTF8(s)
```

Hashes are lowercase hexadecimal; UUIDs use canonical lowercase hyphenated form.
Job ID, worker ID, attempt count, and schedule do not identify the computation.
The snapshot must identify actual input bytes, even for a database record. The
recipe must capture behavior-changing code, model, schema, policy, and configuration.
Hash the retained exact recipe bytes rather than independently reserializing them
in each language. Tracing extensions cannot redefine required semantics.

## Artifact store

Layout is `sha256/<first two hash characters>/<full lowercase hash>`, referenced
as `urn:sha256:<hash>`. Every read/write has an explicit byte bound. Writes hash
and sync a temporary file, atomically link it into its digest path without replacing
an existing file, and sync directories. Duplicate publication verifies existing
bytes. Reads verify regular-file type, bounds, and checksum. Symlink components
and traversal-like digests are rejected.

The store is private trusted-account local storage, not a sandbox against another
process running as that account. POSIX hard-link and directory-sync behavior is
required. Reads materialize bounded content in memory. Capture handlers separately
register truthful URL/time/MIME/provenance; the byte store cannot invent it.

Database commit and filesystem publication are not one atomic operation. Preserve
unreferenced blobs and `.incoming-*` files until writers are stopped and the full
current database/job/history reference graph is checked. The [recovery runbook](operations/recovery.md)
describes coordinated snapshots and orphan review.

## Budget and phase admission

Reserve maximum requests/bytes through the shared SQL functions before I/O.
Reservation replay must match immutable allowance/accounting/job/budget/metadata.
Settlement is immutable and refunds only verified unused allowance. A crash,
expired lease, or timeout does not automatically refund possibly spent resources.

Migration `0020` adds typed search/HTML/catalog ceilings and committed counts to
the same ledger. Search counts one query-page kind slot plus conservative engine
fan-out requests/bytes. Held attempts retain their kind slot; only a verified
zero-request settlement refunds it. Go transport separately enforces domain and
egress admission. Python per-phase checks avoid known-unfunded dispatch but cannot
reserve allowance against concurrent workers; the locked SQL reservation decides.

Keep applied migrations immutable and apply the complete ordered set with the
matching clients. Do not create a second queue/ledger to work around an admission
hold. Resource settings and known deployment limits are in
[local runtime](operations/local-runtime.md).
