# Architectural decisions, assumptions, and risks

## Accepted planning decisions

| ID | Decision | Reason and tradeoff |
|---|---|---|
| D01 | PostgreSQL is the authoritative business/evidence/outcome store | Relational integrity, provenance, and reproducible ranking outweigh an early distributed design |
| D02 | Go fetcher/scheduler + Python ML/API | Uses each language where useful; shared contracts prevent divergent scoring logic |
| D03 | Single-host deployment first | Meets the no-provider-spending constraint; availability and scale are bounded by existing hardware |
| D04 | IFM/K2-Type-0.9B is the selected runtime decision model | Explicit user selection on 16 October; hardware compatibility, task quality, and Laya superiority remain separate gates |
| D05 | GLiNER/Laya remain offline comparison baselines | No automatic replacement of the selected K2 runtime; unsupported work remains pending/unknown |
| D06 | A model extracts decisions; supervised economics rank sales actions | Public text confidence does not directly measure willingness to pay |
| D07 | Need and sales priority are separate views | High technical need alone can target businesses unlikely to buy |
| D08 | Unique ranks, honest equal probabilities | Total ordering is a product requirement; fabricated score uniqueness is not |
| D09 | Cold-start rankings explicitly provisional | Avoids fake conversion accuracy before outcome labels exist |
| D10 | Automatic international catalog/dataset discovery plus verified first-party evidence | Removes user dataset work; bounded market slices limit cost and admit incomplete coverage |
| D11 | Human-reviewed initial outreach workflow | Keeps factual review, offer selection, and outcome feedback close to the operator |
| D12 | Outcome windows and model snapshots are immutable | Prevents leakage and lets old decisions be audited |
| D13 | Local backups and bounded resource controls precede expansion | Recoverability and sustainable operation are production requirements |
| D14 | Autonomous acquisition is mandatory from the first release | Bundled catalog roots bootstrap search; datasets, new catalog links, mappings, refreshes, and provisional ranks require no user imports |
| D15 | Known-compatible sources auto-admit; ambiguous candidates are isolated | Source uncertainty must not force per-dataset onboarding or stop the whole mission |
| D16 | Adaptive discovery is measured against a simple scheduler | Novel usable entities and actual resource use matter; paper benchmarks do not establish Bizdar's advantage |
| D17 | Self-hosted SearXNG is the selected web-search service | Adds web discovery without a paid search API; engine availability and upstream fan-out remain constraints |
| D18 | Progressive deep crawling is the target profile | Search, sitemap traversal, 8/20/50-page inspection, selective rendering, and change detection increase useful coverage; site limits and global resources still apply |

## Open choices with defaults

| Choice | Known information | Working default | When to resolve |
|---|---|---|---|
| Deployment hardware | User says undecided | Existing resources only; choose from measured feasible profiles | M0 before deployment |
| Launch country/cities | International is confirmed | Planner probes supported country/city cells and selects two metros from measured usable coverage | Automatic M1 selection within mission constraints |
| Initial sectors | No selection yet | Planner samples home services, auto repair, and commercial cleaning; selects two matching delivery constraints | Automatic M1 selection |
| Offer pricing | No rates supplied | Explicit operator worksheet; examples remain hypothetical | Before evaluating commercial value |
| Internal hourly cost | Not supplied | Must be stated for contribution calculations | Before commercial pilot |
| Contact channel/policy | Not supplied | Reviewed manual workflow after jurisdiction/recipient check | Before contact eligibility |
| Inference budget | Hardware-dependent | Short evidence packets, one resident model | M0 profiling |
| K2 fine-tuning recipe | Full upstream training pipeline unavailable | Validate frozen model + calibrated/fused heads first | After error analysis and labels |

These defaults allow engineering planning to continue. They are not facts about the user's current business, selected prices, or already-authorized outreach.

## Risk register

| Risk | Early indication | Mitigation / decision |
|---|---|---|
| Wrong business/site identity | Same-name or directory assignments in audit | Corroborating identity, reversible links, precise official-domain evaluation |
| Sparse data creates false high need | Blocked/unresolved records rise to the top | Unknown states, coverage reporting, abstention, manual review |
| No willingness despite real need | Replies reject relevance/budget/timing | Narrow offer/segment, record reasons, use actual outcomes |
| Label scarcity | Few matured paid outcomes | Keep purchase probabilities provisional, pool carefully, continue learning curves |
| Vendor benchmark fails to transfer | Good public benchmark, weak Bizdar precision | Domain test before model promotion; retain strongest feasible baseline |
| K2 cannot run on available hardware | CUDA-only path or memory/runtime failure | Implement/test K2 compatibility on existing resources or report unresolved deployment; no silent alternate model |
| Search fan-out hides costs/load | One local search produces several upstream calls | Per-engine health, conservative/exact accounting labels, explicit upstream budget integration |
| Overconfident prediction | Reliability curve drifts; high-confidence errors | Recalibration/abstention and campaign-specific monitoring |
| Feedback selection bias | Only top-ranked accounts receive labels | Stratified exploration, propensities, randomized policy evaluation |
| Capacity bottleneck | Sales grow but delivery overruns destroy margin | Capacity-constrained selection, scoped offers, recorded actual effort |
| Free source becomes inaccessible | Terms/rate/schema changes | Connector pause, retained provenance, alternative permitted data |
| Catalog looks useful but contains aggregates | Business keyword matches with no identifiable entities | Preview row granularity and required identity fields before automatic ingestion |
| New-source exploration wastes bandwidth | Novel files rise while useful entity yield stalls | Bounded probes, deduplication, measured resource cost, baseline scheduler comparison |
| Human input becomes a hidden dependency | Run waits for a dataset URL or column mapping | Fresh-bootstrap acceptance forbids dataset-specific intervention; defer candidate and continue |
| Hidden infrastructure spend | Trials or API keys become required | No billable dependency baseline; stop instead of upgrading automatically |
| Restored data revives opt-outs | Suppressed contacts reappear | Protected suppression ledger and restore/reimport checks |
| Documentation drift | Versions, folder names, or schemas disagree | Versioned decisions, link checks, source refresh at each milestone |

## Alternatives deliberately deferred

An autonomous agent per business adds unpredictable runtime without evidence of improved leads. A generative LLM asked to invent a score is not a calibrated ranker. A custom transformer trained from scratch is incompatible with the initial resource budget. A vector database is unnecessary before a concrete retrieval workload. A worldwide import is wasteful before a segment proves profitable. Paid APIs and expiring free credits conflict with the operating constraint.

These alternatives can be reconsidered only when a measured bottleneck or validated opportunity justifies them. Do not add infrastructure merely because it is new.

## Planning and implementation status

The initial source-grounded documentation set is published. Implementation has now started with shared contracts, migrations, worker/resource primitives, suppression checks, and configuration; the [foundation handoff](../implementation/shared-foundation-status.md) records tested behavior. Documentation and primitive tests do not establish live acquisition, K2 accuracy, search deployment, outreach, or commercial results.
