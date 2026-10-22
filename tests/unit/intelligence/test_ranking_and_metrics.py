import random
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import pytest

from bizdar.evaluation.metrics import (
    paired_accuracy_interval,
    precision_interval,
    ranking_metrics,
    validate_splits,
)
from bizdar.ranking.provisional import RankCandidate, rank_provisional
from bizdar.ranking.validation import validate_rank_snapshot

CUTOFF = datetime(2026, 10, 20, tzinfo=UTC)


def snapshot(candidates, **kwargs):
    return rank_provisional(
        candidates, run_id=UUID(int=1), campaign_id=UUID(int=2), cutoff_at=CUTOFF, **kwargs
    )


def test_unique_ranks_honest_ties_and_shuffled_replay(assessment_factory):
    cases = [
        RankCandidate(assessment=assessment_factory(business_id=UUID(int=i)), research_allowed=True)
        for i in range(10, 14)
    ]
    first = snapshot(cases)
    random.Random(42).shuffle(cases)
    replay = snapshot(cases)
    assert first == replay
    assert [e.rank_position for e in first.entries] == [1, 2, 3, 4]
    assert [e.business_id.int for e in first.entries] == [10, 11, 12, 13]
    assert first.extensions["bizdar.intelligence"]["effectively_tied_businesses"]
    assert all(c.assessment.prediction.severity == 3 for c in cases)


@pytest.mark.parametrize("mode", ["need", "sales"])
def test_adequate_existing_solution_is_not_recommended_as_service_need(assessment_factory, mode):
    adequate = RankCandidate(
        assessment=assessment_factory(severity="0", intent="none"),
        research_allowed=True,
        contact_eligible=True,
    )
    need = RankCandidate(
        assessment=assessment_factory(severity="3"), research_allowed=True, contact_eligible=True
    )
    result = snapshot([adequate, need], mode=mode)
    assert [e.business_id for e in result.entries] == [need.assessment.prediction.business_id]
    metadata = result.extensions["bizdar.intelligence"]
    assert metadata["policy_version"] == "provisional-rank-v2"
    rejected = next(
        r
        for r in metadata["excluded"]
        if r["prediction_id"] == str(adequate.assessment.prediction.prediction_id)
    )
    assert "no_observed_service_gap" in rejected["reasons"]


def test_rank_priority_uses_intent_severity_and_freshness_without_fake_probabilities(
    assessment_factory,
):
    high = RankCandidate(
        assessment=assessment_factory(severity="4", intent="none"), research_allowed=True
    )
    intent = RankCandidate(
        assessment=assessment_factory(severity="2", intent="explicit_request"),
        research_allowed=True,
    )
    result = snapshot([high, intent])
    assert result.entries[0].business_id == high.assessment.prediction.business_id
    sales = snapshot(
        [c.model_copy(update={"contact_eligible": True}) for c in [high, intent]], mode="sales"
    )
    assert sales.entries[0].business_id == intent.assessment.prediction.business_id
    assert all(c.assessment.prediction.p_paid_90 is None for c in [high, intent])


def test_eligibility_scopes_primary_account_and_stale_rank_cutoff(assessment_factory):
    account = uuid4()
    first = RankCandidate(
        assessment=assessment_factory(), account_id=account, research_allowed=True
    )
    branch = RankCandidate(
        assessment=assessment_factory(), account_id=account, research_allowed=True
    )
    suppressed = RankCandidate(
        assessment=assessment_factory(), research_allowed=True, suppressed=True
    )
    denied = RankCandidate(assessment=assessment_factory())
    assert len(snapshot([first, branch, suppressed, denied]).entries) == 1
    assert snapshot([first], mode="sales").entries == []
    allowed = first.model_copy(update={"contact_eligible": True})
    assert len(snapshot([allowed], mode="sales").entries) == 1
    late = rank_provisional(
        [allowed], run_id=uuid4(), campaign_id=uuid4(), cutoff_at=CUTOFF + timedelta(days=40)
    )
    assert late.entries == []


def test_forged_feature_or_evidence_reference_rejected(assessment_factory):
    a = assessment_factory()
    for field, value in [
        ("feature_hash", "0" * 64),
        ("evidence_refs", [uuid4()]),
        ("business_id", uuid4()),
    ]:
        tampered = a.model_copy(
            update={"prediction": a.prediction.model_copy(update={field: value})}
        )
        with pytest.raises(ValueError):
            snapshot([RankCandidate(assessment=tampered, research_allowed=True)])


def test_publication_batch_reference_and_position_semantics(assessment_factory):
    cases = [
        RankCandidate(assessment=assessment_factory(), research_allowed=True) for _ in range(2)
    ]
    result = snapshot(cases)
    predictions = [c.assessment.prediction for c in cases]
    ownership = {p.opportunity_id: p.business_id for p in predictions}
    cutoffs = {p.feature_hash: CUTOFF for p in predictions}
    assert (
        validate_rank_snapshot(
            result, predictions, opportunity_businesses=ownership, feature_cutoffs=cutoffs
        )
        == result
    )
    wrong = result.model_copy(deep=True)
    wrong.entries[1].rank_position = 1
    with pytest.raises(ValueError, match="contiguous"):
        validate_rank_snapshot(
            wrong, predictions, opportunity_businesses=ownership, feature_cutoffs=cutoffs
        )
    with pytest.raises(ValueError, match="belong"):
        validate_rank_snapshot(
            result, predictions, opportunity_businesses={}, feature_cutoffs=cutoffs
        )
    with pytest.raises(ValueError, match="future"):
        validate_rank_snapshot(
            result,
            predictions,
            opportunity_businesses=ownership,
            feature_cutoffs={p.feature_hash: CUTOFF + timedelta(seconds=1) for p in predictions},
        )


def test_metrics_report_missing_denominators_and_known_ndcg():
    assert precision_interval(0, 0)["precision"] is None
    assert precision_interval(98, 100)["wilson_95"][0] < 0.98
    perfect = ranking_metrics([4, 3, 2, 1], [True] * 4, k=4)
    assert perfect["ndcg"] == 1 and perfect["complete_top_k"]
    incomplete = ranking_metrics([4, None], [True, None], k=20)
    assert incomplete["ndcg"] is None and not incomplete["complete_top_k"]
    assert incomplete["unknown_actionable_count"] == 1
    assert ranking_metrics([0, 0], [False, False], k=2)["ndcg"] is None


def test_account_domain_artifact_leakage_and_synthetic_gold_rejected():
    base = {
        "example_id": "one",
        "account_id": "account-one",
        "split": "train",
        "domains": ["example.org"],
        "artifact_hashes": ["a" * 64],
        "label_origin": "independent_human",
    }
    for change in [
        {"account_id": "account-one", "domains": [], "artifact_hashes": []},
        {"account_id": "account-two", "domains": ["EXAMPLE.ORG."], "artifact_hashes": []},
        {"account_id": "account-two", "domains": [], "artifact_hashes": ["a" * 64]},
    ]:
        with pytest.raises(ValueError, match="leakage"):
            validate_splits([base, {**base, **change, "example_id": "two", "split": "test"}])
    with pytest.raises(ValueError, match="human"):
        validate_splits([{**base, "split": "test", "label_origin": "synthetic"}])


def test_grouped_bootstrap_is_reproducible_and_not_a_promotion():
    records = [
        {"account_id": str(i // 2), "candidate_correct": True, "baseline_correct": i % 2 == 0}
        for i in range(20)
    ]
    first = paired_accuracy_interval(records, iterations=200)
    assert first == paired_accuracy_interval(records, iterations=200)
    assert first["difference"] == 0.5 and first["groups"] == 10
    assert first["conclusion"] == "report_only"
