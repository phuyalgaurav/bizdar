# Evaluation and learning plan

## Separate the claims being tested

There are five evaluations: autonomous source discovery; identity/evidence correctness; System 1 decision quality; ranking usefulness; and actual sales economics. Passing one does not imply passing the next. A publisher benchmark or a successful API response does not validate the end-to-end lead pipeline.

## Autonomous discovery benchmark and release gate

Build a versioned benchmark of at least 60 candidate datasets from at least six independently operated publishers across three countries, including entity inventories, aggregate statistics, irrelevant tables, stale registers, missing/conflicting policy metadata, duplicates, and changed schemas. These are initial test-design targets, not a claim that such a corpus has been assembled. Independent reviewers establish row granularity, usable identity fields, freshness, policy disposition under the configured rules, and mapping ground truth. Catalog/publisher/schema families are separated across development and final test; do not tune mappings on the held-out sources.

Run two complementary tests:

1. **Controlled replay:** captured catalog graphs, schemas, samples, expected entity sets, and failure injections. Hide dataset IDs/URLs from mission configuration. Include a permitted route to an unseeded catalog whose URL is only encountered in a captured publisher link. Freeze network costs, event order, and seeds to compare schedulers fairly.
2. **Bounded live bootstrap:** start an empty business database with only the shipped catalog manifest, parsers, policy rules, mission defaults, and resource budgets. Automatically discover and ingest records, enrich evidence, and publish provisional ranks. Demonstrate at least one previously unspecified usable dataset from each of two independent publishers, and separately a new catalog discovered by following links. No CSV import, per-dataset mapping edit, or manually supplied dataset URL is allowed during the run. Read-only endpoint probes alone do not pass.

Compare round-robin catalog queries, lexical priority, and the proposed adaptive scheduler under equal request/byte/CPU caps. Ablate preview refinement, model-assisted field matching, and adaptive scheduling individually. Measure:

| Measure | Definition |
|---|---|
| Useful dataset precision | Admitted datasets that pass independent entity/usefulness audit divided by admitted datasets |
| Mapping precision/coverage | Correct canonical field assignments divided by accepted assignments; proportion of required fields correctly resolved |
| Novel entity yield | Deduplicated, usable business entities per 1,000 requests, GiB transferred, and CPU-hour |
| Evidence-ready lead yield | Automatically produced opportunities with verified identity and supported service hypothesis per resource budget |
| Autonomous completion rate | Runs reaching a shortlist without dataset-specific intervention divided by all attempted runs; disclose all failures |
| Time to first useful shortlist | Wall time from fresh bootstrap to a supported provisional list, excluding neither retries nor failed sources |
| Source resilience | Continued useful progress when a root fails, a distribution disappears, or a source is rate-limited |
| Coverage and replay fidelity | Coverage by country/sector/language/source; identical logical outputs from retained inputs and ordered events |

Initial quality targets: admitted-dataset usefulness precision at least 95%, accepted identity-critical mapping precision at least 98%, and zero observed policy bypasses or private-network fetches in adversarial tests. Report sample sizes, intervals, abstention, automatic coverage, and resource use; these are release targets, not achieved guarantees. Tune automatic thresholds on development data only. A mapper that rejects everything cannot pass a discovery demonstration. Human audits score the output after autonomous execution and must not secretly repair inputs to make it pass.

Private-network rejection applies to fetched URLs, redirects, and browser/engine destinations. Dedicated trusted-service clients may reach the configured private SearXNG/K2 endpoints; test that an untrusted result cannot reuse this exception to select another local destination.

Inject aggregates with plausible titles, column swaps, cross-country address formats, license renewal duplicates, signed asset URLs, pagination loops, HTTP 200 with API failure, redirects, malformed archives, and delayed scheduler rewards. Candidate failures must produce traceable reasons while other sources continue. Historical replay recall is meaningful only within its labeled source graph; open-web/global recall is unknown. Discovery success does not establish buying propensity.

## Selected-stack search and deep-crawl evaluation

Run K2-Type as the selected runtime; comparison models are offline baselines. Compare catalog-only acquisition with catalog plus private SearXNG at matched global resource budgets. Test a disabled JSON format, timeout, empty response, partial engine suspension, stale cache, unsupported locale, duplicate result URLs, poisoned snippets, and search outage with direct-catalog continuation. Record query/page/engine configuration, captured responses, available engine attribution, and exact versus conservatively reserved upstream work.

Compare eight-page inspection against progressive 20/50-page domain passes using the same eligible domains and matched request/byte/CPU allowances. Count supported new claims, official-site precision, useful new opportunities, unknowns, duplicate content, browser/model time, and evidence freshness. Cover multi-branch allowance sharing, sitemap loops, faceted URLs, delayed pages, rendered evidence, public PDFs, Retry-After, resource saturation, and opt-out persistence. Higher page count alone is not a success metric. Keep the [canonical profile](../data-acquisition/search-and-deep-crawl-plan.md) version with every run.

K2 failure must leave model-dependent results pending/unknown and preserve the model revision; no hidden GLiNER/Laya substitution. Deterministic acquisition may continue within a bounded backlog. Configured service availability and published source/model metrics do not establish that this selected stack works until these checks are executed.

## Labeling program

Start with a 200-business feasibility sample across the proposed two cities and two sectors. Sample some sparse, broken, blocked, and apparently good websites, not only obvious opportunities. Resolve identity first. Use this sample to refine the rubric and estimate labeling effort, not as a reusable final test after tuning on it.

Target an initial independent corpus of 800 business-service examples: approximately 400 training, 150 validation, 100 calibration, and 150 locked test. These are planning allocations; expand if class counts or precision are insufficient. Split related businesses, parent accounts, shared domains, duplicated evidence, and branches together. Prefer a later collection window for test/calibration. Keep campaign and time boundaries in sales evaluation.

Label identity relation, evidence validity, service need 0–4 or unknown, intent class, actionability, and error reason. Record observation IDs and annotator uncertainty. Double-label at least 20%, including every disputed high-need case; adjudicate disagreements. If only one operator is available, use a delayed blind relabeling pass and report the lack of independent inter-rater evidence.

Expert labels establish **need and actionability**, not purchase willingness. Real payment, refusal, and other sales events must come from observed outcomes. Teacher or synthetic labels are tagged and excluded from gold evaluation.

## Leakage and censoring controls

The [executable temporal split audit](temporal-split-audit.md) checks declared collection windows, feature/label availability and the pipeline freeze in addition to account/domain/evidence isolation. It reports missing temporal policy explicitly. Actual corpus locking and snapshot retention remain required.

- Freeze features as they existed before the decision. Later replies, paid invoices, and updated websites cannot leak into pre-contact predictions.
- Keep accounts/domains/evidence clusters together across splits and cross-validation folds.
- Train upstream decisions out of fold before producing features for a downstream learned fusion model.
- Fit calibrators only after model selection, on their own held-out slice; never recalibrate to the test set.
- Do not label a 12-day-old unsold lead as a 90-day failure. Use matured windows or a properly evaluated survival method.
- Uncontacted leads have unknown contacted outcomes. They are not negatives.
- Repeated attempts on one account are correlated; define a first-attempt anchor and attribution policy.
- Record offer, channel, operator, region, and policy changes. Changes in sales behavior can alter outcomes without any model change.

## Baselines and model comparisons

Compare: random eligible selection; the explicit cold-start ordering; simple regularized logistic prediction where labels exist; tabular-only CatBoost; Laya with appropriate checkpoint/configuration; K2-Type; GLiNER; and the best combined pipeline. Evaluate a smaller ablation set first to keep compute bounded.

Use identical evidence content, consistent label semantics, sensible model-specific serialization, comparable token budgets, and the same hardware. Report zero-shot and domain-trained results separately. Give Laya the same domain calibration opportunity. Do not compare K2 public JevBench and GLiNER fast-decisions percentages directly.

## Metrics

| Layer | Metrics | Why |
|---|---|---|
| Identity | Official-site precision, false-merge rate, duplicate recall on labeled pairs | Wrong identity contaminates everything downstream |
| Evidence | Supported-claim precision/recall, stale claims, contradiction detection | A confident unsupported claim is a bad lead |
| Need/intent | Macro-F1, per-class precision/recall, ordinal MAE, unknown detection | Avoid majority-class accuracy disguising failure |
| Probability | Log loss, Brier score, reliability plots, ECE with bin definitions | Buying probabilities must have observed meaning |
| Ranking | Precision@20/50, NDCG@20/50, lift over eligible random, need-grade agreement | Match the shortlist the operator can use |
| Abstention | Error at retained coverage, risk-coverage curve, review burden | Measure how often the model should defer |
| Commercial | Collected contribution per attempt and per sales hour, time to payment, refunds, delivery overrun | Tests whether ranking produces money efficiently |
| Systems | p50/p95 latency, rows/pages per minute, peak memory, bytes, retries | Establishes feasible operating capacity |

For graded need NDCG use relevance `2^grade−1`, with unscorable cases reported separately. Do not calculate cash NDCG by silently turning losses into zero relevance; use realized policy value/regret and contribution metrics for money. Define denominators and missing outcomes in every report.

## Initial acceptance targets — policy choices, not achieved results

- No fabricated evidence or suppression leaks in acceptance tests; any occurrence blocks publication of the affected batch.
- Official-domain precision ≥98% on a representative reviewed sample, with Wilson interval and counts shown.
- Supported-claim precision ≥95% and actionable precision@20 ≥80% during the reviewed pilot; also report abstention/coverage so selective scoring cannot hide failure.
- Prefer a ≥0.05 absolute NDCG@20 improvement over the strongest simple baseline, with grouped bootstrap interval. Pre-register the threshold; insufficient evidence means no superiority claim.
- A purchase model must beat an intercept-only probability baseline on held-out Brier/log loss and show usable calibration. ECE ≤0.05 is an initial diagnostic target, not sufficient by itself.
- No “better than Laya” claim unless the paired Bizdar comparison supports the named task and language. Show regressions as well as gains.

Small samples cannot reliably certify rare-error rates. For example, an observed 98% precision does not mean its lower confidence bound is 98%. Increase the test set according to the decision's required precision and event counts.

## Outcome-model readiness

Use learning curves and event counts. A planning checkpoint is 500–1,000 matured attempted opportunities and at least about 50 qualifying payments; these numbers trigger evaluation, not automatic model approval. At low conversion, collecting that many payments can take much longer. Sparse regions/services use a pooled, regularized model with uncertainty or remain provisional. Do not fit many country-specific models with a handful of wins.

## Prospective commercial experiment

First run a reviewed 50–100-contact feasibility cohort after source/contact gates pass. It tests workflow and message/offer fit, not statistical sales superiority. Record all sales time and delivery commitments.

For a larger comparison, randomize eligible accounts into candidate-ranking and baseline-selection policies, stratified by sector/geography. Keep offer scope, channel, operator effort, and follow-up policy comparable. Prevent cross-arm duplicate contact; analyze by assigned policy. Keep the research/exploration allocation identifiable and log selection propensities.

Predefine the payment window, minimum worthwhile profit improvement, stopping rules, and sample-size calculation. As an illustration, distinguishing 5% from 8% conversion at conventional two-sided 5% significance and 80% power needs roughly 1,060 independent accounts per arm before clustering/losses; a 50-contact pilot cannot establish that difference. Recompute using the actual baseline and chosen metric.

Do not repeatedly peek and stop at the first favorable result. Use a fixed horizon or a predeclared sequential method. Examine campaign contribution after delivery/refunds, not just deposits received.

## Future causal evaluation

Outcome prediction is not proof that outreach caused the sale. Introduce a randomized no-contact or delayed-contact control only when ethically and operationally appropriate, and record outcome observability for both arms. Use uplift modeling only with valid treatment assignment/propensities, overlap, sufficient outcomes, and an independently evaluated policy. [Treatment-effect research](https://arxiv.org/abs/1606.03976), [uplift ranking](https://arxiv.org/abs/2002.05897)

Conformal sets may support abstention after calibration data are adequate, but exchangeability/distribution assumptions matter. Do not promise a fixed guarantee under market/language drift. [Conformal prediction introduction](https://arxiv.org/abs/2107.07511)

## Evaluation artifact

Every run saves dataset/split hashes, code/model/tokenizer revisions, label policy, feature cutoff, raw predictions, calibration method, per-slice metrics, grouped intervals, hardware, errors, and a plain-language decision: promote, retain baseline, or inconclusive. Test labels stay locked; corrections create a versioned new test set and invalidate comparisons that relied on the old labels.
