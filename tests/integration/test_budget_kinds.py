"""Per-kind limits use the existing transactional shared ledger, including uncertain work."""

from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4

import psycopg
import pytest
from psycopg.types.json import Jsonb

from bizdar.contracts.jobs import BudgetReservation
from bizdar.platform.budgets import BudgetLedger

pytestmark = pytest.mark.integration


def budget(database, limits):
    with database.connect() as conn:
        return conn.execute(
            "INSERT INTO resource_budgets(scope_key,window_start,window_end,"
            "max_requests,max_bytes,kind_limits) "
            "VALUES (%s,clock_timestamp()-interval '1 hour',"
            "clock_timestamp()+interval '1 day',1000,1048576,%s) RETURNING id",
            (str(uuid4()), Jsonb(limits)),
        ).fetchone()["id"]


def request(ident, kind, *, requests=1):
    return BudgetReservation(
        schema_version="1.0",
        reservation_id=uuid4(),
        budget_id=ident,
        request_allowance=requests,
        byte_allowance=1024,
        accounting="conservative",
        extensions={"acquisition.kind": kind},
    )


def test_query_page_counts_once_while_global_fanout_remains_charged(database):
    ident = budget(database, {"search": 1})
    with database.connect() as conn:
        ledger = BudgetLedger(conn)
        first = request(ident, "metasearch", requests=2)
        ledger.reserve(first)
        ledger.reserve(first)
        with pytest.raises(psycopg.errors.RaiseException, match="search call ceiling"):
            ledger.reserve(request(ident, "metasearch", requests=2))
        row = conn.execute(
            "SELECT requests_committed,bytes_committed,kind_committed "
            "FROM resource_budgets WHERE id=%s",
            (ident,),
        ).fetchone()
        assert row == {
            "requests_committed": 2,
            "bytes_committed": 1024,
            "kind_committed": {"search": 1},
        }


def test_only_a_verified_unsent_settlement_refunds_the_kind_slot(database):
    ident = budget(database, {"html": 1})
    with database.connect() as conn:
        ledger = BudgetLedger(conn)
        first = request(ident, "business_html")
        ledger.reserve(first)
        with pytest.raises(psycopg.errors.RaiseException):
            ledger.reserve(request(ident, "business_html"))
        ledger.settle(first.reservation_id, requests_used=0, bytes_used=0)
        ledger.settle(first.reservation_id, requests_used=0, bytes_used=0)
        second = request(ident, "business_html")
        ledger.reserve(second)
        ledger.settle(second.reservation_id, requests_used=1, bytes_used=10)
        with pytest.raises(psycopg.errors.RaiseException):
            ledger.reserve(request(ident, "business_html"))
        assert conn.execute(
            "SELECT kind_committed FROM resource_budgets WHERE id=%s", (ident,)
        ).fetchone()["kind_committed"] == {"html": 1}


def test_json_and_rdf_catalogs_share_one_kind_ceiling_under_concurrency(database):
    ident = budget(database, {"catalog": 2})

    def reserve(number):
        with database.connect() as conn:
            try:
                BudgetLedger(conn).reserve(
                    request(ident, "catalog_metadata" if number % 2 else "catalog_rdf_metadata")
                )
                return True
            except psycopg.errors.RaiseException:
                return False

    with ThreadPoolExecutor(max_workers=8) as pool:
        results = list(pool.map(reserve, range(8)))
    assert sum(results) == 2
    with database.connect() as conn:
        assert (
            conn.execute(
                "SELECT count(*) AS n FROM budget_reservations WHERE budget_id=%s", (ident,)
            ).fetchone()["n"]
            == 2
        )


def test_unrelated_kind_and_global_byte_limits_are_both_preserved(database):
    ident = budget(database, {"search": 1, "html": 1})
    with database.connect() as conn:
        ledger = BudgetLedger(conn)
        ledger.reserve(request(ident, "metasearch", requests=2))
        ledger.reserve(request(ident, "business_html"))
        with pytest.raises(psycopg.errors.RaiseException):
            ledger.reserve(request(ident, "business_html"))
        ledger.reserve(request(ident, "distribution_preview"))
        row = conn.execute(
            "SELECT requests_committed,kind_committed FROM resource_budgets WHERE id=%s", (ident,)
        ).fetchone()
        assert row == {"requests_committed": 4, "kind_committed": {"search": 1, "html": 1}}


def test_restricted_worker_reservation_obeys_the_same_kind_trigger(database, runtime_roles):
    ident = budget(database, {"search": 1})
    with runtime_roles.connect("worker") as conn:
        ledger = BudgetLedger(conn)
        ledger.reserve(request(ident, "metasearch", requests=2))
        with pytest.raises(psycopg.errors.RaiseException, match="search call ceiling"):
            ledger.reserve(request(ident, "metasearch", requests=2))
