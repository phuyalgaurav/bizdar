# Comparing shortlist rankings on the same judged businesses

`evaluation/comparison.py` implements `paired-ranking-v1` for saved candidate/baseline orders. It computes paired NDCG@k and actionable precision@k differences over a common eligible pool, with whole-cluster percentile bootstrap intervals. This fills the ranking-metric gap in the earlier paired **accuracy** helper. It does not run a Laya adapter, create gold labels, validate purchase probabilities or automatically promote a model.

## Inputs and corpus binding

`RankingComparison` requires SHA-256 references to the candidate and baseline recipe manifests. Those manifests should identify actual model/prompt/feature/policy/calibrator/code versions; arbitrary strings that happen to be hashes do not provide provenance. Freeze the recipes, primary metric, margin and eligible pools before evaluating the locked test.

Each `RankingPair` contains:

| Field | Meaning |
|---|---|
| `evaluation_id` | Unique saved shortlist/comparison identifier |
| `bootstrap_group` | Cluster containing all related accounts/examples across compared lists, including repeated windows |
| `items` | Judged pool: unique `item_id`, `account_id`, `grade` (0–4 or null), `actionable` (boolean or null), and `label_origin: "independent_human"` |
| `candidate_order` | Full permutation of the judged item IDs, in candidate rank order |
| `baseline_order` | Full permutation of the **same** judged item IDs, in baseline rank order |

Use one primary item per purchasing account in each pool. Generate both orders over the same current eligible accounts and service definition; applying different eligibility filters would change the experiment. NDCG's ideal ranking is computed over this saved pool, so the result does not estimate recall across undiscovered businesses.

Item/account IDs cannot cross bootstrap groups. When a corpus is supplied, shared declared domains and evidence hashes also require the same group; merge all linked cohorts before evaluation rather than assigning a new independent group per run. This can leave only one effective group when all comparisons share a source capture. Repeated examples must retain account identity and gold labels. A later feature cutoff or label correction needs a new versioned example ID. Input order of pairs or judged items does not affect the normalized input hash or seeded interval; ranking order intentionally does.

The `evaluate` CLI accepts a `ranking_comparison` object alongside its existing inputs. It binds every comparison item to top-level `examples` using `item_id == example_id`, and requires matching account, test split, independent-human origin, `grade` and `actionable` labels. Empty/unrelated examples, training examples and substituted labels fail. Include the same frozen `temporal_policy` to run the [temporal audit](temporal-split-audit.md); missing policy still reports temporal validation as false.

For example, a top-level test example may have this shape (illustrative IDs only):

```json
{
  "example_id": "snapshot-17-website-repair",
  "account_id": "account-17",
  "split": "test",
  "label_origin": "independent_human",
  "grade": 3,
  "actionable": true,
  "domains": ["business.example"],
  "artifact_hashes": [],
  "feature_cutoff_at": "2026-06-10T00:00:00Z",
  "latest_feature_available_at": "2026-06-09T23:00:00Z",
  "label_available_at": "2026-06-11T00:00:00Z"
}
```

Library callers can use `paired_ranking_report(request, examples=examples)`. Omitting `examples` supports standalone replay of explicitly supplied judgments, but the output records `corpus_binding.status: "not_supplied"`. The CLI always supplies the corpus. Declaring a human-origin tag cannot prove who actually annotated an item; retain annotation/adjudication records and immutable source snapshots separately.

## Estimation and incomplete evidence

For each list, NDCG uses the existing relevance gain `2^grade - 1`, discounts by `log2(rank + 1)`, and divides by ideal DCG. The reported difference is candidate minus baseline. Actionability difference uses the full requested top-k denominator, rather than comparing different known-only subsets.

The point estimate averages paired **list** differences. Bootstrap draws resample whole declared groups with replacement, retaining every list in each selected group; group sums/counts preserve that same list-weighted estimand when groups have different sizes. The report records k, seed, iterations (100–20,000), group/pair counts, recipe hashes, canonical input hash, corpus-binding hash, per-list metrics/differences and the empirical 2.5/97.5 percentile endpoints. Accounts within a cluster are never treated as independent draws.

If any list lacks complete need gold, the pool has fewer than k items, or ideal gain is zero, the aggregate NDCG difference/interval remain null with `incomplete_pairs`. Missing actionability in either top-k similarly blocks its aggregate summary. Per-list results and complete/total counts remain visible; the evaluator does not silently discard unfavorable or unscorable lists. Completeness is assessed separately for each metric.

One independent group can yield a point difference but no bootstrap interval (`insufficient_groups`). With multiple complete groups the conclusion remains `report_only`, including when an interval is positive. Small/selected clusters, weak annotation, unrecorded correlations and distribution shift can invalidate practical conclusions; a narrow or degenerate empirical interval is not a coverage guarantee or proof of superiority. Predeclared quality gates and independent review still apply.

## Research basis and limits

The [model evaluation review by Raschka](https://arxiv.org/abs/1811.12808) discusses bootstrap uncertainty alongside the distinction between model evaluation and model/algorithm selection. Here the resampling unit is explicitly adapted to Bizdar's correlated account/list structure; this is an implementation choice, not a claim that the paper validates this application.

[Oosterhuis et al., KDD 2024](https://arxiv.org/html/2407.02464v1) show that errors in generated relevance annotations can bias ranking evaluation, and investigate prediction-powered/conformal methods using reliable annotations to account for those errors. This implementation uses declared independent human judgments and ordinary grouped bootstrap, **not** their prediction-powered/conformal estimator. It grants no annotation-error correction or finite-sample coverage guarantee. A future lower-label-cost evaluator would need reliable calibration annotations and its own implementation/validation before using those methods.
