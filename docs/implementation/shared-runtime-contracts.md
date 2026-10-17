# Shared runtime contracts for acquisition, intelligence, and product

**17 October 2026.** These are implemented interfaces for the three-person build. They cover worker coordination and byte storage. The autonomous catalog/crawl/model/ranking path remains a separate implementation milestone. See the [foundation status](shared-foundation-status.md) for verification and outstanding work.

## One implementation per shared decision

| Decision | Shared implementation | Steward and consumer rule |
|---|---|---|
| Queue transitions and leases | PostgreSQL functions in `migrations/0004_shared_queue_lifecycle.sql`, retaining the existing claim/reap functions | C coordinates SQL and both clients; A/B call them without writing competing transitions |
| Go worker access | `internal/platform/queue.go`, `budgets.go`; embedded job schemas in `contracts/validation.go` | C stewards the shared adapter; A owns crawler scheduling and transport, B owns model execution |
| Python worker access | `python/bizdar/platform/jobs.py`, `budgets.py`, `database.py` | C stewards runtime operations; A/B own their task handlers |
| Job fingerprint algorithm | `internal/platform/fingerprints.go`, `python/bizdar/platform/fingerprints.py`; shared vectors under `contracts/runtime/` | C coordinates algorithm/version changes; A/B supply immutable snapshots and processing recipes |
| Artifact publication and reads | `internal/platform/artifacts.go`, `python/bizdar/platform/artifacts.py` | C stewards byte storage and layout; A supplies capture provenance, B supplies interpretation, C owns retention/recovery policy |
| Runtime resource settings | `config/runtime.toml`, existing Python validator | C edits common settings with A/B requirements; A still implements actual network admission |

Both language implementations validate producer messages against the existing v1 schemas. Go embeds the job schemas, so a compiled worker does not need the source checkout to validate messages. Decode external JSON only after `contracts.Validate` (Go) or `validate_message` (Python); unmarshalling into a Go struct alone can discard unknown fields. Use `json.Decoder.UseNumber` when decoding generic Go JSON metadata: ordinary `float64` decoding can round integers above 2^53. The Go claim client uses exact JSON numbers.

## Queue lifecycle

Use a dedicated connection per worker. Python requires an open, idle autocommit connection; Go requires an open connection outside a transaction and is not safe for concurrent goroutines. Public queue/ledger methods reject an already-open transaction. They return after their database work commits, before network or inference work starts. Do not share one connection between a heartbeat goroutine and an active database operation; use a second idle connection for renewal when necessary.

1. Persist the immutable payload/snapshot and processing recipe; compute the input fingerprint.
2. Enqueue a `JobEnvelope` with attempt count zero and an explicit maximum attempt count, from 1 to 100. Replays of the same type/fingerprint return the original ID and preserve the original schedule. Payload, entity, mission, extensions, and maximum attempts must match. A changed processing recipe needs a changed fingerprint.
3. Claim with worker ID, a lease of 1–3,600 seconds, and an optional list of job types. SQL claims use `FOR UPDATE SKIP LOCKED`. A null filter means all types; an empty list means none. Only the eleven contracted types can be stored.
4. Run the handler outside a transaction. Renew before expiry using `heartbeat` / `Heartbeat`, normally well before the deadline, for example after one third of the lease duration. Renewal uses server time, requires the current token and unexpired lease, and never shortens a current deadline. It extends to at least server-now plus the requested duration; it does not add durations cumulatively.
5. Publish the artifact before finishing. `finish` / `Finish` atomically marks success and enqueues a small set of follow-ups (three maximum attempts each). A conflicting follow-up rolls the entire completion back. Follow-ups are processed in a stable order to reduce lock contention. Store result references of 1–4,096 characters; they are references, not the result body.
6. On handler failure, supply a nonempty error kind up to 100 characters, retryability, and an offset-aware schedule. A retryable failure becomes pending only while attempts remain. A reaper recovers expired claims and enforces the same attempt limit.

An expired or superseded worker must stop publishing database results and scheduling dependent work. All heartbeat/fail/finish calls reject its token. Workers can still leave unreferenced content files after losing a lease; those files are not published business evidence until a current transaction attaches their provenance. Completion retries after a lost acknowledgement are fenced rather than assumed successful; inspect the authoritative job state with a fresh connection before deciding what to do next.

| SQLSTATE | Python | Go | Caller action |
|---|---|---|---|
| `BZ001` | `InputConflictError` | `errors.Is(err, ErrInputConflict)` | Fix the changed inputs/fingerprint; do not retry as transient work |
| `BZ002` | `StaleLeaseError` | `errors.Is(err, ErrStaleLease)` | Discard that worker's result and stop its dependent writes |
| `22023` / schema validation error | Database or validation error | Database or validation error | Fix invalid metadata or arguments |
| PostgreSQL deadlock/serialization failure | Original database error | Original database error | Retry the whole short operation with the same idempotency inputs, subject to a bounded retry policy |

The queue does not implement a domain result writer, retry scheduler service, automatic heartbeat loop, or a supervisor. Domain results requiring additional writes must be integrated with a fenced transaction designed by C; do not write result tables and then separately assume a later finish call makes those writes authoritative. Do not hold a lease-row lock during HTTP or model calls.

## Fingerprint version 1

Use `job_fingerprint(...)` in Python or `JobFingerprint(...)` in Go. This hashes an explicitly framed byte sequence, not a language-specific JSON serialization:

```text
SHA256(
  ASCII("bizdar-job-fingerprint-v1") || 0x00 ||
  frame(job_type) || frame(payload_ref) || frame(snapshot_sha256) ||
  frame(recipe_sha256) || frame(entity_id_or_empty) || frame(mission_id_or_empty)
)
frame(s) = uint32_big_endian(len(UTF8(s))) || UTF8(s)
```

Hashes use lowercase hexadecimal. UUID strings use canonical hyphens and lowercase; Python takes UUID objects, Go validates and normalizes UUID strings. The random job ID, worker ID, attempt count, and schedule do not change the computation's identity. Include relevant offer/channel/market context in the immutable snapshot or recipe, as appropriate.

The snapshot hash must identify the exact input bytes, even when the payload points to a database record. A record ID alone cannot detect changed data. The recipe must capture the processor/code revision, model checkpoint where relevant, schema/feature versions, and relevant runtime settings. Produce and retain its exact bytes once; another language hashes those same bytes rather than reserializing JSON. Metadata that changes behavior must be represented in these inputs. Optional tracing metadata in `extensions` cannot redefine the job's required fields.

The helper does not construct or verify the semantic completeness of a recipe. Four shared synthetic vectors test language agreement, including uppercase UUID normalization and absent identifiers. Existing saved fingerprints are not silently recomputed by this additive implementation.

## Artifact storage

Create a store under an ignored, private service-owned directory such as `data/artifacts/`. Both clients implement the same layout and return the SHA-256, byte count, path, and `urn:sha256:` reference:

```text
sha256/<first two lowercase hash characters>/<full lowercase hash>
```

Every operation requires an explicit nonnegative byte limit below 2^63-1. Writes consume at most the limit plus one byte from a conforming reader to detect overflow. The network transport must independently enforce its own request/decompression/byte budgets; this store does not account for downloaded bytes before the reader delivers them.

Publication streams into an exclusive temporary file on the same filesystem, hashes bytes, syncs and closes the file, then creates a hard link at the final digest path without replacing an existing file. It syncs the directories before returning. A duplicate publication verifies the existing content; corrupted content causes an error and is never silently repaired or overwritten. Reads check regular-file type, size limit, and SHA-256 before returning bytes. Reads materialize the bounded body in memory with buffer overhead, so set a realistic limit for the artifact class.

Traversal-like digests, symlink components, and nonregular files are rejected. The POSIX implementations target macOS and Linux with local filesystems supporting hard links and directory syncing. Keep all mutable store paths under one trusted service account; this is not a sandbox against another process with the same account modifying files. Go's rooted filesystem confines operations, and Python opens shard directories relative to directory descriptors without following symlinks.

The byte store does not create `evidence_artifacts` rows or invent MIME/URL/timestamps. The capture handler supplies truthful provenance and associates it only after successful publication. Different captures may point to the same bytes while retaining separate source records. Process termination can leave `.incoming-*` files or unreferenced complete blobs. A coordinated retention/recovery task must clean them after proving no active writer/reference needs them; do not delete them by age while workers run. Database commit and filesystem publication are not one atomic transaction.

## Budget interoperability and rollout

Both clients reserve and settle through the same PostgreSQL functions. Reservation IDs are immutable; replay must match allowances, accounting, job, budget, and extensions. Settlement can refund verified unused allowance once and cannot later be changed. Crashes and lease expiry do not automatically refund possible spending. A new seven-argument reservation function preserves extensions; the existing six-argument function remains a compatibility wrapper with empty extensions.

Apply `0004_shared_queue_lifecycle.sql` after the original three checksummed migrations before updating workers. Existing rows receive empty metadata. No existing migration or wire schema is rewritten. Quiesce old workers during rollout: old clients do not preserve the newly stored extensions on replays. Stop and investigate any preexisting job with a type outside the eleven contracted values; the migration rejects unsupported types rather than deleting or recategorizing work.

The shared ledger still does not implement per-host concurrency/cooldowns, actual SearXNG engine accounting, HTTP streaming admission, or browser transport hooks. A owns those acquisition controls; B's browser/evidence handlers must call the same control path. C owns deployment and health probes. These remain explicit dependencies for the autonomous integration gate.

Implementation choices were checked against primary documentation for [PostgreSQL clocks](https://www.postgresql.org/docs/current/functions-datetime.html), [pgx](https://pkg.go.dev/github.com/jackc/pgx/v5), [Python filesystem operations](https://docs.python.org/3.13/library/os.html), and [Go rooted filesystem operations](https://pkg.go.dev/os#Root).
