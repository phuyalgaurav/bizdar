"""Durable resource admission; a worker crash never refunds possible network spending."""

import psycopg

from bizdar.contracts.jobs import BudgetReservation


class BudgetLedger:
    def __init__(self, connection: psycopg.Connection):
        if not connection.autocommit:
            raise ValueError("budget operations require an autocommit connection")
        self.conn = connection

    def reserve(self, request: BudgetReservation) -> None:
        with self.conn.transaction():
            self.conn.execute(
                "SELECT bizdar_reserve_budget(%s,%s,%s,%s,%s,%s)",
                (
                    request.reservation_id,
                    request.budget_id,
                    request.request_allowance,
                    request.byte_allowance,
                    request.accounting,
                    request.job_id,
                ),
            )

    def settle(self, reservation_id, *, requests_used: int, bytes_used: int) -> None:
        with self.conn.transaction():
            self.conn.execute(
                "SELECT bizdar_settle_budget(%s,%s,%s)",
                (reservation_id, requests_used, bytes_used),
            )
