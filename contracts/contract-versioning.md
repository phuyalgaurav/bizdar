# Wire contracts and fixtures

The Python definitions under `python/bizdar/contracts/` are the editable source. `registry.py` adds cross-field constraints that are expressible in JSON Schema. `uv run bizdar contracts` exports frozen Draft 2020-12 artifacts under the domain folders. Commit source and exported artifacts together. Do not hand-edit generated JSON.

`make contracts` verifies that exports match their sources and runs the same valid/invalid fixture manifest through Python and Go. All businesses, payments, model outputs, URLs, and rankings in `fixtures/` are explicitly synthetic. They test interfaces; no model, discovery, or sales accuracy is established.

## Version policy

- Each message requires `schema_version: "1.0"`; IDs are UUIDs, timestamps require an offset and normalize to UTC in Python, hashes are lowercase SHA-256, and unknown fields are rejected.
- This first v1 is a reviewable baseline. Once consumers adopt an artifact, changes require a new artifact/version plus coordinated producer/consumer updates. Strict readers can reject even newly optional fields; do not assume additive changes are safe without checking consumers.
- Use the existing `extensions` object for optional namespaced metadata that consumers may ignore. It cannot redefine required fields, grant permissions, or introduce alternate score semantics.
- Keep new semantic rules compatible or explicitly version them. JSON Schema covers shape, types, bounds, and declared conditional rules. Entity correctness, uniqueness across rows, applicable model calibration, source permissions, and rank publication require their domain/database checks; schema validity is not factual proof.

## Ownership

Common scalars, queue envelopes, registry/export tooling, and API operations are coordinated by C. A stewards acquisition shapes; B stewards intelligence shapes. Their corresponding Python modules and exported schema directories are the same change boundary. The root Go validator is shared tooling; `internal/fetch`, `internal/jobs`, crawler/domain modules, model serving, and the workbench remain separate follow-up tasks.

## Database interfaces available now

Python exposes `connect`, `migrate`, `JobQueue`, `BudgetLedger`, `suppress`, and `eligible_business_ids` in `bizdar.platform`. Go workers can call `bizdar_claim_job`, `bizdar_reap_jobs`, `bizdar_reserve_budget`, `bizdar_settle_budget`, and `bizdar_is_suppressed` against the same PostgreSQL schema. Go's application queue client is not implemented by the contract checker.

Queue calls use short committed transactions. A claim returns a fresh lease token; completion requires the current unexpired token. Completion and follow-up enqueue happen in the same transaction. `input_fingerprint` must include the actual input/config/mission context; replay retains the original job ID and schedule. Different inputs with the same fingerprint fail instead of silently overwriting work.

Reservations charge their maximum request/byte allowance before I/O. Settlement refunds only verified unused allowance, once; worker expiry never auto-refunds possibly spent resources. This ledger is implemented and tested. Transport hooks, per-host scheduling, engine instrumentation, and actual streaming cutoffs still belong to acquisition work; the ledger alone does not enforce them.

Suppression filtering rechecks the current database for account ancestry and supplied campaign/domain/contact scope. It is not a complete jurisdiction/channel permission gate. Historical list IDs must be filtered when used; per-row contact/domain context must be supplied accurately. No historical rank is an authorization snapshot.
