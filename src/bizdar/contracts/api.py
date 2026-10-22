"""Outcome and suppression handoffs (domain steward C)."""

from typing import Annotated, Literal
from uuid import UUID

from pydantic import Field

from bizdar.contracts.common import Message, Money, Timestamp


class SalesEvent(Message):
    event_id: UUID
    business_id: UUID
    opportunity_id: UUID | None = None
    attempt_id: UUID | None = None
    event_type: Literal["reply", "meeting", "proposal", "payment", "refund", "rejection", "opt_out"]
    event_at: Timestamp
    recorded_at: Timestamp
    amount: Money | None = None
    currency: Annotated[str, Field(pattern=r"^[A-Z]{3}$")] | None = None
    correction_of: UUID | None = None
    evidence_ref: str | None = None


class SuppressionCommand(Message):
    suppression_id: UUID
    scope: Literal["business", "account", "campaign", "domain", "contact"]
    target_key: Annotated[str, Field(min_length=1, max_length=253)]
    reason: Annotated[str, Field(min_length=1, max_length=500)]
    effective_at: Timestamp


class CostEvent(Message):
    """Exact cost and effort handoff; unknown money is distinct from a zero cost."""

    event_id: UUID
    business_id: UUID
    opportunity_id: UUID
    campaign_id: UUID
    cost_type: Literal["acquisition", "sales", "delivery", "operator_time", "other"]
    basis: Literal["estimated", "actual"]
    event_at: Timestamp
    recorded_at: Timestamp
    amount: Money | None = None
    currency: Annotated[str, Field(pattern=r"^[A-Z]{3}$")] | None = None
    operator_minutes: (
        Annotated[str, Field(pattern=r"^(0|[1-9][0-9]{0,5})(\.[0-9]{1,3})?$")] | None
    ) = None
    correction_of: UUID | None = None
    evidence_ref: Annotated[str, Field(min_length=1, max_length=4096)]
    reason: Annotated[str, Field(min_length=1, max_length=500)]
