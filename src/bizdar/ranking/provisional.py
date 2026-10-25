"""An explicit cold-start ordering, not a buying-probability or money model."""

from datetime import datetime, timedelta
from typing import Literal
from uuid import UUID

from pydantic import StrictBool

from bizdar.contracts.common import Record
from bizdar.contracts.intelligence import RankEntry, RankSnapshot
from bizdar.contracts.registry import validate_message
from bizdar.evidence.packets import content_hash
from bizdar.features.assess import (
    INTENT_TIERS,
    ServiceAssessment,
    feature_hash,
    validate_assessment,
)
from bizdar.models.decisions import MODEL_REVISION


class RankCandidate(Record):
    assessment: ServiceAssessment
    account_id: UUID | None = None
    research_allowed: StrictBool = False
    contact_eligible: StrictBool = False
    suppressed: StrictBool = False
    operating_state: Literal["unknown", "active", "closed", "disputed"] = "unknown"


def _validate(candidate: RankCandidate, cutoff: datetime):
    a, p = candidate.assessment, candidate.assessment.prediction
    validate_assessment(a)
    if p.business_id != a.packet.business_id:
        raise ValueError("prediction business does not match evidence packet")
    if p.feature_hash != feature_hash(a.packet, p.service, a.policy):
        raise ValueError("feature hash does not match evidence/policy")
    if p.model_revision != MODEL_REVISION or p.maturity != "provisional" or p.p_paid_90 is not None:
        raise ValueError("provisional rank received incompatible prediction/model")
    if a.packet.cutoff_at > cutoff:
        raise ValueError("future feature snapshot")
    known = {o.observation_id for o in a.packet.observations}
    if not set(p.evidence_refs) <= known:
        raise ValueError("prediction cites an unsupplied observation")
    if a.outcome == "supported" and (p.severity is None or not p.evidence_refs):
        raise ValueError("supported assessment lacks severity/evidence")


def _sort_key(candidate: RankCandidate, mode: str = "need"):
    a = candidate.assessment
    latest = max(
        o.captured_at
        for o in a.packet.observations
        if o.observation_id in a.prediction.evidence_refs
    )
    return (
        -a.prediction.severity if mode == "need" else -INTENT_TIERS.get(a.intent, 0),
        0 if mode == "need" else -a.prediction.severity,
        -latest.timestamp(),
        len(a.packet.missing_fields),
        str(a.prediction.business_id),
        a.prediction.service,
        str(a.prediction.opportunity_id),
    )


def rank_provisional(
    candidates: list[RankCandidate],
    *,
    run_id: UUID,
    campaign_id: UUID,
    cutoff_at: datetime,
    mode: Literal["need", "sales"] = "need",
) -> RankSnapshot:
    if cutoff_at.tzinfo is None or cutoff_at.utcoffset() is None:
        raise ValueError("ranking cutoff must include a timezone")
    if mode not in {"need", "sales"}:
        raise ValueError("invalid ranking mode")
    accepted, rejected, seen, opportunities, canonical_candidates = [], [], set(), set(), []
    account_scopes = {}
    for supplied in candidates:
        candidate = RankCandidate.model_validate(supplied.model_dump(mode="json"))
        canonical_candidates.append(candidate)
        a = candidate.assessment
        validate_message("intelligence/service-prediction", a.prediction.model_dump(mode="json"))
        _validate(candidate, cutoff_at)
        if a.prediction.prediction_id in seen:
            raise ValueError("duplicate prediction ID")
        seen.add(a.prediction.prediction_id)
        if a.prediction.opportunity_id in opportunities:
            raise ValueError("supply only one current prediction per opportunity")
        opportunities.add(a.prediction.opportunity_id)
        business = a.prediction.business_id
        account = candidate.account_id or business
        if business in account_scopes and account_scopes[business] != account:
            raise ValueError("inconsistent account scope for a business")
        account_scopes[business] = account
        reasons = []
        if not candidate.research_allowed:
            reasons.append("research_policy_not_allowed")
        if candidate.suppressed:
            reasons.append("suppressed")
        if candidate.operating_state in {"closed", "disputed"}:
            reasons.append("closed_or_disputed")
        if (
            a.packet.identity_state not in {"verified", "business_verified"}
            or a.outcome != "supported"
        ):
            reasons.append("unresolved_identity_or_need")
        if a.prediction.severity == 0:
            reasons.append("no_observed_service_gap")
        if any(
            o.captured_at < cutoff_at - timedelta(days=a.packet.max_age_days)
            for o in a.packet.observations
            if o.observation_id in a.prediction.evidence_refs
        ):
            reasons.append("stale_at_rank_cutoff")
        if a.packet.identity_valid_until is not None and a.packet.identity_valid_until <= cutoff_at:
            reasons.append("identity_proof_expired_at_rank_cutoff")
        if mode == "sales" and (
            not candidate.contact_eligible
            or a.intent == "negative"
            or a.packet.identity_state != "verified"
        ):
            reasons.append("sales_action_not_eligible")
        if mode == "sales" and a.prediction.severity == 0 and INTENT_TIERS.get(a.intent, 0) == 0:
            reasons.append("no_supported_gap_or_buying_intent")
        if reasons:
            rejected.append({"prediction_id": str(a.prediction.prediction_id), "reasons": reasons})
        else:
            accepted.append(candidate)
    ordered = sorted(accepted, key=lambda candidate: _sort_key(candidate, mode))
    selected, businesses, accounts = [], set(), set()
    for candidate in ordered:
        business = candidate.assessment.prediction.business_id
        account = candidate.account_id or business
        if business in businesses or account in accounts:
            rejected.append(
                {
                    "prediction_id": str(candidate.assessment.prediction.prediction_id),
                    "reasons": ["another_primary_opportunity_selected"],
                }
            )
            continue
        businesses.add(business)
        accounts.add(account)
        selected.append(candidate)
    entries, tied = [], []
    for position, candidate in enumerate(selected, 1):
        a, p = candidate.assessment, candidate.assessment.prediction
        if (
            position > 1
            and _sort_key(selected[position - 2], mode)[:4] == _sort_key(candidate, mode)[:4]
        ):
            tied.append(
                [str(selected[position - 2].assessment.prediction.business_id), str(p.business_id)]
            )
        entries.append(
            RankEntry(
                business_id=p.business_id,
                opportunity_id=p.opportunity_id,
                prediction_id=p.prediction_id,
                rank_position=position,
                sort_reasons=[
                    *([f"provisional_intent={a.intent}"] if mode == "sales" else []),
                    f"provisional_severity={p.severity}",
                    "evidence_freshness_then_remaining_research",
                    "stable_identifier_breaks_equal_evidence_ties",
                ],
            )
        )
    # Canonicalize input order: a shuffled supplied cohort must have the same snapshot hash.
    frozen = sorted(
        (c.model_dump(mode="json") for c in canonical_candidates),
        key=lambda value: value["assessment"]["prediction"]["prediction_id"],
    )
    snapshot = RankSnapshot(
        schema_version="1.0",
        run_id=run_id,
        campaign_id=campaign_id,
        cutoff_at=cutoff_at,
        input_hash=content_hash(
            {
                "candidates": frozen,
                "mode": mode,
                "cutoff": cutoff_at.isoformat(),
                "policy": "provisional-rank-v2",
            }
        ),
        model_revision=MODEL_REVISION,
        mode=mode,
        maturity="provisional",
        entries=entries,
        extensions={
            "bizdar.intelligence": {
                "policy_version": "provisional-rank-v2",
                "effectively_tied_businesses": tied,
                "excluded": sorted(rejected, key=lambda item: item["prediction_id"]),
                "eligibility_recheck_required": True,
            }
        },
    )
    return validate_message("intelligence/rank-snapshot", snapshot.model_dump(mode="json"))
