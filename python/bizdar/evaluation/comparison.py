"""Paired ranking differences with whole-cluster resampling and explicit missing gold."""

import random
from collections import defaultdict
from typing import Annotated, Literal

from pydantic import Field, StrictBool, model_validator

from bizdar.contracts.common import Record, Sha256
from bizdar.evaluation.metrics import ranking_metrics, validate_splits
from bizdar.evidence.packets import content_hash

Identifier = Annotated[str, Field(min_length=1, max_length=300, strict=True, pattern=r"\S")]
POLICY_VERSION = "paired-ranking-v1"


class JudgedItem(Record):
    item_id: Identifier
    account_id: Identifier
    grade: Annotated[int, Field(ge=0, le=4, strict=True)] | None
    actionable: StrictBool | None
    label_origin: Literal["independent_human"]


class RankingPair(Record):
    evaluation_id: Identifier
    bootstrap_group: Identifier
    items: Annotated[list[JudgedItem], Field(min_length=1, max_length=10000)]
    candidate_order: Annotated[list[Identifier], Field(min_length=1, max_length=10000)]
    baseline_order: Annotated[list[Identifier], Field(min_length=1, max_length=10000)]

    @model_validator(mode="after")
    def identical_pool(self):
        ids = [item.item_id for item in self.items]
        if len(ids) != len(set(ids)):
            raise ValueError("duplicate judged item")
        if len({item.account_id for item in self.items}) != len(ids):
            raise ValueError("select one primary item per account in each ranked pool")
        for order in (self.candidate_order, self.baseline_order):
            if len(order) != len(ids) or set(order) != set(ids):
                raise ValueError("both rankings must be full permutations of the same judged pool")
        return self


class RankingComparison(Record):
    candidate_recipe_hash: Sha256
    baseline_recipe_hash: Sha256
    k: Annotated[int, Field(ge=1, le=1000, strict=True)] = 20
    seed: Annotated[int, Field(strict=True)] = 0
    iterations: Annotated[int, Field(ge=100, le=20000, strict=True)] = 2000
    pairs: Annotated[list[RankingPair], Field(min_length=1, max_length=1000)]


def _summary(pairs: list[dict], metric: str, *, seed: int, iterations: int) -> dict:
    groups = defaultdict(list)
    complete = 0
    for pair in pairs:
        value = pair[metric + "_difference"]
        if value is not None:
            groups[pair["bootstrap_group"]].append(value)
            complete += 1
    result = {
        "pairs": len(pairs),
        "complete_pairs": complete,
        "difference": None,
        "interval_95": None,
        "conclusion": "incomplete_pairs",
    }
    if complete != len(pairs):
        return result
    aggregates = [(sum(values), len(values)) for _, values in sorted(groups.items())]
    result["difference"] = sum(value for value, _ in aggregates) / complete
    if len(aggregates) < 2:
        result["conclusion"] = "insufficient_groups"
        return result
    rng, draws = random.Random(seed), []
    for _ in range(iterations):
        sample = rng.choices(aggregates, k=len(aggregates))
        draws.append(sum(value for value, _ in sample) / sum(count for _, count in sample))
    draws.sort()
    result.update(
        interval_95=[
            draws[int(iterations * 0.025)],
            draws[min(iterations - 1, int(iterations * 0.975))],
        ],
        conclusion="report_only",
    )
    return result


def _bind_gold(request: RankingComparison, examples: list[dict] | None) -> dict:
    if examples is None:
        return {"status": "not_supplied"}
    validate_splits(examples)
    gold, selected, groups = {row["example_id"]: row for row in examples}, {}, {}
    for pair in request.pairs:
        for item in pair.items:
            row = gold.get(item.item_id)
            if (
                row is None
                or row["split"] != "test"
                or row["account_id"] != item.account_id
                or row.get("label_origin") != "independent_human"
            ):
                raise ValueError("paired item must match an independent test example/account")
            for key in ("grade", "actionable"):
                expected = getattr(item, key)
                if key not in row or type(row[key]) is not type(expected) or row[key] != expected:
                    raise ValueError("paired labels disagree with bound test example")
            linked = [("domain", domain.lower().rstrip(".")) for domain in row.get("domains", [])]
            linked += [("artifact", value) for value in row.get("artifact_hashes", [])]
            for key in linked:
                if groups.setdefault(key, pair.bootstrap_group) != pair.bootstrap_group:
                    raise ValueError("related test evidence cannot cross bootstrap groups")
            selected[item.item_id] = {
                **item.model_dump(mode="json"),
                "domains": sorted(
                    {domain.lower().rstrip(".") for domain in row.get("domains", [])}
                ),
                "artifact_hashes": sorted(set(row.get("artifact_hashes", []))),
            }
    return {
        "status": "bound_to_test_examples",
        "examples": len(selected),
        "test_examples_hash": content_hash([selected[key] for key in sorted(selected)]),
    }


def paired_ranking_report(
    request: RankingComparison | dict, *, examples: list[dict] | None = None
) -> dict:
    request = RankingComparison.model_validate(
        request.model_dump(mode="json") if isinstance(request, RankingComparison) else request
    )
    if sum(len(pair.items) for pair in request.pairs) > 100000:
        raise ValueError("comparison exceeds 100000 total judged items")
    binding = _bind_gold(request, examples)
    ids, owners, identities, results = set(), {}, {}, []
    canonical = request.model_dump(mode="json")
    canonical["pairs"].sort(key=lambda pair: pair["evaluation_id"])
    for pair in canonical["pairs"]:
        pair["items"].sort(key=lambda item: item["item_id"])
    for pair in sorted(request.pairs, key=lambda pair: pair.evaluation_id):
        if pair.evaluation_id in ids:
            raise ValueError("duplicate ranking evaluation ID")
        ids.add(pair.evaluation_id)
        for item in pair.items:
            signature = (item.account_id, item.grade, item.actionable)
            if identities.setdefault(item.item_id, signature) != signature:
                raise ValueError("item account identity/labels differ across paired evaluations")
            for key in (("item", item.item_id), ("account", item.account_id)):
                previous = owners.setdefault(key, pair.bootstrap_group)
                if previous != pair.bootstrap_group:
                    raise ValueError("related items/accounts cannot cross bootstrap groups")
        items = {item.item_id: item for item in pair.items}
        measured = []
        for order in (pair.candidate_order, pair.baseline_order):
            measured.append(
                ranking_metrics(
                    [items[key].grade for key in order],
                    [items[key].actionable for key in order],
                    k=request.k,
                )
            )
        candidate, baseline = measured
        ndcg = (
            candidate["ndcg"] - baseline["ndcg"]
            if candidate["ndcg"] is not None and baseline["ndcg"] is not None
            else None
        )
        actionable = (
            candidate["actionable"]["precision"] - baseline["actionable"]["precision"]
            if candidate["complete_top_k"] and baseline["complete_top_k"]
            else None
        )
        results.append(
            {
                "evaluation_id": pair.evaluation_id,
                "bootstrap_group": pair.bootstrap_group,
                "candidate": candidate,
                "baseline": baseline,
                "ndcg_difference": ndcg,
                "actionable_difference": actionable,
            }
        )
    return {
        "policy_version": POLICY_VERSION,
        "input_hash": content_hash({"policy_version": POLICY_VERSION, "request": canonical}),
        "corpus_binding": binding,
        "candidate_recipe_hash": request.candidate_recipe_hash,
        "baseline_recipe_hash": request.baseline_recipe_hash,
        "k": request.k,
        "seed": request.seed,
        "iterations": request.iterations,
        "bootstrap_groups": len({pair.bootstrap_group for pair in request.pairs}),
        "ndcg": _summary(results, "ndcg", seed=request.seed, iterations=request.iterations),
        "actionable_precision": _summary(
            results, "actionable", seed=request.seed, iterations=request.iterations
        ),
        "pairs": results,
        "quality_promotion": "requires independent locked evaluation and declared gates",
    }
