from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import psycopg
import pytest
from test_sales_ledger_schema import ledger as ledger

from bizdar.contracts.api import CostEvent, SalesEvent
from bizdar.platform.jobs import InputConflictError
from bizdar.platform.sales import record_cost_event, record_sales_event
from bizdar.platform.suppressions import eligible_business_ids

pytestmark = pytest.mark.integration


def payment(ids, **changes):
    return SalesEvent(
        schema_version="1.0",
        event_id=uuid4(),
        business_id=ids["business"],
        opportunity_id=ids["opportunity"],
        attempt_id=ids["attempt"],
        event_type="payment",
        event_at=datetime.now(UTC) - timedelta(seconds=3),
        recorded_at=datetime.now(UTC) - timedelta(seconds=2),
        amount="10.123456",
        currency="USD",
        evidence_ref="fixture:synthetic-payment",
        extensions={"synthetic_fixture": True, "bizdar.sales": {"payment_kind": "deposit"}},
        **changes,
    )


def cost(ids, **changes):
    values = dict(
        schema_version="1.0",
        event_id=uuid4(),
        business_id=ids["business"],
        opportunity_id=ids["opportunity"],
        campaign_id=ids["campaign"],
        cost_type="operator_time",
        basis="actual",
        event_at=datetime.now(UTC) - timedelta(seconds=3),
        recorded_at=datetime.now(UTC) - timedelta(seconds=2),
        operator_minutes="12.500",
        evidence_ref="fixture:synthetic-timesheet",
        reason="Synthetic operator time",
        extensions={"synthetic_fixture": True},
    )
    return CostEvent(**{**values, **changes})


def test_payment_retry_is_idempotent_and_changed_payload_or_actor_is_rejected(database, ledger):
    event = payment(ledger)
    with database.connect() as conn:
        assert record_sales_event(conn, event, actor="synthetic_operator") == event.event_id
        assert record_sales_event(conn, event, actor="synthetic_operator") == event.event_id
        for changed, actor in [
            (event.model_copy(update={"amount": "11"}), "synthetic_operator"),
            (event, "different_operator"),
        ]:
            with pytest.raises(InputConflictError):
                record_sales_event(conn, changed, actor=actor)
        assert conn.execute("SELECT count(*) AS n FROM sales_events").fetchone()["n"] == 1
        assert conn.execute("SELECT count(*) AS n FROM audit_events").fetchone()["n"] == 3


def test_concurrent_repeated_submission_records_one_payment_and_audit(database, ledger):
    event = payment(ledger)

    def submit(_):
        with database.connect() as conn:
            return record_sales_event(conn, event, actor="synthetic_operator")

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert list(pool.map(submit, range(2))) == [event.event_id, event.event_id]
    with database.connect() as conn:
        assert conn.execute("SELECT count(*) AS n FROM sales_events").fetchone()["n"] == 1
        assert conn.execute("SELECT count(*) AS n FROM audit_events").fetchone()["n"] == 3


def test_optout_event_is_atomic_and_replay_restores_missing_suppression(database, ledger):
    event = SalesEvent(
        schema_version="1.0",
        event_id=uuid4(),
        business_id=ledger["business"],
        event_type="opt_out",
        event_at=datetime.now(UTC) - timedelta(seconds=3),
        recorded_at=datetime.now(UTC) - timedelta(seconds=2),
        evidence_ref="fixture:synthetic-optout",
    )
    with database.connect() as conn:
        ids = [ledger["business"]]
        assert eligible_business_ids(conn, ids) == ids
        record_sales_event(conn, event, actor="synthetic_operator")
        assert eligible_business_ids(conn, ids) == []
        conn.execute("DELETE FROM suppressions")  # Simulated stale restoration by administrator.
        record_sales_event(conn, event, actor="synthetic_operator")
        assert eligible_business_ids(conn, ids) == []
        assert conn.execute("SELECT count(*) AS n FROM sales_events").fetchone()["n"] == 1


def test_cost_retries_preserve_unknown_amount_and_later_valuation_is_a_correction(database, ledger):
    event = cost(ledger)
    with database.connect() as conn:
        assert record_cost_event(conn, event, actor="synthetic_operator") == event.event_id
        record_cost_event(conn, event, actor="synthetic_operator")
        valued = cost(
            ledger,
            amount="5.125000",
            currency="USD",
            correction_of=event.event_id,
            reason="Synthetic labor valuation correction",
        )
        record_cost_event(conn, valued, actor="synthetic_operator")
        row = conn.execute(
            "SELECT amount,currency,operator_minutes FROM current_cost_events"
        ).fetchone()
        assert str(row["amount"]) == "5.125000" and row["currency"] == "USD"
        assert str(row["operator_minutes"]) == "12.500"
        assert conn.execute("SELECT count(*) AS n FROM cost_events").fetchone()["n"] == 2
        with pytest.raises(InputConflictError):
            record_cost_event(
                conn,
                event.model_copy(update={"operator_minutes": "13"}),
                actor="synthetic_operator",
            )


def test_payment_needs_explicit_kind_and_corrections_need_a_reason(database, ledger):
    event = payment(ledger)
    with database.connect() as conn:
        with pytest.raises(ValueError):
            record_sales_event(
                conn, event.model_copy(update={"extensions": {}}), actor="synthetic_operator"
            )
        record_sales_event(conn, event, actor="synthetic_operator")
        corrected = event.model_copy(
            update={"event_id": uuid4(), "correction_of": event.event_id, "amount": "9"}
        )
        with pytest.raises(ValueError):
            record_sales_event(conn, corrected, actor="synthetic_operator")
        assert conn.execute("SELECT count(*) AS n FROM sales_events").fetchone()["n"] == 1


def test_refund_writer_retries_and_corrections_retain_exact_cash_history(database, ledger):
    paid = payment(ledger)
    refund = paid.model_copy(
        update={
            "event_id": uuid4(),
            "event_type": "refund",
            "amount": "2.123456",
            "extensions": {
                "bizdar.sales": {"refund_of": str(paid.event_id), "reason": "Synthetic refund"}
            },
        }
    )
    with database.connect() as conn:
        record_sales_event(conn, paid, actor="synthetic_operator")
        record_sales_event(conn, refund, actor="synthetic_operator")
        record_sales_event(conn, refund, actor="synthetic_operator")
        changed = refund.model_copy(
            update={"event_id": uuid4(), "correction_of": refund.event_id, "amount": "3.123456"}
        )
        record_sales_event(conn, changed, actor="synthetic_operator")
        assert (
            str(
                conn.execute(
                    "SELECT sum(CASE WHEN event_type='refund' THEN -amount ELSE amount END) "
                    "AS net FROM current_sales_events"
                ).fetchone()["net"]
            )
            == "7.000000"
        )
        assert conn.execute("SELECT count(*) AS n FROM sales_events").fetchone()["n"] == 3


def test_only_operator_can_record_outcomes_without_raw_table_writes(runtime_roles, ledger):
    event = payment(ledger)
    with runtime_roles.connect("operator") as operator:
        record_sales_event(operator, event, actor="synthetic_operator")
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            operator.execute("DELETE FROM sales_events")
    with runtime_roles.connect("worker") as worker:
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            record_sales_event(worker, event, actor="synthetic_operator")
