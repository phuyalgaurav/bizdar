"""Short transactional queue operations. External I/O belongs between these calls."""

from collections.abc import Sequence
from datetime import datetime
from typing import NoReturn
from uuid import UUID

import psycopg
from psycopg.types.json import Jsonb

from bizdar.contracts.jobs import ClaimedJob, JobEnvelope
from bizdar.contracts.registry import validate_message
from bizdar.platform.database import require_idle


class StaleLeaseError(RuntimeError):
    """A dead, expired, or superseded worker cannot publish a result."""


class InputConflictError(ValueError):
    """The same idempotency key was reused for different work."""


def _translate(error: psycopg.DatabaseError) -> NoReturn:
    if error.sqlstate == "BZ001":
        raise InputConflictError("fingerprint reused with different job inputs") from error
    if error.sqlstate == "BZ002":
        raise StaleLeaseError("job lease is no longer current") from error
    raise error


class JobQueue:
    def __init__(self, connection: psycopg.Connection):
        require_idle(connection)
        self.conn = connection

    def _enqueue(self, job: JobEnvelope, max_attempts: int) -> UUID:
        job = validate_message("jobs/job-envelope", job.model_dump(mode="json"))
        if job.attempt_count != 0:
            raise ValueError("attempt_count is assigned by the queue, not producers")
        row = self.conn.execute(
            "SELECT bizdar_enqueue_job(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) AS id",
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
                Jsonb(job.extensions),
            ),
        ).fetchone()
        return row["id"]

    def enqueue(self, job: JobEnvelope, *, max_attempts: int = 3) -> UUID:
        require_idle(self.conn)
        try:
            with self.conn.transaction():
                return self._enqueue(job, max_attempts)
        except psycopg.DatabaseError as error:
            _translate(error)

    def claim(
        self, worker_id: str, *, lease_seconds: int = 60, job_types: list[str] | None = None
    ) -> ClaimedJob | None:
        require_idle(self.conn)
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
            extensions=row["extensions"],
        )

    def heartbeat(self, job_id: UUID, lease_token: UUID, *, lease_seconds: int = 60) -> datetime:
        require_idle(self.conn)
        try:
            with self.conn.transaction():
                return self.conn.execute(
                    "SELECT bizdar_heartbeat_job(%s,%s,%s) AS deadline",
                    (job_id, lease_token, lease_seconds),
                ).fetchone()["deadline"]
        except psycopg.DatabaseError as error:
            _translate(error)

    def finish(
        self,
        job_id: UUID,
        lease_token: UUID,
        *,
        result_ref: str,
        followups: Sequence[JobEnvelope] = (),
    ) -> None:
        require_idle(self.conn)
        try:
            with self.conn.transaction():
                self.conn.execute(
                    "SELECT bizdar_finish_job(%s,%s,%s)", (job_id, lease_token, result_ref)
                )
                for job in sorted(
                    followups, key=lambda item: (item.job_type, item.input_fingerprint)
                ):
                    self._enqueue(job, 3)
        except psycopg.DatabaseError as error:
            _translate(error)

    def fail(
        self,
        job_id: UUID,
        lease_token: UUID,
        *,
        kind: str,
        retryable: bool,
        available_at: datetime,
    ) -> None:
        require_idle(self.conn)
        if available_at.tzinfo is None or available_at.utcoffset() is None:
            raise ValueError("failure schedule must include a timezone")
        try:
            with self.conn.transaction():
                self.conn.execute(
                    "SELECT bizdar_fail_job(%s,%s,%s,%s,%s)",
                    (job_id, lease_token, kind, retryable, available_at),
                )
        except psycopg.DatabaseError as error:
            _translate(error)

    def reap_expired(self) -> int:
        require_idle(self.conn)
        with self.conn.transaction():
            return self.conn.execute("SELECT bizdar_reap_jobs() AS count").fetchone()["count"]
