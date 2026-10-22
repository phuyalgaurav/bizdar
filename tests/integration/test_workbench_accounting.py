"""Real restricted API accounting: correction history, exact money and honest totals."""

from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from test_rank_publication import cohort as cohort
from test_workbench_api import api_client as api_client
from test_workflow import workflow as workflow

pytestmark = pytest.mark.integration


def seed_accounting(client, wf):
    review = wf["review"].model_dump(mode="json")
    assert client.post("/api/workflow/review", json=review).status_code == 200
    attempt = {
        "schema_version": "1.0",
        "id": str(uuid4()),
        "review_id": review["id"],
        "attempted_at": datetime.now(UTC).isoformat(),
        "evidence_ref": "fixture:synthetic-accounting-attempt",
    }
    assert client.post("/api/workflow/attempt", json=attempt).status_code == 200
    now = datetime.now(UTC).isoformat()
    payment = {
        "schema_version": "1.0",
        "event_id": str(uuid4()),
        "business_id": review["business_id"],
        "opportunity_id": review["opportunity_id"],
        "attempt_id": attempt["id"],
        "event_type": "payment",
        "event_at": now,
        "recorded_at": now,
        "amount": "10.123456",
        "currency": "USD",
        "evidence_ref": "fixture:synthetic-accounting-payment",
        "extensions": {"bizdar.sales": {"payment_kind": "deposit"}},
    }
    cost = {
        "schema_version": "1.0",
        "event_id": str(uuid4()),
        "business_id": review["business_id"],
        "opportunity_id": review["opportunity_id"],
        "campaign_id": review["campaign_id"],
        "cost_type": "operator_time",
        "basis": "actual",
        "event_at": now,
        "recorded_at": now,
        "operator_minutes": "12.500",
        "reason": "Synthetic unpriced labor",
        "evidence_ref": "fixture:synthetic-timesheet",
    }
    assert client.post("/api/sales-events", json=payment).status_code == 200
    assert client.post("/api/cost-events", json=cost).status_code == 200
    return payment, cost


def test_report_current_corrections_exact_balances_and_unknown_labor(api_client):
    client, wf = api_client
    payment, cost = seed_accounting(client, wf)
    campaign = str(wf["review"].campaign_id)
    report = client.get(f"/api/campaigns/{campaign}/report").json()
    assert report["campaign"]["quoted_amount"] == "100.123456"
    assert report["balances"][0]["net_collected"] == "10.123456"
    assert report["costs"][0]["amount"] is None
    assert report["costs"][0]["operator_minutes"] == "12.500"
    assert report["costs"][0]["unpriced_records"] == 1
    assert report["full_contribution_known"] is False
    assert report["delivery_capacity_known"] is False
    now = datetime.now(UTC).isoformat()
    corrected_payment = {
        **payment,
        "event_id": str(uuid4()),
        "correction_of": payment["event_id"],
        "amount": "8.123456",
        "recorded_at": now,
        "extensions": {"bizdar.sales": {"payment_kind": "deposit", "reason": "Receipt corrected"}},
    }
    corrected_cost = {
        **cost,
        "event_id": str(uuid4()),
        "correction_of": cost["event_id"],
        "amount": "2.500000",
        "currency": "USD",
        "recorded_at": now,
        "reason": "Synthetic labor valuation",
    }
    for _ in range(2):
        assert client.post("/api/sales-events", json=corrected_payment).status_code == 200
        assert client.post("/api/cost-events", json=corrected_cost).status_code == 200
    estimate = {
        **cost,
        "event_id": str(uuid4()),
        "basis": "estimated",
        "amount": "999.000000",
        "currency": "USD",
    }
    assert client.post("/api/cost-events", json=estimate).status_code == 200
    report = client.get(f"/api/campaigns/{campaign}/report").json()
    assert report["balances"] == [
        {
            "currency": "USD",
            "paid": "8.123456",
            "refunded": "0",
            "net_collected": "8.123456",
            "recorded_priced_actual_costs": "2.500000",
            "cash_after_recorded_priced_costs": "5.623456",
        }
    ]
    assert report["cash"][0]["deposits"] == "8.123456"
    assert len(report["costs"]) == 2
    for kind, original, correction in [
        ("sales", payment, corrected_payment),
        ("cost", cost, corrected_cost),
    ]:
        retained = client.get(f"/api/ledger/{kind}/{original['event_id']}").json()
        assert retained["successor_id"] == correction["event_id"]
        assert retained["payload"]["event_id"] == original["event_id"]
        current = client.get(f"/api/ledger/{kind}/{correction['event_id']}").json()
        assert current["correction_of"] == original["event_id"]
        assert current["successor_id"] is None
    # Unknown/read scope failures do not become a fake empty financial summary.
    assert client.get(f"/api/campaigns/{uuid4()}/report").status_code == 404
    assert client.get(f"/api/ledger/unknown/{payment['event_id']}").status_code == 404
    assert client.get(f"/api/ledger/sales/{uuid4()}").status_code == 404


def test_offer_campaign_creation_does_not_invent_collected_cash_or_permissions(api_client):
    client, _ = api_client
    offer = {
        "schema_version": "1.0",
        "id": str(uuid4()),
        "service": "website_repair",
        "label": "Synthetic UI offer",
        "currency": "NPR",
        "quoted_amount": "12000.123456",
        "delivery_commitment": "Synthetic delivery acceptance and exclusions",
        "extensions": {
            "bizdar.offer_economics": {
                "delivery_hours_low": "10",
                "delivery_hours_base": "20",
                "delivery_hours_high": "30",
                "internal_hourly_cost": "20",
                "third_party_cost": "50",
                "refund_rework_allowance": "100",
                "payment_schedule": "Synthetic deposit and acceptance",
                "maximum_concurrent_projects": 2,
                "minimum_contribution": "500",
            }
        },
    }
    start = datetime.now(UTC) - timedelta(minutes=1)
    campaign = {
        "schema_version": "1.0",
        "id": str(uuid4()),
        "name": "Synthetic UI campaign",
        "offer_id": offer["id"],
        "channel": "phone",
        "extensions": {
            "bizdar.campaign_capacity": {
                "period_start": start.isoformat(),
                "period_end": (start + timedelta(days=7)).isoformat(),
                "sales_hours": "10",
                "delivery_hours": "40",
                "reviewed_backlog_limit": 2,
            }
        },
    }
    for _ in range(2):
        assert client.post("/api/workflow/offer", json=offer).status_code == 200
        assert client.post("/api/workflow/campaign", json=campaign).status_code == 200
    offers = client.get("/api/offers").json()
    assert sum(o["id"] == offer["id"] for o in offers) == 1
    report = client.get(f"/api/campaigns/{campaign['id']}/report").json()
    assert report["campaign"]["quoted_amount"] == "12000.123456"
    assert report["balances"] == [] and report["cash"] == []
    assert report["counts"]["attempts"] == 0
    assert report["counts"]["reviews"] == 0
    assert report["offer_planning"]["assumptions_only"] is True
    assert report["offer_planning"]["includes_sales_effort"] is False
    assert (
        report["offer_planning"]["scenarios"][1]["modeled_contribution_before_sales"]
        == "11450.123456"
    )
    assert report["review_capacity"]["declared"] is True
    assert report["review_capacity"]["new_review_allowed"] is True
