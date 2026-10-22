# Wire contracts and fixtures

The Python definitions under `src/bizdar/contracts/` are the editable source. `registry.py` adds cross-field constraints that are expressible in JSON Schema. `uv run bizdar contracts` exports frozen Draft 2020-12 artifacts under the domain folders. Commit source and exported artifacts together. Do not hand-edit generated JSON.

`make contracts` verifies that exports match their sources and runs the same valid/invalid fixture manifest through Python and Go. All businesses, payments, model outputs, URLs, and rankings in `fixtures/` are explicitly synthetic. They test interfaces; no model, discovery, or sales accuracy is established.

## Version policy

- Each message requires `schema_version: "1.0"`; IDs are UUIDs, timestamps require an offset and normalize to UTC in Python, hashes are lowercase SHA-256, and unknown fields are rejected.
- This first v1 is a reviewable baseline. Once consumers adopt an artifact, changes require a new artifact/version plus coordinated producer/consumer updates. Strict readers can reject even newly optional fields; do not assume additive changes are safe without checking consumers.
- Use the existing `extensions` object for optional namespaced metadata that consumers may ignore. It cannot redefine required fields, grant permissions, or introduce alternate score semantics.
- Keep new semantic rules compatible or explicitly version them. JSON Schema covers shape, types, bounds, and declared conditional rules. Entity correctness, uniqueness across rows, applicable model calibration, source permissions, and rank publication require their domain/database checks; schema validity is not factual proof.

## Change boundaries

Keep acquisition, intelligence, API, and shared-runtime messages aligned with their corresponding Python definitions and exported schema directories. Changes to common scalars, queue envelopes, registry/export tooling, and shared adapters require coordinated updates to both language clients and their fixtures. See the [system guide](../docs/starter.md) for component boundaries.

## Database interfaces available now

Python exposes `connect`, `migrate`, `JobQueue`, `BudgetLedger`, `ArtifactStore`, `job_fingerprint`, `suppress`, and `eligible_business_ids` under `bizdar.platform` modules. Go has `Queue`, `BudgetLedger`, `ArtifactStore`, and `JobFingerprint` in `internal/platform`. Both queue clients call the same enqueue/claim/heartbeat/finish/fail/reap SQL functions; both ledger clients call the same reservation/settlement functions. See the [runtime contract guide](../docs/runtime-contracts.md) for lifecycle rules, errors, byte layout, and rollout.

Queue calls use short committed transactions and reject callers already in a transaction. A claim returns a fresh lease token; heartbeat, failure, and completion require the current unexpired token. Completion and follow-up enqueue happen in the same transaction. Queue and reservation extensions persist. `input_fingerprint` must include the actual input/config/mission context; the shared helper provides a versioned snapshot/recipe framing algorithm. Replay retains the original job ID and schedule. Different inputs with the same fingerprint fail instead of silently overwriting work.

Reservations charge their maximum request/byte allowance before I/O. Settlement refunds only verified unused allowance, once; worker expiry never auto-refunds possibly spent resources. The shared ledger also enforces configured kind ceilings. Go transport separately enforces per-host admission and bounded transfers; the ledger alone is not a network controller. Upstream SearXNG wire bytes remain unknown and conservatively charged.

`intelligence/score-job-input.v1.json` nests the existing business/evidence shape with its identity constraints, limits each task to eight artifacts, and adds source/opportunity/service/language/cutoff context. The score worker rechecks source/business lineage and current admission/suppression, then returns an immutable assessment artifact through the existing job completion function. See the [model and worker guide](../docs/models.md). The daily measured-repair pipeline is a separate consumer path and does not automatically score every import.

Suppression filtering rechecks the current database for account ancestry and supplied campaign/domain/contact scope. It is not a complete jurisdiction/channel permission gate. Historical list IDs must be filtered when used; per-row contact/domain context must be supplied accurately. No historical rank is an authorization snapshot.

`api/cost-event.v1.json` is a contract for exact estimated/actual
costs and operator effort. Amounts and minutes are decimal strings with declared
precision. A monetary cost requires currency; an unknown monetary amount is
accepted only for explicitly unpriced operator time with minutes. Existing
schemas remain unchanged. Shared Python/Go fixtures include this new boundary.
