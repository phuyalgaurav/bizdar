# Three-person ownership and parallel delivery

**Team plan updated: 20 October 2026.** Assign the roles to names at kickoff. The [shared foundation](shared-foundation-status.md) supplies contracts, migrations, Python/Go queue and budget clients, snapshot/recipe fingerprints, artifact storage, and configuration. The [first Person B slice](person-b-intelligence-status.md) adds an actual K2 runtime, score worker and provisional ranking; A's acquisition and C's domain product work remain pending. Read the [runtime contract guide](shared-runtime-contracts.md) before implementing a worker. This plan follows the [architecture](../architecture/system-architecture.md) and [milestones](implementation-roadmap.md).

## Assign the work by pipeline responsibility

| Person | Owns | First demonstrable result | Suitable strengths |
|---|---|---|---|
| A — Acquisition | SearXNG client/query planning, automatic catalogs/datasets, deep fetching, source planning, row validation/mapping, ingestion, identity and official-domain resolution | Starting with no business rows and no supplied dataset, acquire identifiable businesses with source lineage | Go, Python data processing, HTTP and crawling |
| B — Intelligence | Selected K2-Type runtime, evidence extraction and measurements, schema-decision adapter used by A, service need, ranking/evaluation, later outcome economics | Given agreed evidence inputs, return supported service decisions and reproducible provisional ranks | Python, ML, evaluation, data quality |
| C — Product and platform | Private SearXNG/Valkey service configuration, PostgreSQL/migrations, common Python utilities, API/workbench, outcomes/suppression, packaging/backups/integration | Browse agreed fixture leads, inspect evidence, record a result/opt-out, and run the common stack | Backend, PostgreSQL, UI, deployment |

Every task has one implementation owner. Another person can review, supply fixtures, or pair on a hard problem without becoming a second independent editor of the same module. Integration is a continuing responsibility, not a final phase assigned after three separate products are finished.

Use the [three-person completion checklist](three-person-completion-checklist.md) for each owner's concrete deliverables, required verification, joint acceptance run, and later model/revenue evidence gates. A task is not complete because its isolated module compiles.

## File ownership

| Owner | Planned paths |
|---|---|
| A | `cmd/bizdar-crawl/`; `internal/fetch/`, `internal/catalogs/`, `internal/frontier/`; `python/bizdar/discovery/`, `mapping/`, `ingest/`, `identity/`; `config/catalog-bootstrap/`, `config/discovery/`; acquisition-specific tests and fixtures |
| B | `python/bizdar/evidence/`, `models/`, `features/`, `ranking/`, `evaluation/`; `config/models/`, `config/ranking/`; intelligence-specific tests, labeling tools, and benchmark definitions |
| C | `python/bizdar/api/`, `platform/`; `internal/platform/`; common contract/export/embedding tools; workbench templates/assets; `migrations/`; runtime/development scripts and configuration; platform/integration tests; root Python packaging and lockfile; root README/docs index |

Create small modules under these paths. Do not put all Python models in one shared `models.py`, all business logic in `main.py`, or all settings in one file everyone edits. A owns Go module/checksum files. B specifies model dependency requirements; C integrates them into the common Python dependency lock. Avoid three separate Python environments with incompatible dependency definitions.

Documentation follows domain ownership: A maintains acquisition docs; B maintains models/ranking/evaluation docs; C maintains database/operations/product/sales docs. Cross-domain architecture, governance, and decision changes have C as the editing coordinator and the affected domain owner as reviewer. Root navigation changes go through C.

## Shared boundaries with a single steward

| Shared surface | Editing steward | Required coordination |
|---|---|---|
| PostgreSQL schema and migration sequence | C | A/B propose fields and query needs; C authors migrations before dependent writes merge |
| Common IDs, job envelope, errors, timestamps, and version rules | C | All three agree to v1; affected producers and consumers review changes |
| Python/Go queue and ledger clients, fingerprints, and artifact byte layout | C | A/B consume `platform` implementations; no separate `internal/jobs` queue, local fingerprint variant, or custom artifact path |
| Acquisition payload schemas and fixtures | A | B/C review the fields they consume |
| Model/evidence/ranking schemas and fixtures | B | A reviews schema-decision inputs; C reviews stored/displayed outputs |
| API schemas and outcome/suppression operations | C | B reviews outcome-label semantics; A/B consume suppression/correction operations |
| Common Python dependency lock and runtime configuration | C | A/B submit dependency requirements and compatibility evidence |
| Model checkpoint loading and inference endpoint/library | B | A/C use this adapter; they do not create separate model servers |
| Network access and request/byte/host budgets | A | B's browser/evidence jobs and C's runtime use the same acquisition controls |
| SearXNG runtime configuration and lifecycle | C | A owns query/client/engine requirements and upstream accounting; C edits deployment/config; B consumes captures |
| End-to-end integration harness and release decision | C | Each person fixes failures in their own domain and supplies relevant fixtures |

Contract schemas belong under `contracts/common/`, `contracts/jobs/`, `contracts/acquisition/`, `contracts/intelligence/`, and `contracts/api/`, with the stewards above. Share definitions by reference; do not independently redefine business IDs or job states in each language.

The initial editable definitions are `python/bizdar/contracts/{common,jobs,acquisition,intelligence,api}.py`, with generated JSON artifacts and common registry/export tooling. A/B steward their matching domain modules; C coordinates common/export/API changes. Review source, generated artifacts, and fixtures as one interface change.

Owning migrations does not mean C writes every SQL query. A/B own their domain persistence/query code against the agreed schema. Corrections from the workbench call domain operations rather than silently bypassing identity, feature invalidation, or ranking rules.

## Agree on six contracts before parallel implementation

Spend the first joint session fixing these inputs, outputs, and example records. C coordinates the session; domain stewards write the resulting schemas and fixtures. A contract is usable when both producer and consumer can validate the same example without importing each other's application internals.

| Contract | Producer → consumer | Minimum agreed contents |
|---|---|---|
| Job and budget envelope | Workers ↔ common queue | Job ID/type/version, input reference/fingerprint, optional entity ID, lease token/deadline, attempts, reservation ID, outcome/error semantics |
| Source candidate and record | A → admission/ingestion and workbench | Catalog/dataset/distribution/release IDs, publisher, coverage, access/license evidence, schema/sample hashes, admission reasons, raw record reference |
| Business and captured evidence | A → B and C | Stable business/location IDs, identity state, candidate/verified URLs, artifact hash/path/MIME, capture time, source lineage, missingness |
| Schema-decision request/result | A ↔ B | Versioned field candidates, names/types/units/sample values; selected mapping or unknown; evidence references, model revision, raw decision semantics |
| Observation, prediction, and rank | B → storage and C | Typed service findings, evidence references, model/feature versions, unknowns, maturity, rank run/position and sort reasons; nullable purchase probabilities |
| Sales event, correction, and suppression | C → A/B consumers | Account/opportunity/attempt IDs, event/effective time, event type, monetary currency/amount where relevant, correction reference, suppression scope and immediate eligibility effect |

Agree on UTC storage, ID creation, branch/account identity, retry versus permanent error, missing versus false values, and artifact ownership. Keep the full definitions in contracts, following the existing schema/ranking plans; this table is a handoff checklist, not a competing schema.

Strict v1 readers reject unknown fields. Even optional additions require consumer compatibility checks and a coordinated artifact/version update; namespaced optional metadata can use the existing `extensions` object. Required-field removals, type changes, renamed states, or changed score semantics require a new version and consumer changes before activation. Never change a field because “my part works” while another person's consumer still expects the old meaning.

## Resolve responsibilities that would otherwise overlap

- **A controls the discovery loop.** A selects source probes, market cells, query refinements, and acquisition priorities. B provides typed model decisions and measured quality feedback; B does not implement a competing discovery orchestrator.
- **A resolves business identity.** B may supply identity-consistency decisions through its model adapter; A owns the final attachment/merge policy and reversible links. C exposes correction actions through those operations.
- **B interprets evidence.** A captures artifacts and provenance; B extracts service findings, negative evidence, features, and predictions. Browser inspection belongs to B, with all outbound requests subject to A's shared acquisition controls.
- **B owns every ranking formula and rank snapshot definition.** C renders stored results and filters a fixed run; the UI must not secretly calculate another priority score.
- **C owns the suppression operation.** A/B must check its current result at their relevant gates. C rechecks it on export/action, including old rank lists. A new source import cannot clear an opt-out.
- **C coordinates shared infrastructure.** Shared Go and Python queue/ledger/store clients already exist. A/B implement handlers and scheduling around them. C coordinates changes to both clients and the SQL lifecycle; neither domain creates its own lease, budget, fingerprint, or storage rules.

## Parallel work and integration order

The sequence below is dependency-driven. Days are example kickoff slots, not a delivery estimate for an unknown team's experience or availability.

| Stage | A works on | B works on | C works on | Joint gate |
|---|---|---|---|---|
| Joint kickoff | Source inputs, identity and capture requirements | Evidence/model/ranking requirements | IDs, schema, jobs, persistence and API requirements | Agree v1 contracts, fixtures, ownership, and initial resource limits |
| First independent slice | One live catalog path and bounded fetcher; emit contract-valid captured records | Hardware/model feasibility and extraction/ranking over captured fixtures | Minimal migrations, Python queue utilities, fixture-backed lead/evidence/outcome UI | All three consume the same IDs, states, and evidence references |
| First integration | Automatic ingestion and identity resolution for a small supported cohort | Process real captures and publish provisional service ranks | Display real records, expose lineage, persist an outcome and opt-out | Empty database → discovered businesses → evidence → ranked list; no supplied dataset |
| Acquisition and intelligence expansion | Additional catalog types, linked catalog discovery, mapping validation, source-failure recovery | K2/Laya comparison, unsupported-evidence handling, rank reproducibility | Suppression/export checks, backups/restore, errors and progress views | Source failure does not stop healthy sources; opt-out removes export eligibility |
| Quality and commercial pilot readiness | Discovery/mapping/identity audits and scheduler baselines | Independent labels, decision/rank evaluation, later calibrated economics | Reproducible integration run, sales ledger, release documentation | Existing milestone acceptance gates pass; provisional claims stay labeled |

Use captured fixtures for independent development, explicitly labeled as fixtures. They unblock B/C while A builds discovery. They do not count as proof of the autonomous product. B's expensive model feasibility work starts immediately rather than after acquisition is complete.

The first integration should use a small cohort, for example 10–20 businesses, to expose interface failures quickly. That number is not sufficient for accuracy claims. Broaden to the existing acquisition/evaluation targets after the pipeline functions. Do not build a polished full workbench, multiple sophisticated agents, or a tuned economic model before this path exists.

## Map the existing backlog to people

| Backlog items | Single owner | Dependencies and supporting work |
|---|---|---|
| B01 model/runtime feasibility; B07 features/adapters; B08 ranking; B11 model evaluation; B12 learned economics | B | C provides schema/runtime contracts; A provides real captures; B12 waits for actual matured outcomes |
| B03 discovery/admission/mapping/ingestion; B04 identity; B05 fetch/budgets; B13 coverage/adaptive discovery | A | C provides schema/queue contract; B supplies typed decisions where needed |
| B02 schema/backups; B06 workbench/corrections; B09 eligibility/outcomes; B10 sales workflow; B14 end-to-end discovery benchmark harness | C | A/B supply their domain operations, fixtures, metrics, and fixes; C does not become the author of their algorithms |
| B15 search integration; B16 progressive deep crawling | A | C supplies private SearXNG/Valkey deployment/config as a separate owned task; B supplies K2 decisions and rendering analysis |

Split large backlog items into PR-sized tasks with one owner, owned paths, consumed/produced contract versions, dependencies, reviewer, and an observable acceptance result. “Build AI” and “build backend” are too vague to keep work independent.

## Git and local development rules

Keep one repository and one integration branch, `main`. Each person works in a separate clone; use separate Git worktrees if they must share a machine. Give each developer a separate development database and ignored data directory. Never run schema experiments against another person's database. Share permitted model files through read-only storage if useful, but not mutable environments, tokens, or runtime data.

Create short-lived feature branches with role prefixes, such as `discovery/ckan-pagination`, `intelligence/need-decisions`, and `platform/lead-evidence-view`. These are examples of future branches, not branches created by this documentation. Avoid a permanent branch per person: integration becomes harder as each branch accumulates unrelated changes.

For every change:

1. Start from current `main` and claim a bounded task with its owned paths.
2. Stay within those paths. Request a shared contract/schema/dependency change from its steward before building on an incompatible assumption.
3. Submit one coherent pull request with the input/output contract, migration impact, verification, and evidence of the intended behavior.
4. Request peer review for boundary changes, including the affected consumer where available. C coordinates merge order. Peer review is recommended, including for C's changes, but the user removed mandatory GitHub approval on 20 October 2026: zero required approvals and no last-push approval requirement. Required checks and the other branch protections remain enabled.
5. Merge shared contracts/schema first, then producers and consumers in a compatible order. Recheck against current `main`; do not hand-resolve another person's domain logic without their review.
6. Integrate a small working slice frequently, ideally each working day. Applied migrations are append-only: add a migration instead of rewriting one another developer has run. C allocates final migration ordering.

Use a 10-minute daily coordination pass: changed interfaces, blocked dependencies, next integration result. Each person remains responsible for tests in their domain; C owns the combined harness. Run relevant checks locally with existing resources, so the plan does not depend on paid CI or expiring credits.

## Private GitHub and the $0 constraint

GitHub documents limited features for free private repositories. CODEOWNERS-based ownership and protected branches in private repositories require eligible paid plans; do not assume these rules are technically enforced on GitHub Free. Use this ownership document, normal pull requests, peer review, and the designated merge coordinator as the no-additional-spend baseline. If an existing account plan includes enforcement, enable it as an improvement. [GitHub plans](https://docs.github.com/en/get-started/learning-about-github/githubs-plans), [code owners](https://docs.github.com/en/repositories/managing-your-repositorys-settings-and-features/customizing-your-repository/about-code-owners), [protected branches](https://docs.github.com/en/repositories/configuring-branches-and-merges-in-your-repository/managing-protected-branches/about-protected-branches).

Separate branches prevent people overwriting the same checkout; ownership and stable contracts prevent semantic collisions. The first joint deliverable is the contract-and-fixture set, followed promptly by a real automatic discovery-to-ranking slice.
