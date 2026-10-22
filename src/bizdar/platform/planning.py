"""Operator-declared assumptions, distinct from observed cash or learned forecasts."""

from decimal import Decimal
from typing import Annotated, Literal

from pydantic import Field, model_validator

from bizdar.contracts.common import Money, Record, Timestamp

Hours = Annotated[str, Field(pattern=r"^(0|[1-9][0-9]{0,5})(\.[0-9]{1,3})?$")]


class EffortAllocation(Record):
    activity: Literal["sales", "delivery"]


class OfferEconomics(Record):
    delivery_hours_low: Hours
    delivery_hours_base: Hours
    delivery_hours_high: Hours
    internal_hourly_cost: Money
    third_party_cost: Money
    refund_rework_allowance: Money
    payment_schedule: Annotated[str, Field(min_length=1, max_length=4000)]
    maximum_concurrent_projects: Annotated[int, Field(strict=True, ge=1, le=10000)]
    minimum_contribution: Money

    @model_validator(mode="after")
    def ordered_hours(self):
        if not (
            Decimal(self.delivery_hours_low)
            <= Decimal(self.delivery_hours_base)
            <= Decimal(self.delivery_hours_high)
        ):
            raise ValueError("delivery hours must be ordered low, base, high")
        return self

    def scenarios(self, quote: str):
        result = []
        for name in ("low", "base", "high"):
            hours = Decimal(getattr(self, "delivery_hours_" + name))
            modeled_cost = (
                hours * Decimal(self.internal_hourly_cost)
                + Decimal(self.third_party_cost)
                + Decimal(self.refund_rework_allowance)
            )
            contribution = Decimal(quote) - modeled_cost
            result.append(
                {
                    "delivery_hours_scenario": name,
                    "hours": str(hours),
                    "modeled_cost": str(modeled_cost),
                    "modeled_contribution_before_sales": str(contribution),
                    "meets_declared_minimum_before_sales": contribution
                    >= Decimal(self.minimum_contribution),
                }
            )
        return result


class CampaignCapacity(Record):
    period_start: Timestamp
    period_end: Timestamp
    sales_hours: Hours
    delivery_hours: Hours
    reviewed_backlog_limit: Annotated[int, Field(strict=True, ge=0, le=100000)]

    @model_validator(mode="after")
    def weekly_window(self):
        if (self.period_end - self.period_start).total_seconds() != 7 * 86400:
            raise ValueError("campaign capacity must declare an exact seven-day window")
        return self


def offer_planning(payload):
    value = payload.get("extensions", {}).get("bizdar.offer_economics") if payload else None
    if value is None:
        return None
    plan = OfferEconomics.model_validate(value)
    return {
        "assumptions": plan.model_dump(mode="json"),
        "scenarios": plan.scenarios(payload["quoted_amount"]),
        "assumptions_only": True,
        "includes_sales_effort": False,
    }
