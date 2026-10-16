# Feature and label contract

This contract makes the [ranking algorithm](ranking-algorithm.md) implementable without letting each worker invent feature meanings. Version it before producing training data. Every feature is evaluated as of the prediction cutoff and traces to observations or a declared offer assumption.

## Common representation

Each feature has `key`, `value`, `value_type`, `status`, `observed_at`, `event_at`, `source_observation_ids`, `extractor_version`, and `feature_schema_version`. Status is one of `observed`, `inferred`, `unknown`, `contradicted`, `stale`, or `not_applicable`. A null value requires a missingness reason; a boolean false must mean observed absence under a defined check, not a failed fetch.

Keep model-output features separate from measured features. Store model name/revision, raw option distribution, calibrator revision when applicable, and supported language. An evidence count counts independent originating facts, not URLs that repeat the same text.

## Initial features

| Feature | Type / production method | Missingness and interpretation |
|---|---|---|
| `identity_match_status` | Enum from verified source/domain matching | Conflicts require review; model confidence alone cannot verify identity |
| `operating_status` | Enum from current corroborated observations | Unknown is not closed |
| `country`, `sector`, `language` | Normalized categories with source lineage | Unsupported language gates automatic decisions |
| `buying_account_scope` | Independent, branch, parent-controlled, unknown | Used to avoid duplicate outreach to one purchasing account |
| `website_state` | Enum defined in data plan | Not-found-after-search remains weaker than confirmed absence |
| `identity_age_days` | Deterministic date difference | Compute outside the language model |
| `website_check_age_days` | Deterministic date difference | Stale technical evidence cannot support a current claim |
| `primary_contact_path_state` | Working, broken, unclear, not_observed, blocked | Inspection stops before submission; “working” means inspected navigation, not delivered enquiries |
| `primary_contact_path_error_count` | Count of reproducible errors in allowed checks | Errors must reference target URL and check conditions |
| `mobile_navigation_state` | Reviewed browser finding | A viewport tag alone does not prove usable navigation |
| `service_page_coverage` | Relevant services with observed explanatory pages / services in validated catalog | Unknown denominator yields null, not zero |
| `contact_information_consistency` | Agreement/conflict across independent owned sources | Syndication is not independent confirmation |
| `page_response_status` | Actual status/timeout category | HTTP success alone is not business or page correctness |
| `tls_check_state` | Valid, invalid, unresolved under a bounded standard check | Do not infer a vulnerability diagnosis |
| `lighthouse_metrics` | Optional measured values plus tool/version/profile | Lab conditions recorded; not real-user traffic or guaranteed revenue impact |
| `business_update_age_days` | Age of dated business-origin update | Retrieval date must not replace event date |
| `expansion_signal` | System 1 classification plus source span/date | Expansion is a timing proxy, not budget proof |
| `purchase_intent_class` | System 1 class from the ranking specification | Selling, hiring, hypothetical, historical, and third-party statements are hard negatives |
| `explicit_request_deadline` | Extracted date validated by deterministic parsing | Expired or ambiguous deadlines do not establish current urgency |
| `negative_intent_class` | Refusal, no_need, existing_provider, timing, unknown | First-party refusal may trigger suppression or a next-review date |
| `public_contact_route_state` | Observed email/phone/form route and verification level | Neither permission nor delivery can be inferred from presence alone |
| `source_diversity` | Count by original evidence family | Correlated providers are grouped |
| `contradiction_count` | Number of unresolved material conflicts | Do not average mutually exclusive facts into certainty |
| `critical_evidence_missing` | Boolean masks per required feature | Used for abstention and model context |
| `offer_scope`, `offer_currency`, `offer_price` | Versioned operator catalog | Assumptions are distinct from a prospect's stated budget |
| `delivery_hours_distribution` | Offer-level empirical distribution or marked scenario | No fabricated per-business delivery precision |
| `pre_sale_effort_distribution` | Measured campaign effort or marked scenario | Include time spent on failed leads |

Add review/platform popularity signals only when a permitted reliable source exists and ablation shows value. They are optional; the baseline must function without paid or restricted review APIs. A zero-count default for unavailable reviews would create a false signal.

## Service-specific rubrics

For website creation, a verified suitable existing site usually implies low creation need. For repair, score the observed severity and importance of the relevant broken path. For local content, score a documented business-information/service gap; do not claim poor search position without an appropriate measurement. For marketing management, qualification depends on business goals/intent and a viable offer, not simply an inactive social profile.

For every severity class, prepare at least five positive and five boundary/counterexamples during rubric development. Keep assessment evidence and service definition visible to reviewers. “Unknown” should be selected when the evidence cannot establish the relevant state, even if a plausible guess is easy.

## Outcome labels

| Label | Positive definition | Negative / censoring rule |
|---|---|---|
| `reply_30` | A relevant first-party reply within 30 days of the anchored attempt | No reply only after the full window; unreachable/bounced route also reported separately |
| `qualified_30` | Business confirms a relevant problem, appropriate buying role/process, and a plausible next step under a written rubric | A generic polite reply is not qualification |
| `paid_90` | Collected payment meeting the model's saved threshold within 90 days | Unmatured windows are censored; uncontacted businesses are unlabeled for this target |
| `collected_cash_90` | Sum of attributable cleared receipts less refunds in the window, in one currency | Invoiced/quoted value is not cash; reversals update the derived label version |
| `contribution` | Cash minus defined direct/delivery costs and valued effort | Save actual versus estimated cost components and outstanding commitments |

Separate qualifying-payment occurrence from net cash/refunds: a customer can meet `paid_90` and later produce negative contribution. Preserve both facts. An opportunity with several attempts has one outcome anchor under the campaign's attribution policy, not several independent paid labels.

## Training and audit invariants

Freeze feature snapshots before outreach, with cutoff timestamps enforced in queries. Never include future stage transitions, future labels, label-author comments, or business identifiers that memorize the training account. Group splits by account/domain/related locations. Rare categorical values need explicit handling; no uncapped one-hot encoding of every URL or phone.

For each training dataset, report feature coverage, missingness by sector/country, and exclusions. For each candidate model, perform grouped feature-family ablations: deterministic site evidence, System 1 decisions, activity/timing, offer economics, and quality/missingness. Remove features that do not help generalization or violate the data-purpose contract.

The feature registry records expected ranges, null semantics, source priority, freshness, allowed service contexts, and validation examples. Any semantic change increments the schema version and requires recomputation/re-evaluation; changing a column name alone must not silently change its meaning.
