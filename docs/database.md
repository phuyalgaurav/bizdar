# Database and persistence

PostgreSQL is the authoritative store for business state, coordination, eligibility,
rank publication, and sales history. Captured bytes and large immutable JSON
documents live in the private content-addressed filesystem store. PostgreSQL rows
retain their references and provenance. Valkey is only search cache.

The source of truth is the append-only [migrations](../db/migrations) directory,
currently `0001`–`0022`. Apply new migrations; never rewrite an applied file.
[database.py](../src/bizdar/platform/database.py) checks migration hashes.

## Data groups

| Group | Main relations | Purpose |
|---|---|---|
| Discovery | `discovery_missions`, `source_registry`, `source_releases`, `source_records` | Mission scope, policy, publisher snapshots, and original records. |
| Business identity | `businesses`, `locations` | Canonical business/account relationships, revisions, operating state, and locations. |
| Evidence | `evidence_artifacts` | Hash, URL, capture time, MIME, size, and expiry for retained bytes. |
| Coordination | `jobs`, `resource_budgets`, `budget_reservations` | Leases, retries, fenced completion, global and kind-specific spending. |
| Intelligence | `opportunities`, `feature_snapshots`, `predictions`, `prediction_assessments`, `prediction_contexts` | Service-specific inputs/results and immutable replay/context references. |
| Saved ranking | `ranking_runs`, `ranking_entries`, `campaign_rank_heads` | Immutable ranked cohorts and current published heads. |
| Daily delivery | `daily_deliveries`, `daily_delivery_heads` | First delivery and current measured repair proof. |
| Operator workflow | `offer_versions`, `campaigns`, `contact_routes`, `campaign_policies`, `campaign_policy_heads`, `opportunity_reviews`, `outreach_attempts`, `reviewed_exports` | Offers, permissions, reviewed actions, and export context. |
| Sales and costs | `sales_events`, `cost_events` | Exact amounts, outcomes, operator time, and correction chains. |
| Suppression/audit | `suppressions`, `suppression_commands`, `workflow_commands`, `audit_events` | Durable holds, idempotency, and append-only history. |

Several discovery results and current observations are indexed through audit
events and immutable artifact references. There is no separate table for every
concept in the UI. Read the relevant producer and `api/data.py` before inventing
new tables from screen labels.

## Transactions and publication

Workers use short committed database operations around external work. Network
and inference calls do not run while holding a queue-row transaction open.
Authoritative SQL functions enforce leases, reservation semantics, uniqueness,
and publication. Use the shared clients in [runtime contracts](runtime-contracts.md).

Rank publication in [platform/ranks.py](../src/bizdar/platform/ranks.py) replays
assessment and capture references, verifies the candidate snapshot and current
policy/suppression, and publishes under the active `rank_refresh` lease through
`bizdar_publish_rank`. Prediction records, saved entries, and the current rank
head commit together. A rolled-back or stale completion does not leave an
authoritative partial list. Reads page by saved rank position rather than
recalculating ranks.

Daily delivery has a separate SQL entrypoint and current-proof predicate. It
serializes publication and keeps immutable first-discovery history distinct from
current evidence. There is no daily result cap, and proof can refresh across days. Suppression or changed evidence can hold
a historical entry immediately without deleting its history. Migration `0022`
also holds legacy single-link targets and rejects working, offered direct-contact,
or unchecked alternatives at the SQL publication/current-read boundary.

## Runtime permissions

`services migrate` applies migrations with the commissioning administrator and
provisions the checkout's managed roles:

| Role | Allowed boundary |
|---|---|
| Owner | Non-login schema owner. |
| Worker | Reads plus queue/budget and fenced publication functions; no raw table writes or DDL. |
| Reader | Read-only application views/state and suppression lookup. |
| Operator | Typed workflow, ledger, suppression, and reviewed-export functions; no raw table writes or queue control. |

Functions with elevated privileges use pinned search paths. Runtime logins are
not superusers and cannot create roles/databases. Job lease tokens are not exposed
as unrestricted reader data. Reprovision roles after migrations to include newly
allowed objects; do not broaden grants merely to make a direct producer run.
Acquisition/identity deployment still needs restricted fenced writer interfaces;
the local controller presently uses the commissioning connection for those stages.

The workbench uses separate reader/operator connections; daily repair publication
uses the worker function. Administrator credentials are reserved for controlled
migration, provisioning, acquisition commissioning, and recovery tasks.

## Backup boundary

A database dump alone cannot recover evidence files. A copied artifact directory
alone cannot recover authoritative business, rank, suppression, or sales state.
Use the coordinated encrypted snapshot and current hold journal in the
[recovery runbook](operations/recovery.md). Restores stay quarantined until their
specific current-hold replay passes; copied historical approvals do not grant
fresh contact permission.
