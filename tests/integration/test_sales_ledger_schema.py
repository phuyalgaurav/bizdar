"""Synthetic workflow/accounting invariants against real PostgreSQL; no revenue claim."""

from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from uuid import uuid4

import psycopg
import pytest
from psycopg.types.json import Jsonb

pytestmark = pytest.mark.integration


@pytest.fixture
def ledger(database):
    ids = {
        key: uuid4()
        for key in ("business", "opportunity", "campaign", "offer", "review", "attempt")
    }
    with database.connect() as conn:
        conn.execute(
            "INSERT INTO businesses(id,canonical_name,country) VALUES (%s,'Synthetic','US')",
            (ids["business"],),
        )
        conn.execute(
            "INSERT INTO opportunities(id,business_id,service) VALUES (%s,%s,'website_repair')",
            (ids["opportunity"], ids["business"]),
        )
        conn.execute(
            "INSERT INTO offer_versions(id,service,label,currency,quoted_amount,"
            "delivery_commitment) "
            "VALUES (%s,'website_repair','Synthetic repair','USD','100.123456','Test commitment')",
            (ids["offer"],),
        )
        conn.execute(
            "INSERT INTO campaigns(id,name,offer_id,channel) "
            "VALUES (%s,'Test campaign',%s,'email')",
            (ids["campaign"], ids["offer"]),
        )
        conn.execute(
            "INSERT INTO opportunity_reviews(id,business_id,opportunity_id,campaign_id,offer_id,"
            "service,actor,evidence_ref) VALUES "
            "(%s,%s,%s,%s,%s,'website_repair','test','fixture:review')",
            tuple(ids[k] for k in ("review", "business", "opportunity", "campaign", "offer")),
        )
        conn.execute(
            "INSERT INTO outreach_attempts(id,review_id,business_id,opportunity_id,campaign_id,"
            "offer_id,channel,attempted_at,actor,eligibility_snapshot,evidence_ref) "
            "VALUES (%s,%s,%s,%s,%s,%s,'email',clock_timestamp(),'test',%s,'fixture:attempt')",
            (
                *tuple(
                    ids[k]
                    for k in ("attempt", "review", "business", "opportunity", "campaign", "offer")
                ),
                Jsonb({"synthetic_fixture": True}),
            ),
        )
    return ids


def sale(
    conn,
    ids,
    *,
    kind="payment",
    amount="10.123456",
    currency="USD",
    payment_kind="deposit",
    refund_of=None,
    correction_of=None,
    event_id=None,
    **changes,
):
    values = {
        "id": event_id or uuid4(),
        "business_id": ids["business"],
        "opportunity_id": ids["opportunity"],
        "attempt_id": ids["attempt"],
        "event_type": kind,
        "event_at": datetime.now(UTC) - timedelta(seconds=1),
        "recorded_at": datetime.now(UTC),
        "amount": amount,
        "currency": currency,
        "payment_kind": payment_kind if kind == "payment" else None,
        "refund_of": refund_of,
        "correction_of": correction_of,
        "actor": "test",
        "evidence_ref": "fixture:receipt",
        "payload": Jsonb({"synthetic_fixture": True}),
        **changes,
    }
    names = list(values)
    conn.execute(
        "INSERT INTO sales_events("
        + ",".join(names)
        + ") VALUES ("
        + ",".join(["%s"] * len(names))
        + ")",
        tuple(values.values()),
    )
    return values["id"]


def test_quotes_deposits_payments_refunds_and_corrections_remain_distinct(database, ledger):
    with database.connect() as conn:
        deposit = sale(conn, ledger, amount="10.123456")
        corrected = sale(conn, ledger, amount="12.123456", correction_of=deposit)
        refund = sale(conn, ledger, kind="refund", amount="2.000001", refund_of=deposit)
        rows = conn.execute(
            "SELECT root_id,id,event_type,payment_kind,amount FROM current_sales_events "
            "ORDER BY event_type"
        ).fetchall()
        assert [(r["event_type"], r["payment_kind"], r["amount"]) for r in rows] == [
            ("payment", "deposit", Decimal("12.123456")),
            ("refund", None, Decimal("2.000001")),
        ]
        assert rows[0]["root_id"] == deposit and rows[0]["id"] == corrected
        assert rows[1]["id"] == refund
        assert conn.execute("SELECT count(*) AS n FROM sales_events").fetchone()["n"] == 3
        assert conn.execute("SELECT quoted_amount FROM offer_versions").fetchone()[
            "quoted_amount"
        ] == Decimal("100.123456")
        assert conn.execute("SELECT count(*) AS n FROM audit_events").fetchone()["n"] == 5


@pytest.mark.parametrize("amount", ["1.0000001", "-0.1", "NaN", "Infinity", "1000000000000"])
def test_money_rejects_precision_loss_negative_nonfinite_and_overflow(database, ledger, amount):
    with database.connect() as conn, pytest.raises(psycopg.errors.CheckViolation):
        sale(conn, ledger, amount=amount)


def test_payment_currency_ownership_and_observed_time_cannot_be_faked(database, ledger):
    with database.connect() as conn:
        with pytest.raises(psycopg.errors.CheckViolation, match="currency"):
            sale(conn, ledger, currency="NPR")
        with pytest.raises(psycopg.errors.CheckViolation, match="time"):
            sale(conn, ledger, event_at=datetime.now(UTC) + timedelta(days=1))
        other = uuid4()
        conn.execute(
            "INSERT INTO businesses(id,canonical_name,country) VALUES (%s,'Other','US')", (other,)
        )
        with pytest.raises(psycopg.errors.ForeignKeyViolation):
            sale(conn, ledger, business_id=other)


def test_refund_caps_rechecked_when_payment_or_refund_is_corrected(database, ledger):
    with database.connect() as conn:
        payment = sale(conn, ledger, amount="10")
        refund = sale(conn, ledger, kind="refund", amount="7", refund_of=payment)
        with pytest.raises(psycopg.errors.CheckViolation, match="exceed"):
            sale(conn, ledger, kind="refund", amount="4", refund_of=payment)
        with pytest.raises(psycopg.errors.CheckViolation, match="exceed"):
            sale(conn, ledger, amount="6", correction_of=payment)
        sale(conn, ledger, kind="refund", amount="5", refund_of=payment, correction_of=refund)
        sale(conn, ledger, amount="6", correction_of=payment)
        assert conn.execute(
            "SELECT sum(CASE WHEN event_type='refund' THEN -amount ELSE amount END) "
            "AS net FROM current_sales_events"
        ).fetchone()["net"] == Decimal("1")


def test_concurrent_refunds_cannot_exceed_payment(database, ledger):
    with database.connect() as conn:
        payment = sale(conn, ledger, amount="10")

    def refund(_):
        with database.connect() as conn:
            try:
                sale(conn, ledger, kind="refund", amount="7", refund_of=payment)
                return True
            except psycopg.errors.CheckViolation:
                return False

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sum(pool.map(refund, range(2))) == 1


def test_sales_and_cost_audit_history_is_append_only(database, ledger):
    with database.connect() as conn:
        payment = sale(conn, ledger)
        with pytest.raises(psycopg.errors.UniqueViolation):
            sale(conn, ledger, event_id=payment)
        for table in (
            "offer_versions",
            "opportunity_reviews",
            "outreach_attempts",
            "sales_events",
            "audit_events",
        ):
            with pytest.raises(psycopg.errors.ObjectNotInPrerequisiteState):
                conn.execute("DELETE FROM " + table)
            with pytest.raises(psycopg.errors.ObjectNotInPrerequisiteState):
                conn.execute("TRUNCATE " + table + " CASCADE")
        count = conn.execute("SELECT count(*) AS n FROM audit_events").fetchone()["n"]
        with pytest.raises(psycopg.errors.CheckViolation):
            conn.execute(
                "INSERT INTO audit_events(actor,action,entity_id,payload,payload_sha256,reason) "
                "VALUES ('test','invalid',%s,'{}',%s,'test')",
                (uuid4(), "a" * 64),
            )
        assert conn.execute("SELECT count(*) AS n FROM audit_events").fetchone()["n"] == count


def test_estimated_and_actual_costs_and_unpriced_operator_time_are_preserved(database, ledger):
    with database.connect() as conn:
        for basis, amount, minutes in (
            ("estimated", "3.123456", None),
            ("actual", "2.123456", None),
            ("actual", None, "12.500"),
        ):
            conn.execute(
                "INSERT INTO cost_events(id,business_id,opportunity_id,campaign_id,cost_type,"
                "basis,event_at,amount,currency,operator_minutes,actor,evidence_ref,reason) "
                "VALUES (%s,%s,%s,%s,%s,%s,clock_timestamp(),%s,%s,%s,"
                "'test','fixture:cost','test')",
                (
                    uuid4(),
                    ledger["business"],
                    ledger["opportunity"],
                    ledger["campaign"],
                    "operator_time" if minutes else "delivery",
                    basis,
                    amount,
                    "USD" if amount else None,
                    minutes,
                ),
            )
        rows = conn.execute(
            "SELECT basis,sum(amount) AS known_cost,sum(operator_minutes) AS minutes "
            "FROM current_cost_events GROUP BY basis ORDER BY basis"
        ).fetchall()
        assert rows[0] == {
            "basis": "actual",
            "known_cost": Decimal("2.123456"),
            "minutes": Decimal("12.500"),
        }
        assert rows[1]["known_cost"] == Decimal("3.123456")
        with pytest.raises(psycopg.errors.ObjectNotInPrerequisiteState):
            conn.execute("UPDATE cost_events SET amount=0")
