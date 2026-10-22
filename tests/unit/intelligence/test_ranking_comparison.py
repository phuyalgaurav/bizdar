import copy
import json
import math
import subprocess

import pytest

from bizdar.evaluation.comparison import paired_ranking_report


@pytest.fixture
def comparison_input():
    # Human-origin tags are explicit stand-ins to exercise validation, not actual gold data.
    pairs = []
    for group in ("north", "south"):
        items = [
            {
                "item_id": f"{group}-{i}",
                "account_id": f"account-{group}-{i}",
                "grade": grade,
                "actionable": grade > 0,
                "label_origin": "independent_human",
            }
            for i, grade in enumerate((4, 3, 0))
        ]
        order = [item["item_id"] for item in items]
        pairs.append(
            {
                "evaluation_id": group,
                "bootstrap_group": group,
                "items": items,
                "candidate_order": order,
                "baseline_order": list(reversed(order)),
            }
        )
    return {
        "candidate_recipe_hash": "a" * 64,
        "baseline_recipe_hash": "b" * 64,
        "k": 2,
        "iterations": 200,
        "pairs": pairs,
    }


def test_known_paired_ndcg_and_actionability_differences(comparison_input):
    result = paired_ranking_report(comparison_input)
    ideal = 15 + 7 / math.log2(3)
    expected = 1 - (7 / math.log2(3)) / ideal
    assert result["pairs"][0]["candidate"]["ndcg"] == 1
    assert result["ndcg"]["difference"] == pytest.approx(expected)
    assert result["ndcg"]["interval_95"] == pytest.approx([expected, expected])
    assert result["actionable_precision"]["difference"] == 0.5
    assert result["ndcg"]["conclusion"] == "report_only"
    assert result["bootstrap_groups"] == 2


def test_reordering_pairs_or_gold_items_does_not_change_hash_or_interval(comparison_input):
    expected = paired_ranking_report(comparison_input)
    comparison_input["pairs"].reverse()
    for pair in comparison_input["pairs"]:
        pair["items"].reverse()
    assert paired_ranking_report(comparison_input) == expected


def test_identical_rankings_have_zero_difference(comparison_input):
    for pair in comparison_input["pairs"]:
        pair["baseline_order"] = pair["candidate_order"]
    result = paired_ranking_report(comparison_input)
    for metric in ("ndcg", "actionable_precision"):
        assert result[metric]["difference"] == 0
        assert result[metric]["interval_95"] == [0, 0]


@pytest.mark.parametrize(
    "change",
    [
        "missing",
        "duplicate_order",
        "foreign",
        "duplicate_item",
        "duplicate_account",
        "synthetic",
        "boolean_grade",
        "duplicate_pair",
        "account_cross_group",
        "item_cross_group",
    ],
)
def test_unpaired_pools_bad_gold_and_false_independence_rejected(comparison_input, change):
    first, second = comparison_input["pairs"]
    if change == "missing":
        first["baseline_order"].pop()
    elif change == "duplicate_order":
        first["candidate_order"][1] = first["candidate_order"][0]
    elif change == "foreign":
        first["baseline_order"][0] = "not-in-pool"
    elif change == "duplicate_item":
        first["items"][1]["item_id"] = first["items"][0]["item_id"]
    elif change == "duplicate_account":
        first["items"][1]["account_id"] = first["items"][0]["account_id"]
    elif change == "synthetic":
        first["items"][0]["label_origin"] = "model_generated"
    elif change == "boolean_grade":
        first["items"][0]["grade"] = True
    elif change == "duplicate_pair":
        second["evaluation_id"] = first["evaluation_id"]
    elif change == "account_cross_group":
        second["items"][0]["account_id"] = first["items"][0]["account_id"]
    elif change == "item_cross_group":
        old, new = second["items"][0]["item_id"], first["items"][0]["item_id"]
        second["items"][0]["item_id"] = new
        for key in ("candidate_order", "baseline_order"):
            second[key] = [new if item == old else item for item in second[key]]
    with pytest.raises(ValueError):
        paired_ranking_report(comparison_input)


def test_incomplete_gold_blocks_summary_without_silently_dropping_pairs(comparison_input):
    comparison_input["pairs"][0]["items"][0]["grade"] = None
    result = paired_ranking_report(comparison_input)
    assert result["ndcg"]["conclusion"] == "incomplete_pairs"
    assert result["ndcg"]["complete_pairs"] == 1
    assert result["ndcg"]["difference"] is None and result["ndcg"]["interval_95"] is None
    assert result["actionable_precision"]["difference"] == 0.5


def test_unknown_actionability_short_topk_and_zero_gain_are_explicit(comparison_input):
    comparison_input["pairs"][0]["items"][0]["actionable"] = None
    result = paired_ranking_report(comparison_input)
    assert result["actionable_precision"]["conclusion"] == "incomplete_pairs"
    assert result["ndcg"]["difference"] is not None
    comparison_input["k"] = 20
    result = paired_ranking_report(comparison_input)
    assert result["ndcg"]["complete_pairs"] == result["actionable_precision"]["complete_pairs"] == 0
    comparison_input["k"] = 2
    for pair in comparison_input["pairs"]:
        for item in pair["items"]:
            item.update(grade=0, actionable=False)
    result = paired_ranking_report(comparison_input)
    assert result["ndcg"]["difference"] is None
    assert result["actionable_precision"]["difference"] == 0


def test_resamples_whole_groups_and_reports_pair_weighted_mean(comparison_input):
    original = paired_ranking_report(comparison_input)["ndcg"]["difference"]
    extra = copy.deepcopy(comparison_input["pairs"][0])
    extra["evaluation_id"] = "north-repeat"
    extra["candidate_order"], extra["baseline_order"] = (
        extra["baseline_order"],
        extra["candidate_order"],
    )
    comparison_input["pairs"].append(extra)
    result = paired_ranking_report(comparison_input)
    assert result["bootstrap_groups"] == 2 and result["ndcg"]["complete_pairs"] == 3
    assert result["ndcg"]["difference"] == pytest.approx(original / 3)
    assert result["ndcg"]["interval_95"] == pytest.approx([0, original])
    for pair in comparison_input["pairs"]:
        pair["bootstrap_group"] = "one-related-cluster"
    result = paired_ranking_report(comparison_input)
    assert result["ndcg"]["interval_95"] is None
    assert result["ndcg"]["conclusion"] == "insufficient_groups"


@pytest.mark.parametrize(
    "change",
    ["missing", "account", "training", "grade", "boolean_grade", "actionable", "missing_label"],
)
def test_paired_labels_must_match_independent_test_corpus(comparison_input, change):
    examples = [
        {**item, "example_id": item["item_id"], "split": "test"}
        for pair in comparison_input["pairs"]
        for item in pair["items"]
    ]
    assert (
        paired_ranking_report(comparison_input, examples=examples)["corpus_binding"]["examples"]
        == 6
    )
    if change == "missing":
        examples.pop(0)
    elif change == "account":
        examples[0]["account_id"] = "other"
    elif change == "training":
        examples[0]["split"] = "train"
    elif change == "grade":
        examples[0]["grade"] = 0
    elif change == "boolean_grade":
        examples[0]["grade"] = True
    elif change == "actionable":
        examples[0]["actionable"] = False
    elif change == "missing_label":
        del examples[0]["grade"]
    with pytest.raises(ValueError, match="paired"):
        paired_ranking_report(comparison_input, examples=examples)


def test_same_example_cannot_change_labels_between_comparisons(comparison_input):
    extra = copy.deepcopy(comparison_input["pairs"][0])
    extra["evaluation_id"] = "changed-gold"
    extra["items"][0]["grade"] = 0
    comparison_input["pairs"].append(extra)
    with pytest.raises(ValueError, match="identity/labels"):
        paired_ranking_report(comparison_input)


def test_bound_provenance_hash_tracks_normalized_source_groups(comparison_input):
    examples = [
        {**item, "example_id": item["item_id"], "split": "test"}
        for pair in comparison_input["pairs"]
        for item in pair["items"]
    ]
    first = paired_ranking_report(comparison_input, examples=examples)["corpus_binding"]
    examples[0]["domains"] = ["BUSINESS.EXAMPLE."]
    changed = paired_ranking_report(comparison_input, examples=examples)["corpus_binding"]
    assert changed["test_examples_hash"] != first["test_examples_hash"]
    examples[0]["domains"] = ["business.example"]
    assert paired_ranking_report(comparison_input, examples=examples)["corpus_binding"] == changed


@pytest.mark.parametrize(
    "key,value", [("domains", "shared.example"), ("artifact_hashes", "a" * 64)]
)
def test_bound_domain_and_artifact_links_cannot_be_independent_clusters(
    comparison_input, key, value
):
    examples = [
        {**item, "example_id": item["item_id"], "split": "test", key: [value]}
        for pair in comparison_input["pairs"]
        for item in pair["items"]
    ]
    with pytest.raises(ValueError, match="evidence cannot cross bootstrap"):
        paired_ranking_report(comparison_input, examples=examples)
    for pair in comparison_input["pairs"]:
        pair["bootstrap_group"] = "same-source-cluster"
    report = paired_ranking_report(comparison_input, examples=examples)
    assert report["ndcg"]["conclusion"] == "insufficient_groups"


def test_evaluate_cli_emits_paired_ranking_report(comparison_input, tmp_path):
    path = tmp_path / "evaluation.json"
    path.write_text(
        json.dumps(
            {
                "examples": [
                    {**item, "example_id": item["item_id"], "split": "test"}
                    for pair in comparison_input["pairs"]
                    for item in pair["items"]
                ],
                "grades": [4, 3, 0],
                "actionable": [True, True, False],
                "k": 2,
                "ranking_comparison": comparison_input,
            }
        )
    )
    result = subprocess.run(
        ["bizdar-intelligence", "evaluate", "--input", str(path)],
        check=True,
        capture_output=True,
        text=True,
    )
    report = json.loads(result.stdout)
    assert report["paired_ranking"]["ndcg"]["complete_pairs"] == 2
    assert report["paired_ranking"]["corpus_binding"]["status"] == "bound_to_test_examples"
    assert not report["temporal_validation"]["temporal_validated"]
