import base64
import hashlib
import io
import json
import os
import subprocess
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from uuid import UUID, uuid4

import psycopg
import pytest
from psycopg.pq import TransactionStatus

from bizdar.contracts.jobs import BudgetReservation, JobEnvelope
from bizdar.contracts.registry import validate_message
from bizdar.platform.artifacts import ArtifactStore
from bizdar.platform.budgets import BudgetLedger
from bizdar.platform.database import migrate
from bizdar.platform.jobs import InputConflictError, JobQueue, StaleLeaseError
from bizdar.platform.suppressions import eligible_business_ids
from tests.support.paths import ROOT

pytestmark = pytest.mark.integration


@pytest.fixture(scope="session")
def go_probe(tmp_path_factory):
    binary = tmp_path_factory.mktemp("go-worker") / "workerprobe"
    result = subprocess.run(
        ["go", "build", "-o", str(binary), "./tests/helpers/workerprobe"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    assert result.returncode == 0, result.stderr

    def invoke(database=None, **request):
        env = os.environ.copy()
        if database:
            env["BIZDAR_TEST_DSN"] = database.dsn
        process = subprocess.run(
            [str(binary)],
            input=json.dumps(request, default=str),
            capture_output=True,
            text=True,
            env=env,
            timeout=15,
            check=False,
        )
        assert process.returncode == 0, process.stderr
        return json.loads(process.stdout)

    return invoke


def task(**overrides):
    digest = hashlib.sha256(uuid4().bytes).hexdigest()
    return JobEnvelope(
        schema_version="1.0",
        job_id=uuid4(),
        job_type="catalog_search",
        input_fingerprint=digest,
        payload_ref="urn:sha256:" + digest,
        available_at=datetime.now(UTC),
        **overrides,
    )


def success(response):
    assert response["error_code"] == "", response["error"]
    return response["result"]


def test_python_producer_go_worker_preserves_metadata_and_hands_back(database, go_probe):
    original = task(extensions={"large_integer": 9007199254740993, "language": "नेपाली"})
    followup = task()
    with database.connect() as conn:
        JobQueue(conn).enqueue(original)
    claimed = success(go_probe(database, operation="claim", worker="go", lease_seconds=60))
    validate_message("jobs/claimed-job", claimed)
    assert claimed["extensions"] == original.extensions
    assert claimed["job_id"] == str(original.job_id)
    deadline = success(
        go_probe(
            database,
            operation="heartbeat",
            id=claimed["job_id"],
            token=claimed["lease_token"],
            lease_seconds=120,
        )
    )
    assert datetime.fromisoformat(deadline) > datetime.fromisoformat(claimed["deadline"])
    success(
        go_probe(
            database,
            operation="finish",
            id=claimed["job_id"],
            token=claimed["lease_token"],
            result="synthetic-result",
            followups=[followup.model_dump(mode="json")],
        )
    )
    with database.connect() as conn:
        queue = JobQueue(conn)
        current = queue.claim("python")
        assert current.job_id == followup.job_id
        queue.finish(current.job_id, current.lease_token, result_ref="synthetic-followup-result")
        assert conn.info.transaction_status == TransactionStatus.IDLE


def test_go_producer_python_claim_go_retry_and_completion(database, go_probe):
    original = task(extensions={"nested": {"version": 1}})
    request = dict(operation="enqueue", job=original.model_dump(mode="json"), max_attempts=2)
    assert success(go_probe(database, **request)) == str(original.job_id)
    assert success(go_probe(database, **request)) == str(original.job_id)
    with database.connect() as conn:
        queue = JobQueue(conn)
        first = queue.claim("python")
        assert first.extensions == original.extensions
        success(
            go_probe(
                database,
                operation="fail",
                id=str(first.job_id),
                token=str(first.lease_token),
                kind="upstream_timeout",
                retryable=True,
                available_at=datetime.now(UTC).isoformat(),
            )
        )
        second = queue.claim("retry-worker")
        assert second.attempt_count == 2
        assert second.lease_token != first.lease_token
        stale = go_probe(
            database,
            operation="finish",
            id=str(first.job_id),
            token=str(first.lease_token),
            result="stale",
        )
        assert stale["error_code"] == "stale_lease"
        success(
            go_probe(
                database,
                operation="finish",
                id=str(second.job_id),
                token=str(second.lease_token),
                result="new",
            )
        )
        assert queue.claim("empty") is None


def test_go_completion_followup_conflict_rolls_back_everything(database, go_probe):
    original, existing, extra = task(), task(extensions={"tag": "original"}), task()
    with database.connect() as conn:
        queue = JobQueue(conn)
        queue.enqueue(original)
        claimed = queue.claim("go-finisher")
        queue.enqueue(existing)
        conflicting = existing.model_copy(update={"extensions": {"tag": "different"}})
        response = go_probe(
            database,
            operation="finish",
            id=str(claimed.job_id),
            token=str(claimed.lease_token),
            result="must-rollback",
            followups=[extra.model_dump(mode="json"), conflicting.model_dump(mode="json")],
        )
        assert response["error_code"] == "input_conflict"
        assert conn.execute(
            "SELECT status,result_ref FROM jobs WHERE id=%s", (original.job_id,)
        ).fetchone() == {"status": "running", "result_ref": None}
        assert conn.execute("SELECT count(*) AS n FROM jobs").fetchone()["n"] == 2
        queue.finish(claimed.job_id, claimed.lease_token, result_ref="valid", followups=[existing])


def test_expired_and_reclaimed_leases_cannot_be_renewed(database, go_probe):
    with database.connect() as conn:
        queue = JobQueue(conn)
        queue.enqueue(task())
        old = queue.claim("old", lease_seconds=120)
        assert queue.heartbeat(old.job_id, old.lease_token, lease_seconds=1) >= old.deadline
        with pytest.raises(psycopg.errors.InvalidParameterValue):
            queue.heartbeat(old.job_id, old.lease_token, lease_seconds=3601)
        conn.execute("UPDATE jobs SET lease_until=clock_timestamp()-interval '1 second'")
        with pytest.raises(StaleLeaseError):
            queue.heartbeat(old.job_id, old.lease_token)
        response = go_probe(
            database,
            operation="heartbeat",
            id=str(old.job_id),
            token=str(old.lease_token),
            lease_seconds=60,
        )
        assert response["error_code"] == "stale_lease"
        assert success(go_probe(database, operation="reap")) == 1
        current = queue.claim("new")
        with pytest.raises(StaleLeaseError):
            queue.heartbeat(old.job_id, old.lease_token)
        success(
            go_probe(
                database,
                operation="heartbeat",
                id=str(current.job_id),
                token=str(current.lease_token),
                lease_seconds=90,
            )
        )


def test_python_and_go_compete_for_jobs_without_duplicate_claims(database, go_probe):
    with database.connect() as conn:
        for _ in range(32):
            JobQueue(conn).enqueue(task())

    def claim(index):
        if index % 2:
            item = success(
                go_probe(database, operation="claim", worker=f"go-{index}", lease_seconds=60)
            )
            return item["job_id"] if item else None
        with database.connect() as conn:
            item = JobQueue(conn).claim(f"python-{index}")
            assert conn.info.transaction_status == TransactionStatus.IDLE
            return str(item.job_id) if item else None

    with ThreadPoolExecutor(max_workers=8) as pool:
        claimed = list(pool.map(claim, range(40)))
    ids = [item for item in claimed if item]
    assert len(ids) == len(set(ids)) == 32


def test_queue_rejects_unknown_types_and_metadata_conflicts(database, go_probe):
    original = task(extensions={"tag": "original"})
    with database.connect() as conn:
        queue = JobQueue(conn)
        queue.enqueue(original)
        with pytest.raises(InputConflictError):
            queue.enqueue(original.model_copy(update={"extensions": {"tag": "changed"}}))
        with pytest.raises(psycopg.errors.CheckViolation):
            conn.execute("UPDATE jobs SET job_type='unknown_future_type'")
        invalid = original.model_dump(mode="json")
        invalid["job_type"] = "unknown_future_type"
        response = go_probe(database, operation="enqueue", job=invalid, max_attempts=3)
        assert response["error_code"] == "other"
        assert conn.execute("SELECT count(*) AS n FROM jobs").fetchone()["n"] == 1


def test_go_and_python_artifacts_share_exact_bytes_and_paths(go_probe, tmp_path):
    content = b"synthetic evidence \x00\xff" * 1000
    with ArtifactStore(tmp_path) as store:
        artifact = store.put(io.BytesIO(content), max_bytes=len(content))
    response = success(
        go_probe(
            operation="artifact_read",
            root=str(tmp_path),
            digest=artifact.sha256,
            max_bytes=len(content),
        )
    )
    assert base64.b64decode(response) == content
    other = b"another synthetic evidence body"
    artifact_go = success(
        go_probe(
            operation="artifact_put",
            root=str(tmp_path),
            content=base64.b64encode(other).decode(),
            max_bytes=len(other),
        )
    )
    with ArtifactStore(tmp_path) as store:
        assert store.read(artifact_go["sha256"], max_bytes=len(other)) == other
        replay = store.put(io.BytesIO(other), max_bytes=len(other))
        assert replay.sha256 == artifact_go["sha256"]
        assert replay.byte_count == artifact_go["byte_count"]
    assert len(list(tmp_path.glob("sha256/*/*"))) == 2


def test_python_refuses_naive_failure_schedule(database):
    with database.connect() as conn, pytest.raises(ValueError, match="timezone"):
        JobQueue(conn).fail(
            UUID(int=1), UUID(int=2), kind="bad", retryable=True, available_at=datetime(2026, 1, 1)
        )


def test_blocked_heartbeat_checks_expiry_after_acquiring_lock(database):
    with database.connect() as owner, database.connect() as waiting:
        queue = JobQueue(owner)
        queue.enqueue(task())
        claimed = queue.claim("initial")
        pid = waiting.execute("SELECT pg_backend_pid() AS pid").fetchone()["pid"]
        with ThreadPoolExecutor(max_workers=1) as pool:
            with owner.transaction():
                owner.execute("SELECT id FROM jobs WHERE id=%s FOR UPDATE", (claimed.job_id,))
                future = pool.submit(
                    JobQueue(waiting).heartbeat, claimed.job_id, claimed.lease_token
                )
                deadline = time.monotonic() + 5
                while time.monotonic() < deadline:
                    blocked = owner.execute(
                        "SELECT wait_event_type='Lock' AS blocked "
                        "FROM pg_stat_activity WHERE pid=%s",
                        (pid,),
                    ).fetchone()["blocked"]
                    if blocked:
                        break
                    time.sleep(0.01)
                    owner.execute("SELECT pg_stat_clear_snapshot()")
                else:
                    pytest.fail("heartbeat did not reach the row lock")
                owner.execute("UPDATE jobs SET lease_until=clock_timestamp()-interval '1 second'")
            with pytest.raises(StaleLeaseError):
                future.result(timeout=5)
        assert waiting.info.transaction_status == TransactionStatus.IDLE


def test_additive_migration_upgrades_existing_jobs_without_rewriting_history(database, tmp_path):
    from psycopg import sql

    schema = "upgrade_" + uuid4().hex
    for path in sorted((ROOT / "db/migrations").glob("000[1-3]_*.sql")):
        (tmp_path / path.name).write_bytes(path.read_bytes())
    with database.connect() as conn:
        conn.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(schema)))
        try:
            conn.execute(sql.SQL("SET search_path TO {},public").format(sql.Identifier(schema)))
            assert len(migrate(conn, tmp_path)) == 3
            original = task()
            conn.execute(
                "INSERT INTO jobs(id,job_type,input_fingerprint,payload_ref) VALUES (%s,%s,%s,%s)",
                (
                    original.job_id,
                    original.job_type,
                    original.input_fingerprint,
                    original.payload_ref,
                ),
            )
            # Invoke the old composite-returning function before the additive DDL.
            assert conn.execute("SELECT * FROM bizdar_claim_job('before-upgrade',60)").fetchone()
            expected = [
                p.name
                for p in sorted((ROOT / "db/migrations").glob("*.sql"))
                if p.name > "0003_suppression_gate.sql"
            ]
            assert migrate(conn, ROOT / "db/migrations") == expected
            row = conn.execute("SELECT id,extensions FROM jobs").fetchone()
            assert row == {"id": original.job_id, "extensions": {}}
            assert (
                conn.execute("SELECT * FROM bizdar_claim_job('after-upgrade',60)").fetchone()
                is None
            )
            assert migrate(conn, ROOT / "db/migrations") == []
        finally:
            conn.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(schema)))


def test_python_go_budget_metadata_replay_and_settlement(database, go_probe):
    with database.connect() as conn:
        budget_id = conn.execute(
            "INSERT INTO resource_budgets"
            "(scope_key,window_start,window_end,max_requests,max_bytes) "
            "VALUES ('interop',clock_timestamp()-interval '1 hour',"
            "clock_timestamp()+interval '1 hour',10,1000) RETURNING id"
        ).fetchone()["id"]
        reservation = BudgetReservation(
            schema_version="1.0",
            reservation_id=uuid4(),
            budget_id=budget_id,
            request_allowance=3,
            byte_allowance=100,
            accounting="conservative",
            extensions={"fanout": 3, "trace": 9007199254740993},
        )
        ledger = BudgetLedger(conn)
        ledger.reserve(reservation)
        success(
            go_probe(
                database,
                operation="budget_reserve",
                reservation=reservation.model_dump(mode="json"),
            )
        )
        assert (
            conn.execute("SELECT extensions FROM budget_reservations").fetchone()["extensions"]
            == reservation.extensions
        )
        changed = reservation.model_copy(update={"extensions": {"fanout": 2}})
        assert (
            go_probe(
                database, operation="budget_reserve", reservation=changed.model_dump(mode="json")
            )["error_code"]
            == "other"
        )
        success(
            go_probe(
                database,
                operation="budget_settle",
                id=str(reservation.reservation_id),
                requests_used=2,
                bytes_used=80,
            )
        )
        ledger.settle(reservation.reservation_id, requests_used=2, bytes_used=80)
        assert conn.execute(
            "SELECT requests_committed,bytes_committed FROM resource_budgets"
        ).fetchone() == {"requests_committed": 2, "bytes_committed": 80}
        assert (
            go_probe(
                database,
                operation="budget_settle",
                id=str(reservation.reservation_id),
                requests_used=0,
                bytes_used=0,
            )["error_code"]
            == "other"
        )


def test_go_budget_reservation_can_be_settled_by_python(database, go_probe):
    with database.connect() as conn:
        budget_id = conn.execute(
            "INSERT INTO resource_budgets"
            "(scope_key,window_start,window_end,max_requests,max_bytes) "
            "VALUES ('go-first',clock_timestamp()-interval '1 hour',"
            "clock_timestamp()+interval '1 hour',10,1000) RETURNING id"
        ).fetchone()["id"]
        reservation = BudgetReservation(
            schema_version="1.0",
            reservation_id=uuid4(),
            budget_id=budget_id,
            request_allowance=10,
            byte_allowance=1000,
            accounting="exact",
        )
        success(
            go_probe(
                database,
                operation="budget_reserve",
                reservation=reservation.model_dump(mode="json"),
            )
        )
        ledger = BudgetLedger(conn)
        ledger.reserve(reservation)
        ledger.settle(reservation.reservation_id, requests_used=8, bytes_used=900)
        assert (
            conn.execute("SELECT state FROM budget_reservations").fetchone()["state"] == "settled"
        )


def test_shared_operations_reject_outer_transactions_instead_of_retaining_locks(database):
    with database.connect() as conn:
        queue, ledger = JobQueue(conn), BudgetLedger(conn)
        with conn.transaction():
            for operation in (
                lambda: queue.claim("must-not-retain-lease"),
                lambda: queue.enqueue(task()),
                lambda: queue.heartbeat(uuid4(), uuid4()),
                lambda: queue.finish(uuid4(), uuid4(), result_ref="synthetic"),
                lambda: queue.reap_expired(),
                lambda: ledger.settle(uuid4(), requests_used=0, bytes_used=0),
                lambda: eligible_business_ids(conn, []),
                lambda: migrate(conn, ROOT / "db/migrations"),
            ):
                with pytest.raises(ValueError, match="idle autocommit"):
                    operation()
        assert conn.info.transaction_status == TransactionStatus.IDLE
        assert conn.execute("SELECT count(*) AS n FROM jobs").fetchone()["n"] == 0
