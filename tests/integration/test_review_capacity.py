from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import psycopg
import pytest
from psycopg.types.json import Jsonb
from test_rank_publication import cohort as cohort
from test_workflow import workflow as workflow

from bizdar.contracts.api import CostEvent
from bizdar.platform.planning import CampaignCapacity
from bizdar.platform.sales import record_cost_event
from bizdar.platform.workflow import (
    AttemptInput,
    CampaignInput,
    EligibilityError,
    action_eligibility,
    record_workflow,
)

pytestmark = pytest.mark.integration


def planned(workflow, *, hours="1", limit=1, start=None):
    now = datetime.now(UTC)
    start = start or now - timedelta(minutes=1)
    plan = CampaignCapacity(
        period_start=start,
        period_end=start + timedelta(days=7),
        sales_hours=hours,
        delivery_hours="20",
        reviewed_backlog_limit=limit,
    )
    conn = workflow["cohort"][0]
    offer_id = conn.execute(
        "SELECT offer_id FROM campaigns WHERE id=%s", (workflow["review"].campaign_id,)
    ).fetchone()["offer_id"]
    campaign = CampaignInput(
        schema_version="1.0",
        id=uuid4(),
        name="Synthetic capacity plan",
        offer_id=offer_id,
        channel="email",
        extensions={"bizdar.campaign_capacity": plan.model_dump(mode="json")},
    )
    with workflow["roles"].connect("operator") as operator:
        record_workflow(operator, campaign, actor=workflow["actor"])
        record_workflow(
            operator,
            workflow["policy"].model_copy(update={"id": uuid4(), "campaign_id": campaign.id}),
            actor=workflow["actor"],
        )
    reviews = [workflow["review"].model_copy(update={"id": uuid4(), "campaign_id": campaign.id})]
    prediction = workflow["cohort"][4][1].prediction
    source_record = uuid4()
    conn.execute(
        "INSERT INTO source_records(id,source_release_id,external_id,raw_hash,fields,business_id) "
        "SELECT %s,source_release_id,%s,raw_hash,fields,%s FROM source_records WHERE id=%s",
        (
            source_record,
            str(source_record),
            prediction.business_id,
            workflow["route"].source_record_id,
        ),
    )
    route = workflow["route"].model_copy(
        update={
            "id": uuid4(),
            "business_id": prediction.business_id,
            "source_record_id": source_record,
        }
    )
    with workflow["roles"].connect("operator") as operator:
        record_workflow(operator, route, actor=workflow["actor"])
    reviews.append(
        reviews[0].model_copy(
            update={
                "id": uuid4(),
                "business_id": prediction.business_id,
                "opportunity_id": prediction.opportunity_id,
                "prediction_id": prediction.prediction_id,
                "route_id": route.id,
            }
        )
    )
    return campaign, reviews


def test_concurrent_review_capacity_is_authoritative_and_attempt_releases_backlog(workflow):
    campaign, reviews = planned(workflow)

    def submit(review):
        with workflow["roles"].connect("operator") as operator:
            try:
                record_workflow(operator, review, actor=workflow["actor"])
                return "reviewed", review
            except EligibilityError:
                return "held", review

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(submit, reviews))
    assert sorted(r[0] for r in results) == ["held", "reviewed"]
    winner = next(r[1] for r in results if r[0] == "reviewed")
    loser = next(r[1] for r in results if r[0] == "held")
    with workflow["roles"].connect("operator") as operator:
        held = action_eligibility(operator, loser)
        assert held["eligible"] is True
        assert held["review_capacity"]["reason"] == "review_backlog_full"
        # Exact replay never spends another slot; completing manual outreach frees it.
        assert record_workflow(operator, winner, actor=workflow["actor"]) == winner.id
        record_workflow(
            operator,
            AttemptInput(
                schema_version="1.0",
                id=uuid4(),
                review_id=winner.id,
                attempted_at=datetime.now(UTC),
                evidence_ref="fixture:capacity-attempt",
            ),
            actor=workflow["actor"],
        )
        assert action_eligibility(operator, loser)["review_capacity"]["new_review_allowed"] is True
        record_workflow(operator, loser, actor=workflow["actor"])
    assert (
        workflow["cohort"][0]
        .execute(
            "SELECT count(*) AS n FROM opportunity_reviews WHERE campaign_id=%s", (campaign.id,)
        )
        .fetchone()["n"]
        == 2
    )


def test_recorded_sales_budget_and_unknown_effort_hold_new_reviews(workflow):
    campaign, reviews = planned(workflow, limit=10)
    now = datetime.now(UTC)
    cost = CostEvent(
        schema_version="1.0",
        event_id=uuid4(),
        business_id=reviews[0].business_id,
        opportunity_id=reviews[0].opportunity_id,
        campaign_id=campaign.id,
        cost_type="operator_time",
        basis="actual",
        event_at=now,
        recorded_at=now,
        operator_minutes="12.500",
        reason="Synthetic effort",
        evidence_ref="fixture:capacity-effort",
    )
    with workflow["roles"].connect("operator") as operator:
        record_cost_event(operator, cost, actor=workflow["actor"])
        assert (
            action_eligibility(operator, reviews[0])["review_capacity"]["reason"]
            == "capacity_effort_unallocated"
        )
        allocated = cost.model_copy(
            update={
                "event_id": uuid4(),
                "correction_of": cost.event_id,
                "extensions": {"bizdar.effort": {"activity": "sales"}},
                "operator_minutes": "60.001",
                "reason": "Synthetic allocation",
            }
        )
        record_cost_event(operator, allocated, actor=workflow["actor"])
        state = action_eligibility(operator, reviews[0])["review_capacity"]
        assert (
            state["reason"] == "sales_hours_exhausted"
            and state["recorded_sales_minutes"] == "60.001"
        )
        with pytest.raises(EligibilityError):
            record_workflow(operator, reviews[0], actor=workflow["actor"])
        restored = allocated.model_copy(
            update={
                "event_id": uuid4(),
                "correction_of": allocated.event_id,
                "extensions": {"bizdar.effort": {"activity": "delivery"}},
                "reason": "Synthetic activity correction",
            }
        )
        record_cost_event(operator, restored, actor=workflow["actor"])
        assert (
            action_eligibility(operator, reviews[0])["review_capacity"]["new_review_allowed"]
            is True
        )


def test_capacity_window_and_direct_sql_metadata_fail_closed(workflow):
    campaign, reviews = planned(workflow, start=datetime.now(UTC) + timedelta(days=1))
    with workflow["roles"].connect("operator") as operator:
        assert (
            action_eligibility(operator, reviews[0])["review_capacity"]["reason"]
            == "capacity_window_inactive"
        )
        with pytest.raises(EligibilityError):
            record_workflow(operator, reviews[0], actor=workflow["actor"])
        bad = CampaignInput(
            schema_version="1.0",
            id=uuid4(),
            name="Invalid direct fixture",
            offer_id=campaign.offer_id,
            channel="email",
        ).model_dump(mode="json")
        bad["extensions"] = {"bizdar.campaign_capacity": {"sales_hours": "NaN"}}
        with pytest.raises(psycopg.errors.CheckViolation):
            operator.execute(
                "SELECT bizdar_workflow_record('campaign',%s,%s)", (Jsonb(bad), workflow["actor"])
            )
