"""Idempotent append-only outcome/cost recording; this module never sends outreach."""

from typing import Annotated, Literal
from uuid import UUID

import psycopg
from psycopg.types.json import Jsonb
from pydantic import Field

from bizdar.contracts.api import CostEvent, SalesEvent
from bizdar.contracts.common import Record
from bizdar.contracts.registry import validate_message
from bizdar.platform.database import require_idle
from bizdar.platform.jobs import InputConflictError
from bizdar.platform.planning import EffortAllocation


class SalesDetails(Record):
    payment_kind: Literal["deposit", "final"] | None = None
    refund_of: UUID | None = None
    reason: Annotated[str, Field(min_length=1, max_length=500)] | None = None


def _record(conn, event, actor, *, cost):
    require_idle(conn)
    if not isinstance(actor, str) or not 1 <= len(actor.strip()) <= 100:
        raise ValueError("recording requires an operator identity of 1 to 100 characters")
    name = "api/cost-event" if cost else "api/sales-event"
    event = validate_message(name, event.model_dump(mode="json"))
    if cost and "bizdar.effort" in event.extensions:
        EffortAllocation.model_validate(event.extensions["bizdar.effort"])
    if not cost:
        details = SalesDetails.model_validate(event.extensions.get("bizdar.sales", {}))
        if (event.event_type == "payment") != (details.payment_kind is not None):
            raise ValueError("payment records require explicit deposit/final classification")
        if (event.event_type == "refund") != (details.refund_of is not None):
            raise ValueError("refund records must reference their original payment")
        if event.correction_of is not None and details.reason is None:
            raise ValueError("sales corrections require a retained reason")
    command = (
        "SELECT bizdar_record_cost_event(%s,%s) AS id"
        if cost
        else "SELECT bizdar_record_sales_event(%s,%s) AS id"
    )
    try:
        with conn.transaction():
            conn.execute("SET LOCAL lock_timeout='5s'")
            conn.execute("SET LOCAL statement_timeout='10s'")
            return conn.execute(command, (Jsonb(event.model_dump(mode="json")), actor)).fetchone()[
                "id"
            ]
    except psycopg.DatabaseError as error:
        if error.sqlstate == "BZ001":
            raise InputConflictError("event ID reused with different recording inputs") from error
        if error.sqlstate in {"22023", "23514", "23503", "23502"}:
            raise ValueError(
                "event violates workflow, ownership, time or accounting constraints"
            ) from error
        raise


def record_sales_event(conn: psycopg.Connection, event: SalesEvent, *, actor: str) -> UUID:
    """Payments need explicit deposit/final kind; refunds cite their original payment.

    These fields and correction reason live in optional namespaced `bizdar.sales`
    metadata without changing the adopted SalesEvent v1 contract.
    """
    return _record(conn, event, actor, cost=False)


def record_cost_event(conn: psycopg.Connection, event: CostEvent, *, actor: str) -> UUID:
    return _record(conn, event, actor, cost=True)
