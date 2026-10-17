"""Durable resource admission; a worker crash never refunds possible network spending."""

import psycopg
from psycopg.types.json import Jsonb

from bizdar.contracts.jobs import BudgetReservation
from bizdar.contracts.registry import validate_message
from bizdar.platform.database import require_idle


class BudgetLedger:
    def __init__(self, connection: psycopg.Connection):
        require_idle(connection)
        self.conn = connection

    def reserve(self, request: BudgetReservation) -> None:
        require_idle(self.conn)
        request = validate_message("jobs/budget-reservation", request.model_dump(mode="json"))
        with self.conn.transaction():
            self.conn.execute(
                "SELECT bizdar_reserve_budget(%s,%s,%s,%s,%s,%s,%s)",
                (
                    request.reservation_id,
                    request.budget_id,
                    request.request_allowance,
                    request.byte_allowance,
                    request.accounting,
                    request.job_id,
                    Jsonb(request.extensions),
                ),
            )

    def settle(self, reservation_id, *, requests_used: int, bytes_used: int) -> None:
        require_idle(self.conn)
        with self.conn.transaction():
            self.conn.execute(
                "SELECT bizdar_settle_budget(%s,%s,%s)",
                (reservation_id, requests_used, bytes_used),
            )
