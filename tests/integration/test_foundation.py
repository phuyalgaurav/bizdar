import hashlib
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import uuid4

import psycopg
import pytest
from bizdar.contracts.api import SuppressionCommand
from bizdar.contracts.jobs import BudgetReservation, JobEnvelope
from bizdar.platform.budgets import BudgetLedger
from bizdar.platform.database import migrate
from bizdar.platform.jobs import InputConflictError, JobQueue, StaleLeaseError
from bizdar.platform.suppressions import eligible_business_ids, suppress
from psycopg.pq import TransactionStatus

pytestmark = pytest.mark.integration
ROOT = Path(__file__).resolve().parents[2]


def test_failed_migration_rolls_back_schema_and_history(database, tmp_path):
    with database.connect() as conn:
        for path in (ROOT / "migrations").glob("*.sql"):
            (tmp_path / path.name).write_bytes(path.read_bytes())
        (tmp_path / "9999_failure.sql").write_text(
            "CREATE TABLE must_rollback(id integer); SELECT missing_bizdar_function();"
        )
        with pytest.raises(psycopg.errors.UndefinedFunction):
            migrate(conn, tmp_path)
        assert (
            conn.execute("SELECT to_regclass('must_rollback') AS name").fetchone()["name"] is None
        )
        assert migrate(conn, ROOT / "migrations") == []


def test_inactive_budget_cannot_admit_work(database):
    with database.connect() as conn:
        budget_id = budget(conn)
        conn.execute("UPDATE resource_budgets SET window_end=clock_timestamp()-interval '1 minute'")
        with pytest.raises(psycopg.errors.RaiseException, match="window inactive"):
            BudgetLedger(conn).reserve(reservation(budget_id))


def test_held_reservation_cannot_have_partial_settlement(database):
    with database.connect() as conn:
        request = reservation(budget(conn))
        BudgetLedger(conn).reserve(request)
        with pytest.raises(psycopg.errors.CheckViolation):
            conn.execute("UPDATE budget_reservations SET requests_used=0")


def test_opt_out_cannot_be_scheduled_for_the_future(database):
    with database.connect() as conn:
        command = SuppressionCommand(
            schema_version="1.0",
            suppression_id=uuid4(),
            scope="business",
            target_key=str(uuid4()),
            reason="opt-out",
            effective_at=datetime.now(UTC) + timedelta(days=1),
        )
        with pytest.raises(ValueError, match="delayed"):
            suppress(conn, command)


def test_business_scope_does_not_silently_become_account_scope(database):
    with database.connect() as conn:
        parent, child = uuid4(), uuid4()
        conn.execute(
            "INSERT INTO businesses(id,canonical_name,country) VALUES (%s,'parent','US')",
            (parent,),
        )
        conn.execute(
            "INSERT INTO businesses(id,canonical_name,country,parent_id) "
            "VALUES (%s,'child','US',%s)",
            (child, parent),
        )
        suppress(
            conn,
            SuppressionCommand(
                schema_version="1.0",
                suppression_id=uuid4(),
                scope="business",
                target_key=str(parent),
                reason="one business only",
                effective_at=datetime.now(UTC),
            ),
        )
        assert eligible_business_ids(conn, [parent, child]) == [child]


def job(label=None, **overrides):
    digest = hashlib.sha256(str(label or uuid4()).encode()).hexdigest()
    return JobEnvelope.model_validate(
        {
            "schema_version": "1.0",
            "job_id": uuid4(),
            "job_type": "catalog_search",
            "input_fingerprint": digest,
            "payload_ref": "urn:sha256:" + digest,
            "available_at": datetime.now(UTC),
            **overrides,
        }
    )


def budget(conn, requests=10, byte_count=1000):
    return conn.execute(
        """
        INSERT INTO resource_budgets(scope_key,window_start,window_end,max_requests,max_bytes)
        VALUES ('test', clock_timestamp()-interval '1 hour',
            clock_timestamp()+interval '1 hour', %s,%s) RETURNING id
    """,
        (requests, byte_count),
    ).fetchone()["id"]


def reservation(budget_id, requests=2, byte_count=100, **overrides):
    return BudgetReservation.model_validate(
        {
            "schema_version": "1.0",
            "reservation_id": uuid4(),
            "budget_id": budget_id,
            "request_allowance": requests,
            "byte_allowance": byte_count,
            "accounting": "conservative",
            **overrides,
        }
    )


def test_migration_replay_and_checksum_drift(database, tmp_path):
    with database.connect() as conn:
        assert migrate(conn, ROOT / "migrations") == []
        for path in (ROOT / "migrations").glob("*.sql"):
            (tmp_path / path.name).write_text(path.read_text() + "\n-- changed\n")
        with pytest.raises(ValueError, match="applied migration changed"):
            migrate(conn, tmp_path)
        assert migrate(conn, ROOT / "migrations") == []


def test_source_permission_requires_support(database):
    with database.connect() as conn, pytest.raises(psycopg.errors.CheckViolation):
        conn.execute("""INSERT INTO source_registry(name,base_url,policy_status)
            VALUES ('unsupported permission','https://example.org','allowed')""")


def test_enqueue_is_idempotent_and_rejects_input_conflict(database):
    with database.connect() as conn:
        queue = JobQueue(conn)
        first = job("repeat")
        assert queue.enqueue(first) == first.job_id
        assert queue.enqueue(first.model_copy(update={"job_id": uuid4()})) == first.job_id
        with pytest.raises(InputConflictError):
            queue.enqueue(first.model_copy(update={"payload_ref": "urn:sha256:" + "b" * 64}))
        assert conn.execute("SELECT count(*) AS n FROM jobs").fetchone()["n"] == 1


def test_concurrent_claims_are_unique_and_transactions_close(database):
    with database.connect() as conn:
        for n in range(24):
            JobQueue(conn).enqueue(job(str(n)))

    def worker(n):
        claimed = []
        with database.connect() as conn:
            queue = JobQueue(conn)
            while item := queue.claim(f"worker-{n}"):
                assert conn.info.transaction_status == TransactionStatus.IDLE
                claimed.append(item.job_id)
        return claimed

    with ThreadPoolExecutor(max_workers=6) as pool:
        ids = [value for batch in pool.map(worker, range(6)) for value in batch]
    assert len(ids) == len(set(ids)) == 24


def test_claim_skips_locked_job(database):
    with database.connect() as first, database.connect() as second:
        queue = JobQueue(first)
        locked, other = job(), job()
        queue.enqueue(locked)
        queue.enqueue(other)
        with first.transaction():
            first.execute("SELECT id FROM jobs WHERE id = %s FOR UPDATE", (locked.job_id,))
            claimed = JobQueue(second).claim("unblocked")
            assert claimed.job_id == other.job_id


def test_expired_worker_cannot_complete_before_or_after_reclaim(database):
    with database.connect() as conn:
        queue = JobQueue(conn)
        task = job()
        queue.enqueue(task)
        old = queue.claim("old-worker")
        conn.execute("UPDATE jobs SET lease_until = clock_timestamp()-interval '1 second'")
        with pytest.raises(StaleLeaseError):
            queue.finish(old.job_id, old.lease_token, result_ref="old")
        assert queue.reap_expired() == 1
        current = queue.claim("new-worker")
        assert current.lease_token != old.lease_token
        with pytest.raises(StaleLeaseError):
            queue.finish(old.job_id, old.lease_token, result_ref="stale")
        queue.finish(current.job_id, current.lease_token, result_ref="fresh")


def test_failure_backoff_and_attempt_limit(database):
    with database.connect() as conn:
        queue = JobQueue(conn)
        queue.enqueue(job(), max_attempts=1)
        claimed = queue.claim("worker")
        queue.fail(
            claimed.job_id,
            claimed.lease_token,
            kind="unavailable",
            retryable=True,
            available_at=datetime.now(UTC) + timedelta(hours=1),
        )
        assert queue.claim("worker") is None
        assert conn.execute("SELECT status FROM jobs").fetchone()["status"] == "dead"


def test_completion_and_followup_are_atomic(database):
    with database.connect() as conn:
        queue = JobQueue(conn)
        original, followup = job(), job()
        queue.enqueue(original)
        claimed = queue.claim("worker")
        queue.enqueue(followup)
        conflicting = followup.model_copy(update={"payload_ref": "urn:sha256:" + "c" * 64})
        with pytest.raises(InputConflictError):
            queue.finish(
                claimed.job_id, claimed.lease_token, result_ref="output", followups=[conflicting]
            )
        assert (
            conn.execute("SELECT status FROM jobs WHERE id=%s", (original.job_id,)).fetchone()[
                "status"
            ]
            == "running"
        )
        queue.finish(claimed.job_id, claimed.lease_token, result_ref="output", followups=[followup])


def test_concurrent_reservations_cannot_overspend(database):
    with database.connect() as conn:
        budget_id = budget(conn)

    def attempt(_):
        with database.connect() as conn:
            try:
                BudgetLedger(conn).reserve(reservation(budget_id))
                return True
            except psycopg.errors.RaiseException:
                return False

    with ThreadPoolExecutor(max_workers=8) as pool:
        assert sum(pool.map(attempt, range(8))) == 5
    with database.connect() as conn:
        assert (
            conn.execute("SELECT requests_committed FROM resource_budgets").fetchone()[
                "requests_committed"
            ]
            == 10
        )


def test_reservation_replay_and_settlement(database):
    with database.connect() as conn:
        ledger = BudgetLedger(conn)
        request = reservation(budget(conn))
        ledger.reserve(request)
        ledger.reserve(request)
        with pytest.raises(psycopg.errors.InvalidParameterValue):
            ledger.reserve(request.model_copy(update={"request_allowance": 9}))
        with pytest.raises(psycopg.errors.InvalidParameterValue):
            ledger.settle(request.reservation_id, requests_used=3, bytes_used=0)
        ledger.settle(request.reservation_id, requests_used=1, bytes_used=50)
        ledger.settle(request.reservation_id, requests_used=1, bytes_used=50)
        with pytest.raises(psycopg.errors.InvalidParameterValue):
            ledger.settle(request.reservation_id, requests_used=0, bytes_used=0)
        row = conn.execute(
            "SELECT requests_committed,bytes_committed FROM resource_budgets"
        ).fetchone()
        assert row == {"requests_committed": 1, "bytes_committed": 50}


def test_crash_does_not_refund_possibly_spent_resources(database):
    with database.connect() as conn:
        queue = JobQueue(conn)
        task = job()
        queue.enqueue(task)
        queue.claim("crashed")
        request = reservation(budget(conn), job_id=task.job_id)
        BudgetLedger(conn).reserve(request)
        conn.execute("UPDATE jobs SET lease_until=clock_timestamp()-interval '1 second'")
        queue.reap_expired()
        assert (
            conn.execute("SELECT requests_committed FROM resource_budgets").fetchone()[
                "requests_committed"
            ]
            == request.request_allowance
        )


def test_suppression_filters_old_lists_parent_accounts_and_unknown_ids(database):
    with database.connect() as conn:
        parent, child, missing = uuid4(), uuid4(), uuid4()
        conn.execute(
            "INSERT INTO businesses(id,canonical_name,country) VALUES (%s,'parent','US')", (parent,)
        )
        conn.execute(
            """INSERT INTO businesses(id,canonical_name,country,parent_id)
            VALUES (%s,'branch','US',%s)""",
            (child, parent),
        )
        historical_ids = [parent, child, missing]
        assert eligible_business_ids(conn, historical_ids) == [parent, child]
        command = SuppressionCommand(
            schema_version="1.0",
            suppression_id=uuid4(),
            scope="account",
            target_key=str(parent),
            reason="opt-out",
            effective_at=datetime.now(UTC),
        )
        assert suppress(conn, command) == command.suppression_id
        assert eligible_business_ids(conn, historical_ids) == []
        assert suppress(conn, command.model_copy(update={"suppression_id": uuid4()})) == (
            command.suppression_id
        )


@pytest.mark.parametrize("scope,target", [("domain", "example.org"), ("contact", "a" * 64)])
def test_action_context_suppression(database, scope, target):
    with database.connect() as conn:
        business = uuid4()
        conn.execute(
            "INSERT INTO businesses(id,canonical_name,country) VALUES (%s,'fixture','US')",
            (business,),
        )
        suppress(
            conn,
            SuppressionCommand(
                schema_version="1.0",
                suppression_id=uuid4(),
                scope=scope,
                target_key=target,
                reason="opt-out",
                effective_at=datetime.now(UTC),
            ),
        )
        context = {"domain": target} if scope == "domain" else {"contact_hash": target}
        assert eligible_business_ids(conn, [business], **context) == []
