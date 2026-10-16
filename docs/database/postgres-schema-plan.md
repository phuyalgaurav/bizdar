# PostgreSQL database design

## Storage decision

Use self-hosted PostgreSQL 18 as the initial supported baseline, with native `pg_trgm` and optional full-text search. Add PostGIS only if actual spatial queries justify it. Embeddings can initially stay in versioned local arrays referenced by hashes; pgvector is optional after measuring retrieval needs. No hosted database subscription is required.

Use `uuid` identifiers generated once at ingestion, `timestamptz` for event times, `text` for external identifiers, `numeric` for money, and bounded integer/real fields for measurements. Keep ISO currency codes alongside monetary amounts. Do not silently compare monetary priorities across currencies without a dated, documented conversion rate.

Relational columns hold keys, lifecycle states, and query-critical fields. JSONB holds versioned source payloads and sparse feature values. Do not put the whole application in one JSONB business row. Large HTML, screenshots, and model artifacts live outside Postgres with file hash references.

## Logical schema

| Table | Important fields and relationships |
|---|---|
| `businesses` | `id`, canonical name, operating state, country, optional parent account, created/updated times |
| `locations` | `id`, `business_id`, address, coordinates, location state, timezone, category |
| `discovery_missions` | service scope, delivery/language constraints, market selection policy, budgets, capacity, status, config hash |
| `discovery_runs` | mission, bootstrap revision, start/cutoff, policy/model versions, cursor checkpoints, resource counters, completion reason |
| `source_registry` | publisher/source identity, base URL, access policy and decision origin, license/notice references, permitted uses, policy validity, independent health/quality states |
| `catalogs` | source, normalized root URL, connector type, parent discovery event, metadata hash, next check, cursor and health |
| `datasets` | catalog, publisher dataset ID, title/coverage/granularity, license evidence, candidate/admission status and reasons |
| `dataset_distributions` | dataset, provider resource ID, access/download URL, format, declared size, metadata hash, validation state |
| `schema_mappings` | dataset, schema fingerprint, target schema version, declarative transforms, sample hashes, validator/model versions, status |
| `source_releases` | `source_id`, dataset, release ID or synthetic snapshot hash, distribution/asset manifest, schema/mapping versions, ingestion run, retrieval time |
| `discovery_frontier` | mission/catalog, normalized URL or query fingerprint, parent event, arm key, priority, state, next eligible time, depth |
| `discovery_events` | run, ordered event ID, probe/arm, query/cursor/response hash, policy/selection decision, cost, pending/observed/censored reward, credited entity IDs, correction link |
| `search_queries` | discovery run/mission, query template/version, normalized query, locale, engine config hash, page, request/response artifact, errors, freshness/expiry, reserved/actual upstream cost |
| `search_results` | search query, result order, URL, title/snippet artifact reference, engine attribution where available, candidate identity/source link, verification state |
| `crawl_sessions` | verified domain, profile/config version, 8/20/50-page stage, branch/account scope, frontier checkpoint, counts/bytes, marginal evidence gain, stop reason |
| `source_records` | release, external ID, raw hash, original fields, canonical mapping/review state |
| `entity_links` | left/right entity or source mapping, relation type, evidence, decision, reviewer, superseded link |
| `web_properties` | business/location, canonical URL, registrable domain, relation and verification state |
| `contacts` | business, optional location, contact type, normalized value, source, verification state, jurisdiction |
| `evidence_artifacts` | content SHA-256, local path, MIME, bytes, fetch time, source URL, retention deadline |
| `observations` | business/location, artifact/source record, fact key, typed value, offsets, observed/event times, extractor revision |
| `observation_links` | supporting/contradicting/duplicate observation relations and review decisions |
| `service_catalog` | service definition, eligibility rubric, delivery constraints, version |
| `offer_versions` | service, scope, quote currency, price assumptions, effort/cost ranges, validity window |
| `opportunities` | business, optional location, service, lifecycle, assigned owner; represents a problem/offer opportunity |
| `feature_snapshots` | opportunity, cutoff time, feature-schema version, artifact hash, missingness and values |
| `feature_evidence` | feature snapshot + feature key → observation IDs and aggregation method |
| `model_versions` | model/checkpoint hashes, training split ID, code revision, metrics, language scope, calibration revision |
| `predictions` | feature snapshot, model version, offer/channel context, maturity, need distribution, outcome probabilities/uncertainty |
| `campaigns` | cohort definition, market, channel policy, offer, capacity, status, configuration hash |
| `ranking_runs` | campaign/cohort, cutoff, mode, model/config versions, status, published time, input fingerprint |
| `ranking_entries` | run, business, selected opportunity/prediction, rank position, sort keys, tie flag, explanation references |
| `jobs` | type, payload reference, fingerprint, status, availability, lease token/expiry, attempts, error class |
| `host_budgets` | host, next allowed time, robots decision, retry-after, failure window, policy revision |
| `outreach_attempts` | campaign, business/opportunity, channel, offer, eligibility snapshot, reviewed content, timestamp, selection probability |
| `sales_events` | attempt/opportunity, event type, event/effective times, reason, currency, amount, evidence, correction link |
| `cost_events` | opportunity/campaign, cost type, currency, money, operator minutes, estimated/actual flag |
| `suppressions` | scope, protected target fingerprint, reason, effective time, expiry if appropriate, provenance |
| `human_labels` | business/opportunity, task, label, evidence, annotator, split, adjudication, labeled time |
| `audit_events` | actor, operation, entity, timestamp, before/after hashes, reason |

Phase the tables by [delivery milestone](../implementation/implementation-roadmap.md). The source-discovery tables precede any business records: the system must be able to find, evaluate, and schedule datasets from an empty business database. These logical tables belong to one application, not separate services.

## Core invariants

- Catalog roots are unique on normalized URL within their provider identity; datasets on `(catalog_id, publisher_dataset_id)`; distributions on dataset plus stable resource ID, with a canonical URL/hash fallback where no ID exists. Do not remove arbitrary query parameters when canonicalizing signed or versioned URLs.
- Discovery frontier uniqueness is scoped to mission and URL/query fingerprint; preserve query parameters, pagination, and release context that change content. Identical mirrored assets can share captured bytes while retaining separate provider/license lineage.
- Immutable release manifests reference every used distribution and mapping. Active mapping uniqueness includes source schema fingerprint, target schema version, and mapping revision. An asset URL changing content without a provider version creates a new synthetic release hash.
- A source-policy decision has evidence, validity, rule version, and automatic/manual origin. Model confidence cannot grant permissions. Admission and contact eligibility remain independent.
- Discovery event sequence and reward corrections are append-only. First-discovery entity credit is unique per mission/reward definition; merges issue corrections instead of double-counting yield. Missing feedback is not a zero reward.
- Search cache identity includes normalized query, locale, engine configuration, and pagination; an engine failure is not a valid empty-result cache entry. Search snippets are candidates, not supported business observations. Retain engine attribution when supplied and mark it unknown otherwise.
- Crawl escalation and limits are scoped to verified domain/session across branches; creating a new branch candidate cannot reset the domain's allowance. Search-engine requests and browser assets participate in request/byte reservations; local search API calls do not stand in for upstream counts.
- `source_records` is unique on `(source_release_id, external_id)`. Cross-release matching preserves source history rather than discarding it.
- No unique domain constraint on `businesses`; legitimate branches and shared corporate sites exist.
- Contact deduplication is scoped to business/type/normalized value. Normalize domains case-insensitively; do not assume every email local part is case-insensitive or apply provider-specific dot stripping globally.
- An opportunity has one current active record for a business/location/service scope. Implement nullable scope uniqueness deliberately, e.g. `NULLS NOT DISTINCT`, rather than relying on default null uniqueness.
- Every prediction references an immutable feature snapshot and exact model/calibrator version. Raw model confidence and calibrated outcome probability are different columns.
- Money uses explicit currency and precision. `p_paid_90` is null until the validated outcome model is applicable. A missing value must never default to 0.30.
- Every ranking run is immutable after publication. `(run_id, business_id)` and `(run_id, rank_position)` are unique; rank positions are positive integers.
- Referential checks ensure a selected opportunity belongs to the ranked business and a prediction belongs to that opportunity, using composite keys or transactional validation plus tests.
- Predicted probabilities are finite and in [0,1]; need distributions sum to one within tolerance. Reject NaN/Infinity. Raw score fields have explicit semantics.
- Outcome events are append-only with correction/reversal links. Do not overwrite payment or opt-out history.
- Suppressions apply at business/account/contact scope and are rechecked when exporting or using historical lists.

## Index and access plan

Index frequently joined foreign keys, usually as the leading column of an appropriate composite index. Add B-tree indexes for `(business_id, observed_at DESC)`, `(opportunity_id, cutoff_at DESC)`, `(campaign_id, created_at DESC)`, and `(run_id, rank_position)`. Add a trigram index only to normalized names actually used by identity lookup. Add JSONB GIN indexes only for demonstrated query paths.

Use a partial ready-job index on `(available_at, id) WHERE status = 'pending'` and a separate index for expired leases. Avoid volatile `now()` conditions inside partial-index predicates. Small application connection pools are enough initially: a proposed total of 12 connections across Go, Python workers, and API, with administrative headroom. Measure before adding PgBouncer.

Index discovery work by `(mission_id, state, next_eligible_at)` and catalogs by `(next_check_at, id)`; keep metadata search on typed title/description fields with an optional full-text index. Source/mapping foreign keys need matching indexes for provenance queries. Reserve request/byte allowances atomically before workers perform I/O, reconcile actual use afterward, and fail closed when no budget remains. A crash cannot release spent allowance merely by expiring its lease.

Use batch `COPY` into staging followed by set-based upserts. Keep transactions short and tune autovacuum for churn-heavy job tables. Inspect representative `EXPLAIN (ANALYZE, BUFFERS)` results before creating more indexes. Partition observations or event history only when measured retention/query needs justify the complexity.

## Queue semantics

Claim jobs with `FOR UPDATE SKIP LOCKED` in a short atomic claim/update transaction. Set a random lease token, lease expiry, and attempt count before commit. The network call happens afterward. Completion requires both job ID and current lease token. Retry/expiry paths clear the old lease; stale completion cannot overwrite new work. [PostgreSQL SELECT locking](https://www.postgresql.org/docs/current/sql-select.html)

Write results and enqueue dependent work in one database transaction. Failed jobs preserve structured error records. A dead-letter view is operator-visible. No SQL lock is held while a model loads or a site responds.

## Rank publication and reads

Create a `building` run from a fixed input cutoff; insert entries, validate count/uniqueness/eligibility, then atomically publish the run and swap the campaign's current-run pointer. Failed runs never replace the last valid run. Deterministic ordering includes a final stable identifier. [PostgreSQL window functions](https://www.postgresql.org/docs/current/functions-window.html)

The UI paginates by `(run_id, rank_position)` with `rank_position > last_seen`, not a moving live query with OFFSET. Filtering within a published cohort preserves its original rank. A different globally reranked filter produces a new cohort/run, labeled accordingly.

Need and sales rankings have separate runs/modes. Unknown or ineligible leads remain queryable with reasons but do not receive fabricated need/cash scores. An administrative listing may assign row positions; those are not commercial ranks.

## Integrity, migration, and recovery acceptance

Use ordered, checksummed SQL migrations and a schema-version table. Test upgrades on a restored copy; take a backup before destructive migrations. Run application roles without superuser privileges and bind the database to the local/private interface.

Required checks include conflicting branch identity, repeated source imports, concurrent job claims, expired-worker completion, currency mismatch, stale score publication, event correction, suppression after list creation, and restore of evidence files alongside database references. A successful `pg_dump` alone does not prove recoverability; restore and query it.

Discovery checks include cursor replay, duplicate distributions, content changes under stable URLs, schema drift, concurrent budget reservations, delayed/corrected rewards, source retirement, and a zero-business bootstrap run. A source outage preserves past provenance and cannot silently manufacture new business records.
