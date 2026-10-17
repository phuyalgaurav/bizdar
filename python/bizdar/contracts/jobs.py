"""Queue wire format. Claim/completion state is authoritative in PostgreSQL."""

from typing import Annotated, Literal
from uuid import UUID

from pydantic import Field

from bizdar.contracts.common import Message, PayloadRef, Sha256, Timestamp

JobType = Literal[
    "catalog_search",
    "web_search",
    "metadata_validate",
    "distribution_preview",
    "mapping_validate",
    "ingest",
    "identity_resolve",
    "evidence_capture",
    "evidence_extract",
    "score",
    "rank_refresh",
]


class JobEnvelope(Message):
    job_id: UUID
    job_type: JobType
    input_fingerprint: Sha256
    payload_ref: PayloadRef
    available_at: Timestamp
    entity_id: UUID | None = None
    mission_id: UUID | None = None
    attempt_count: Annotated[int, Field(ge=0)] = 0


class ClaimedJob(JobEnvelope):
    lease_token: UUID
    deadline: Timestamp
    worker_id: Annotated[str, Field(min_length=1, max_length=100)]
    reservation_id: UUID | None = None


class BudgetReservation(Message):
    reservation_id: UUID
    budget_id: UUID
    job_id: UUID | None = None
    request_allowance: Annotated[int, Field(ge=0)]
    byte_allowance: Annotated[int, Field(ge=0)]
    accounting: Literal["exact", "conservative"]
