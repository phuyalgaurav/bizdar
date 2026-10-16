"""Short transactional queue operations. External I/O belongs between these calls."""

from collections.abc import Sequence
from datetime import datetime
from uuid import UUID

import psycopg
from psycopg.types.json import Jsonb

from bizdar.contracts.jobs import ClaimedJob, JobEnvelope


class StaleLeaseError(RuntimeError):
    """A dead, expired, or superseded worker cannot publish a result."""


class InputConflictError(ValueError):
    """The same idempotency key was reused for different work."""


class JobQueue:
    def __init__(self, connection: psycopg.Connection):
        if not connection.autocommit:
            raise ValueError("queue operations require an autocommit connection")
        self.conn = connection

    def _enqueue(self, job: JobEnvelope, max_attempts: int) -> UUID:
        if job.attempt_count != 0:
            raise ValueError("attempt_count is assigned by the queue, not producers")
        row = self.conn.execute(
            """
            INSERT INTO jobs (id, schema_version, job_type, input_fingerprint, payload_ref,
                available_at, entity_id, mission_id, max_attempts)
            VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s)
            ON CONFLICT (job_type, input_fingerprint) DO UPDATE SET id = jobs.id
            WHERE jobs.payload_ref = EXCLUDED.payload_ref
              AND jobs.entity_id IS NOT DISTINCT FROM EXCLUDED.entity_id
              AND jobs.mission_id IS NOT DISTINCT FROM EXCLUDED.mission_id
              AND jobs.max_attempts = EXCLUDED.max_attempts
            RETURNING id
        """,
            (
                job.job_id,
                job.schema_version,
                job.job_type,
                job.input_fingerprint,
                job.payload_ref,
                job.available_at,
                job.entity_id,
                job.mission_id,
                max_attempts,
            ),
        ).fetchone()
        if row is None:
            raise InputConflictError("fingerprint reused with different job inputs")
        return row["id"]

    def enqueue(self, job: JobEnvelope, *, max_attempts: int = 3) -> UUID:
        with self.conn.transaction():
            return self._enqueue(job, max_attempts)

    def claim(
        self, worker_id: str, *, lease_seconds: int = 60, job_types: list[str] | None = None
    ) -> ClaimedJob | None:
        with self.conn.transaction():
            row = self.conn.execute(
                "SELECT * FROM bizdar_claim_job(%s,%s,%s)",
                (worker_id, lease_seconds, job_types),
            ).fetchone()
        if not row:
            return None
        return ClaimedJob(
            schema_version=row["schema_version"],
            job_id=row["id"],
            job_type=row["job_type"],
            input_fingerprint=row["input_fingerprint"],
            payload_ref=row["payload_ref"],
            available_at=row["available_at"],
            entity_id=row["entity_id"],
            mission_id=row["mission_id"],
            attempt_count=row["attempt_count"],
            lease_token=row["lease_token"],
            deadline=row["lease_until"],
            worker_id=row["worker_id"],
        )

    def finish(
        self,
        job_id: UUID,
        lease_token: UUID,
        *,
        result_ref: str,
        followups: Sequence[JobEnvelope] = (),
    ) -> None:
        with self.conn.transaction():
            row = self.conn.execute(
                """
                UPDATE jobs SET status = 'succeeded', result_ref = %s,
                    completed_at = clock_timestamp(), lease_token = NULL,
                    lease_until = NULL, worker_id = NULL
                WHERE id = %s AND status = 'running' AND lease_token = %s
                    AND lease_until > clock_timestamp() RETURNING id
            """,
                (result_ref, job_id, lease_token),
            ).fetchone()
            if row is None:
                raise StaleLeaseError("job lease is no longer current")
            for job in followups:
                self._enqueue(job, 3)

    def fail(
        self,
        job_id: UUID,
        lease_token: UUID,
        *,
        kind: str,
        retryable: bool,
        available_at: datetime,
    ) -> None:
        with self.conn.transaction():
            row = self.conn.execute(
                """
                UPDATE jobs SET status = CASE
                    WHEN %s AND attempt_count < max_attempts THEN 'pending' ELSE 'dead' END,
                    available_at = %s, last_error = %s, lease_token = NULL,
                    lease_until = NULL, worker_id = NULL
                WHERE id = %s AND status = 'running' AND lease_token = %s
                    AND lease_until > clock_timestamp() RETURNING id
            """,
                (
                    retryable,
                    available_at,
                    Jsonb({"kind": kind, "retryable": retryable}),
                    job_id,
                    lease_token,
                ),
            ).fetchone()
            if row is None:
                raise StaleLeaseError("job lease is no longer current")

    def reap_expired(self) -> int:
        with self.conn.transaction():
            return self.conn.execute("SELECT bizdar_reap_jobs() AS count").fetchone()["count"]
