"""Small, explicit metrics with denominators and no fabricated missing outcomes."""

import math
import random
from collections import defaultdict
from collections.abc import Sequence


def precision_interval(correct: int, total: int) -> dict:
    if type(correct) is not int or type(total) is not int or not 0 <= correct <= total:
        raise ValueError("invalid precision counts")
    if total == 0:
        return {"correct": 0, "total": 0, "precision": None, "wilson_95": None}
    z, proportion = 1.959963984540054, correct / total
    denominator = 1 + z * z / total
    midpoint = (proportion + z * z / (2 * total)) / denominator
    half = (
        z
        * math.sqrt(proportion * (1 - proportion) / total + z * z / (4 * total * total))
        / denominator
    )
    return {
        "correct": correct,
        "total": total,
        "precision": proportion,
        "wilson_95": [max(0, midpoint - half), min(1, midpoint + half)],
    }


def ranking_metrics(
    grades: Sequence[int | None], actionable: Sequence[bool | None], *, k: int = 20
) -> dict:
    if k <= 0 or len(grades) != len(actionable):
        raise ValueError("invalid ranking dimensions")
    if any(
        value is not None and (type(value) is not int or not 0 <= value <= 4) for value in grades
    ):
        raise ValueError("need grades must be 0..4 or unscorable")
    if any(value is not None and type(value) is not bool for value in actionable):
        raise ValueError("actionability labels must be booleans or unknown")
    top = list(grades[:k])
    scored = [value for value in top if value is not None]
    # Missing grades are reported as unscorable; no numeric NDCG with incomplete gold.
    ndcg = None
    if len(grades) >= k and all(value is not None for value in grades):
        dcg = sum((2**value - 1) / math.log2(i + 2) for i, value in enumerate(top))
        ideal = sorted(grades, reverse=True)[:k]
        idcg = sum((2**value - 1) / math.log2(i + 2) for i, value in enumerate(ideal))
        ndcg = dcg / idcg if idcg else None
    labels = list(actionable[:k])
    known = [value for value in labels if value is not None]
    return {
        "requested_k": k,
        "observed_k": len(top),
        "scorable_need_count": len(scored),
        "unknown_need_count": len(top) - len(scored),
        "ndcg": ndcg,
        "actionable": precision_interval(sum(known), len(known)),
        "complete_top_k": len(top) == k and len(known) == k,
        "unknown_actionable_count": len(labels) - len(known),
    }


def validate_splits(records: list[dict]) -> dict:
    """Group by account, domain and evidence; all links must stay inside one split."""
    known, counts, ids = {}, defaultdict(int), set()
    for row in records:
        split = row["split"]
        if split not in {"train", "validation", "calibration", "test"}:
            raise ValueError("invalid evaluation split")
        if row["example_id"] in ids:
            raise ValueError("duplicate example ID")
        ids.add(row["example_id"])
        if split in {"calibration", "test"} and row.get("label_origin") != "independent_human":
            raise ValueError("gold splits require independent human labels")
        keys = [("account", row["account_id"])]
        keys += [("domain", domain.lower().rstrip(".")) for domain in row.get("domains", [])]
        keys += [("artifact", value) for value in row.get("artifact_hashes", [])]
        for key in keys:
            if not key[1]:
                raise ValueError("empty leakage grouping key")
            if key in known and known[key] != split:
                raise ValueError(f"cross-split {key[0]} leakage")
            known[key] = split
        counts[split] += 1
    return {"examples": len(ids), "split_counts": dict(counts), "group_keys": len(known)}


def paired_accuracy_interval(records: list[dict], *, seed: int = 0, iterations: int = 2000) -> dict:
    """Resample whole account groups; this is accuracy difference, not NDCG or sales lift."""
    if iterations < 100 or iterations > 20000 or not records:
        raise ValueError("invalid bootstrap input/iterations")
    groups = defaultdict(list)
    for row in records:
        if type(row["candidate_correct"]) is not bool or type(row["baseline_correct"]) is not bool:
            raise ValueError("paired correctness values must be booleans")
        groups[row["account_id"]].append(
            int(row["candidate_correct"]) - int(row["baseline_correct"])
        )
    values = list(groups.values())
    observed = sum(sum(group) for group in values) / sum(len(group) for group in values)
    if len(values) < 2:
        return {
            "metric": "paired_accuracy_difference",
            "difference": observed,
            "groups": len(values),
            "interval_95": None,
            "conclusion": "insufficient_groups",
        }
    rng, differences = random.Random(seed), []
    for _ in range(iterations):
        sample = rng.choices(values, k=len(values))
        differences.append(sum(map(sum, sample)) / sum(map(len, sample)))
    differences.sort()
    return {
        "metric": "paired_accuracy_difference",
        "difference": observed,
        "groups": len(values),
        "interval_95": [
            differences[int(iterations * 0.025)],
            differences[min(iterations - 1, int(iterations * 0.975))],
        ],
        "seed": seed,
        "iterations": iterations,
        "conclusion": "report_only",
    }
