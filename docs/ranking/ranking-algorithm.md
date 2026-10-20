# Ranking specification

## Contract: meaningful scores and unique positions

Rank opportunities using evidence, supervised labels, and measured economics. Maintain a **Need ranking** for each service and a **Sales priority ranking** for the chosen campaign. The latter serves the commercial objective; the former answers how much a business needs a particular improvement.

Each ranked business receives a unique integer position within its saved cohort. Two leads may honestly share the same predicted probability or need value. Never add random noise, UUID-derived decimals, or infinitesimal score offsets to pretend the model can distinguish them. Preserve full numeric precision for ordering, show reasonable rounded values, and expose an `effectively_tied` indicator when differences are practically insignificant.

## 1. Rank the right unit

The prediction unit is `(business/account, service, offer_version, channel, as_of_time)`, with location-specific evidence where appropriate. Website creation, repair, local search, and marketing require different models/rubrics. Aggregate to one primary sales opportunity per business/account for a campaign; retain alternatives for review.

Do not sum several service probabilities to create company-wide intent. If selecting the maximum estimated value across offers, evaluate that selection policy on held-out data to account for optimistic selection. Do not contact separate branches when buying authority is centralized.

## 2. Eligibility before optimization

Hard exclusions: active suppression, verified closure, incompatible source/contact policy, known identity conflict, unsupported offer, or delivery capacity unavailable. Review gates: unresolved identity, unsupported language, missing critical evidence, stale contact claim, and materially conflicting observations.

Exclusion is separate from need. A suppressed business may have a high historical need score but is never an eligible sales action. No model can override these gates.

## 3. Feature contract: consider the data without counting everything blindly

The concrete initial fields and label semantics are specified in the [feature and label contract](feature-and-label-contract.md).

For opportunity i and service s, construct `x(i,s,t)` from all relevant, permitted evidence available before cutoff t:

- Direct findings: functioning paths, observed defects, relevant service content, technical measurements.
- Context: country, sector, business/location scope, supported language, activity evidence.
- Intent: explicit buying requests, negative intent, timing, first-party replies available at the appropriate stage.
- Contact route: presence, verification, channel compatibility; permission is a separate gate.
- Commercial offer: scope, price/currency, delivery effort/capacity, historical operator performance.
- Quality: source identity, age, contradictions, support counts after deduplication, extraction confidence, and missingness indicators.

Retain every acquired field in the evidence layer where permitted, but do not automatically feed irrelevant, private, duplicate, future, or unstable fields to the model. Mask missing features explicitly. Group repeated evidence by originating fact. Test feature usefulness through ablation and out-of-time performance. This is more reliable than a flat “website 30 + social 30 + contact 30” rule.

Do not estimate business revenue from review count, map prominence, neighborhood, or visual appearance. Activity and capacity proxies may be weak predictive features after validation, with clear labels.

## 4. Service need model

Human reviewers assign an evidence-based severity label `Y_need ∈ {0,1,2,3,4}` for each service. `unknown` is a separate unscorable state, not class zero.

| Class | General interpretation; refine per service |
|---|---|
| 0 | Adequate relevant solution observed; no material supported gap |
| 1 | Minor improvement with limited demonstrated impact |
| 2 | Material gap, but the main customer path remains usable |
| 3 | Major gap in a relevant customer path, supported by evidence |
| 4 | Critical relevant path failure or directly confirmed urgent unmet need |

The System 1 classifier reads compact evidence packets and predicts structured gap/intent classes. A domain-trained ordinal head or calibrated multiclass head estimates `P(Y_need=k | x,s)`. A tabular model can fuse these outputs with deterministic measurements and missingness. Train the fusion with out-of-fold upstream predictions, not in-sample logits.

Define `Need(i,s) = 25 × Σ[k=0..4] k × P(Y_need=k | x(i,s,t))`.

This is an expected severity on a 0–100 scale, **not** purchase probability. Unknown critical evidence results in abstention. The severity rubric defines the scale; learned parameters determine feature influence. Compare an ordinal model against calibrated multiclass prediction instead of assuming ordinal structure always helps.

## 5. Buying intent is a separate decision

Classify evidence as `explicit_relevant_purchase_request`, `first_party_interest`, `indirect_timing_signal`, `no_observed_intent`, `negative_intent`, or `unknown`. Require an evidence span and date. A company selling websites, hiring an employee, quoting an old event, or mentioning someone else's request must not be classified as buying our service.

Public inferred intent should never be labeled “confirmed buyer.” Model confidence that text expresses intent does not equal the probability that a sale will close.

## 6. Outcome model and expected contribution

The main initial sales target is: **at least the configured minimum payment is collected within 90 days of the first eligible outreach attempt for this opportunity and offer**. Save that threshold, attribution policy, and window with the model. Track 30-day reply/meeting outcomes separately for faster feedback.

Let `p90 = P(qualifying payment by day 90 | pre-contact x, offer, channel, contact policy)`.

Let `M90` be contribution conditional on that payment: cash expected to be collected within the window, minus refunds/collection costs and delivery commitments attributable to that cash, including committed work that falls after the window. Value operator delivery time at a declared internal hourly rate. Let `Cpre` be expected research, outreach, qualification, and proposal cost across all attempted leads, also including operator time.

Then `EC90 = p90 × E[M90 | qualifying payment, x, offer] − E[Cpre | x, offer]`.

Use conditional margin estimates; do not multiply unrelated point estimates for budget, close rate, and project price. Model jointly dependent uncertainty through bootstrap/model draws and observed offer-level outcome distributions. A later survival/cash-flow model can represent multiple payments and horizons explicitly. Do not call this causal uplift: it predicts outcomes under the observed contact policy.

Start with regularized logistic regression as a probability baseline and CatBoost as the principal nonlinear candidate. Candidate features include System 1 outputs, technical measurements, missingness, and offer context. Calibrate on a separate chronological slice. A model trained for pairwise ranking alone does not produce payment probabilities.

Optional LambdaMART/CatBoost ranking experiments can optimize within-cohort ordering, but promotion requires better held-out commercial utility. Ranker scores are not substituted into the money formula as probabilities. [CatBoost research](https://arxiv.org/abs/1706.09516)

## 7. Uncertainty and selection under capacity

Produce `EC90` estimates across grouped bootstrap refits and conditional economic scenarios. Define a conservative priority `Q20(EC90)`, the 20th percentile of those estimates, for the exploitation queue. This percentile is a declared risk preference, not a proven 80% confidence guarantee. Check its empirical behavior. Missing data should increase uncertainty or trigger review, not silently lower every need score.

Choose actions to maximize expected contribution subject to sales hours, expected delivery hours, geographic/channel constraints, and one action per account. A simple initial allocator orders eligible positive-value opportunities by conservative contribution per expected sales hour, then enforces delivery capacity. Report the unnormalized contribution too: ratios alone can over-prioritize tiny jobs. Compare this greedy allocator with a small knapsack/constraint solver once capacity actually binds.

Do not exploit a queue whose conservative values are all negative. Route useful uncertain leads into a separately labeled research/exploration queue. Reserve an initial 10% of eligible pilot selection for stratified random exploration, subject to the same policy gates. Log the actual selection probability and random seed. Ten percent is a tunable experiment policy, not an ML theorem.

## 8. Cold start without invented probabilities

No historical sales data means no validated buying-probability model. The first release uses `maturity=provisional`; `p_paid_90`, expected-cash claims, and calibrated need predictions remain null until their own gates pass.

An operational ordering is still possible:

1. Apply automatic identity, evidence, and service-fit gates. Keep contact eligibility separate for the sales-ready view; a lack of contact clearance does not stop need analysis.
2. Produce provisional service-severity classes from bounded System 1 decisions plus deterministic measurements and evidence validation. Unknown or contradictory evidence triggers automatic corroboration/abstention. Human review labels are optional corrections and evaluation data, not a prerequisite for every lead.
3. In the provisional **Need** view, sort by service-severity class, supporting evidence freshness, and lower remaining research burden, with stable IDs last. In **Sales priority**, apply current contact eligibility and then sort by evidence-supported intent tier, severity, freshness and remaining research burden. This keeps buying intent from redefining the meaning of need. Store whether a class is inferred, measured, or human-corrected. These ordinal classes are not calibrated need probabilities. The [first implementation](../implementation/person-b-intelligence-status.md) uses these explicit policies and retains unknowns rather than manufacturing numeric probabilities.
4. Show those explicit sort reasons and “provisional” on every row. This ordering is a declared starting policy, not learned conversion truth.
5. Collect representative human labels to train/validate need prediction; collect actual outreach/payment outcomes to train purchase prediction later.

Automatic discovery continuously supplies new candidates and refreshes stale evidence. Source-acquisition priority (usable novelty per resource budget) and commercial lead priority are different objectives. A source with many records is not evidence its businesses are likely buyers. Publishing a provisional list must work without manual dataset import or per-record approval; sales actions retain their own checks.

Optional scenario calculations may compare offers under operator-supplied low/base/high assumptions. They are labeled scenarios and cannot be passed off as measured business probabilities. Synthetic or teacher-generated labels can help train extraction; they never count as actual paid sales.

## 9. Unique ranking and reproducibility

For validated need runs, sort by unrounded expected severity descending, evidence coverage descending, latest relevant evidence descending, then business UUID ascending. Coverage here resolves ties; it is not an extra hidden need weight.

For validated sales runs, sort by the chosen capacity-aware priority descending, expected contribution descending, uncertainty width ascending, evidence freshness descending, and business UUID ascending. Select the primary opportunity before company-level ordering. Use explicit NULLS LAST and reject non-finite inputs.

Illustrative SQL after the eligible opportunity set is fixed:

```sql
SELECT business_id, opportunity_id,
       row_number() OVER (
         ORDER BY priority_value DESC NULLS LAST,
                  expected_contribution DESC NULLS LAST,
                  uncertainty_width ASC NULLS LAST,
                  evidence_checked_at DESC NULLS LAST,
                  business_id ASC
       ) AS rank_position
FROM selected_eligible_opportunities;
```

`selected_eligible_opportunities` is a proposed intermediate relation with exactly one row per ranked business. This SQL is documentation, not an existing view. Persist the snapshot; do not recompute ranks on each page request. The final UUID is only a deterministic tie-breaker and conveys no commercial evidence. [Window-function semantics](https://www.postgresql.org/docs/current/functions-window.html)

## 10. Worked example — hypothetical, not Bizdar predictions

Assume equal sales effort and no binding delivery constraint. All figures are USD and purely illustrative.

| Business | Need | Assumed p90 | Conditional contribution | Pre-sale cost | EC90 | Conservative estimate | Sales rank |
|---|---:|---:|---:|---:|---:|---:|---:|
| A: active firm with broken quote path | 78 | 0.20 | 900 | 35 | 145 | 80 | 1 |
| B: apparent missing site, weak activity evidence | 95 | 0.03 | 800 | 45 | -21 | -40 | Excluded from exploitation |
| C: functioning site, documented marketing request | 50 | 0.15 | 1,100 | 40 | 125 | 65 | 2 |

A's EC90 is `0.20×900−35=145`; B's is `0.03×800−45=-21`. This explains why greatest need need not mean greatest commercial priority. The conservative estimates are scenario assumptions, not computed confidence bounds. If two eligible businesses have identical evidence and predictions, they receive distinct positions with a visible tie explanation, not different invented probabilities.

## 11. Explanation and monitoring

Every recommendation includes three evidence-backed reasons, strongest counter-evidence, missing fields, model/offer versions, maturity, and the specific service. Feature attribution may help debugging; it is not proof of causality. Never let an LLM invent the explanation after seeing only the final score.

Monitor raw-score distributions, rounded-score collisions, need-class frequencies, null rates, top-k concentration, near ties, calibration drift, and profit by cohort. A jump in identical scores triggers checks for tokenizer truncation, schema mismatch, missing features, constant outputs, and failed extraction. It does not justify jittering scores.
