"""Semantic batch checks for C's transactional publication boundary."""

from collections.abc import Mapping, Sequence
from datetime import datetime
from uuid import UUID

from bizdar.contracts.intelligence import RankSnapshot, ServicePrediction
from bizdar.contracts.registry import validate_message


def validate_rank_snapshot(
    snapshot: RankSnapshot,
    predictions: Sequence[ServicePrediction],
    *,
    opportunity_businesses: Mapping[UUID, UUID],
    feature_cutoffs: Mapping[str, datetime],
) -> RankSnapshot:
    snapshot = validate_message("intelligence/rank-snapshot", snapshot.model_dump(mode="json"))
    by_id = {}
    for supplied in predictions:
        prediction = validate_message(
            "intelligence/service-prediction", supplied.model_dump(mode="json")
        )
        if prediction.prediction_id in by_id:
            raise ValueError("duplicate prediction ID in publication inputs")
        by_id[prediction.prediction_id] = prediction
    positions, businesses, opportunities = [], set(), set()
    for entry in snapshot.entries:
        if entry.business_id in businesses or entry.opportunity_id in opportunities:
            raise ValueError("duplicate business/opportunity in ranking")
        businesses.add(entry.business_id)
        opportunities.add(entry.opportunity_id)
        positions.append(entry.rank_position)
        prediction = by_id.get(entry.prediction_id)
        if prediction is None or (prediction.business_id, prediction.opportunity_id) != (
            entry.business_id,
            entry.opportunity_id,
        ):
            raise ValueError("rank business/opportunity/prediction mismatch")
        if opportunity_businesses.get(entry.opportunity_id) != entry.business_id:
            raise ValueError("opportunity does not belong to business")
        cutoff = feature_cutoffs.get(prediction.feature_hash)
        if (
            cutoff is None
            or cutoff.tzinfo is None
            or cutoff.utcoffset() is None
            or cutoff > snapshot.cutoff_at
        ):
            raise ValueError("missing, naive or future feature cutoff")
        if prediction.model_revision != snapshot.model_revision:
            raise ValueError("prediction/rank model revision mismatch")
        expected = (
            "provisional"
            if snapshot.maturity == "provisional"
            else ("validated_sales" if snapshot.mode == "sales" else "validated_need")
        )
        if prediction.maturity != expected:
            raise ValueError("prediction/rank maturity mismatch")
    if positions != list(range(1, len(positions) + 1)):
        raise ValueError("rank positions must be ordered and contiguous from one")
    return snapshot
