"""Evidence ordering is reproducible and never substitutes for lead admission."""

from datetime import UTC, datetime, timedelta
from uuid import UUID

import pytest

from bizdar.ranking.reviews import POLICY, rank_reviews

NOW = datetime(2026, 10, 26, 6, tzinfo=UTC)


def lead(identifier, problem="no_website_listed", *, hours=12, categories=1, endpoints=1):
    value = {
        "business_id": str(UUID(int=identifier)),
        "canonical_name": f"Synthetic business {identifier}",
        "proof_ref": "urn:sha256:" + f"{identifier:064x}",
        "valid_until": (NOW + timedelta(hours=hours)).isoformat(),
    }
    if problem == "confirmed_customer_path_failure":
        value.update(
            current=True,
            summary={
                "failed_categories": [str(i) for i in range(categories)],
                "distinct_failed_endpoints": endpoints,
            },
        )
    else:
        value.update(
            problem=problem,
            kind=(
                "website_build_review"
                if problem == "homepage_not_launched"
                else "no_website_review"
            ),
        )
    return value


def test_problem_then_measured_repair_breadth_then_original_freshness_and_stable_ties():
    cases = [
        lead(8, "no_official_website_found", hours=24),
        lead(7, "homepage_not_launched", hours=24),
        lead(6, "no_website_listed", hours=23),
        lead(5, "no_website_listed", hours=22),
        lead(4, "no_website_listed", hours=22),
        lead(3, "confirmed_customer_path_failure", categories=1, endpoints=2),
        lead(2, "confirmed_customer_path_failure", categories=2, endpoints=2),
        lead(1, "confirmed_customer_path_failure", categories=2, endpoints=3),
    ]
    ordered, snapshot = rank_reviews(cases, now=NOW)
    assert [UUID(v["business_id"]).int for v in ordered] == [1, 2, 3, 6, 4, 5, 7, 8]
    assert [v["review_priority"]["position"] for v in ordered] == list(range(1, 9))
    assert snapshot["version"] == POLICY and snapshot["ranking_kind"] == "evidence_review"
    assert rank_reviews(list(reversed(cases)), now=NOW) == (ordered, snapshot)
    assert all(v["review_priority"]["same_problem_indicators"] for v in ordered[3:6])
    assert all("review_priority" not in v for v in cases)
    assert not any(
        key in entry
        for entry in snapshot["entries"]
        for key in ["severity", "probability", "model_id"]
    )


def test_expiry_deduplication_and_proof_changes_are_bound_by_snapshot():
    explicit = lead(1)
    placeholder = lead(1, "homepage_not_launched")
    expired = lead(2, hours=0)
    ordered, snapshot = rank_reviews([explicit, placeholder, expired, explicit], now=NOW)
    assert len(ordered) == 1 and ordered[0]["problem"] == "no_website_listed"
    assert ordered[0]["valid_until"] == explicit["valid_until"]
    changed = dict(explicit, proof_ref="urn:sha256:" + "b" * 64)
    assert rank_reviews([changed], now=NOW)[1]["snapshot_sha256"] != snapshot["snapshot_sha256"]
    assert rank_reviews([explicit], now=NOW + timedelta(hours=13))[0] == []


@pytest.mark.parametrize(
    "changes",
    [
        {"proof_ref": "unretained assertion"},
        {"valid_until": "2026-10-27"},
        {"kind": "business_record"},
        {"problem": "healthy_website"},
    ],
)
def test_missing_proof_unknown_problems_and_unqualified_records_cannot_be_prioritized(changes):
    with pytest.raises(ValueError):
        rank_reviews([dict(lead(1), **changes)], now=NOW)


def test_naive_cutoff_is_rejected():
    with pytest.raises(ValueError, match="aware cutoff"):
        rank_reviews([lead(1)], now=NOW.replace(tzinfo=None))
