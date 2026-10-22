from datetime import UTC, datetime, timedelta

import pytest
from pydantic import ValidationError

from bizdar.platform.planning import CampaignCapacity, OfferEconomics


def assumptions(**changes):
    return {
        "delivery_hours_low": "10",
        "delivery_hours_base": "20",
        "delivery_hours_high": "30",
        "internal_hourly_cost": "20",
        "third_party_cost": "50",
        "refund_rework_allowance": "100",
        "payment_schedule": "Synthetic deposit and acceptance schedule",
        "maximum_concurrent_projects": 2,
        "minimum_contribution": "500",
        **changes,
    }


def test_offer_scenarios_preserve_precision_and_do_not_predict_collected_cash():
    plan = OfferEconomics.model_validate(assumptions())
    scenarios = plan.scenarios("1200")
    assert [r["modeled_contribution_before_sales"] for r in scenarios] == ["850", "650", "450"]
    assert [r["meets_declared_minimum_before_sales"] for r in scenarios] == [True, True, False]
    precise = OfferEconomics.model_validate(
        assumptions(
            delivery_hours_low="20.001",
            delivery_hours_base="20.001",
            internal_hourly_cost="20.000001",
        )
    )
    assert precise.scenarios("1200")[0]["modeled_cost"] == "550.020020001"


@pytest.mark.parametrize(
    "change",
    [
        {"delivery_hours_low": "21"},
        {"delivery_hours_base": "-1"},
        {"internal_hourly_cost": 20},
        {"maximum_concurrent_projects": 1.5},
        {"refund_rework_allowance": "NaN"},
        {"payment_schedule": ""},
    ],
)
def test_invalid_offer_assumptions_are_rejected(change):
    with pytest.raises(ValidationError):
        OfferEconomics.model_validate(assumptions(**change))


def test_capacity_requires_an_exact_aware_seven_day_window_and_integer_backlog():
    now = datetime.now(UTC)
    values = dict(
        period_start=now,
        period_end=now + timedelta(days=7),
        sales_hours="5.125",
        delivery_hours="20",
        reviewed_backlog_limit=10,
    )
    assert CampaignCapacity(**values).sales_hours == "5.125"
    for changes in [
        {"period_end": now + timedelta(days=8)},
        {"reviewed_backlog_limit": -1},
        {"reviewed_backlog_limit": 1.0},
        {"period_start": now.replace(tzinfo=None)},
    ]:
        with pytest.raises(ValidationError):
            CampaignCapacity(**{**values, **changes})
