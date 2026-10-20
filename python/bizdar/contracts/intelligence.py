"""Model and ranking handoffs (domain steward B); no model is loaded here."""

from typing import Annotated, Literal
from uuid import UUID

from pydantic import Field

from bizdar.contracts.acquisition import BusinessEvidence
from bizdar.contracts.common import Message, Record, Revision, Sha256, Timestamp

TargetField = Literal[
    "name",
    "external_id",
    "country",
    "region",
    "city",
    "address",
    "postal_code",
    "latitude",
    "longitude",
    "website",
    "business_phone",
    "category",
    "event_date",
    "unknown",
]

ServiceKind = Literal["website_creation", "website_repair", "local_search", "digital_marketing"]


class ScoreJobInput(Message):
    """A's immutable score payload; current source admission is rechecked by the worker."""

    business: BusinessEvidence
    source_id: UUID
    opportunity_id: UUID
    service: ServiceKind
    language: Annotated[str, Field(min_length=2, max_length=20)]
    cutoff_at: Timestamp


class ColumnCandidate(Record):
    source_column: str
    declared_type: str
    description: str | None = None
    units: str | None = None
    sample_values: Annotated[list[str], Field(max_length=20)]
    candidate_fields: Annotated[list[TargetField], Field(min_length=1)]


class SchemaDecisionRequest(Message):
    request_id: UUID
    source_schema_hash: Sha256
    language: str
    columns: Annotated[list[ColumnCandidate], Field(min_length=1, max_length=100)]


class FieldDecision(Record):
    source_column: str
    selected_field: TargetField
    evidence_refs: list[str]


class SchemaDecisionResult(Message):
    request_id: UUID
    source_schema_hash: Sha256
    model_id: Literal["IFM/K2-Type-0.9B"]
    model_revision: Revision
    outcome: Literal["supported", "insufficient_evidence", "unsupported_language", "error"]
    fields: list[FieldDecision]


class ServicePrediction(Message):
    prediction_id: UUID
    business_id: UUID
    opportunity_id: UUID
    service: Annotated[str, Field(min_length=1, max_length=100)]
    feature_hash: Sha256
    model_id: Literal["IFM/K2-Type-0.9B"]
    model_revision: Revision
    created_at: Timestamp
    maturity: Literal["provisional", "validated_need", "validated_sales"]
    severity: Annotated[int, Field(ge=0, le=4)] | None
    evidence_refs: list[UUID]
    missing_fields: list[str]
    # Calibrated outcomes require actual applicable outcome data; raw confidence is separate.
    p_paid_90: Annotated[float, Field(ge=0, le=1)] | None
    calibration_revision: str | None = None


class RankEntry(Record):
    business_id: UUID
    opportunity_id: UUID
    prediction_id: UUID
    rank_position: Annotated[int, Field(ge=1)]
    sort_reasons: Annotated[list[str], Field(min_length=1)]


class RankSnapshot(Message):
    run_id: UUID
    campaign_id: UUID
    cutoff_at: Timestamp
    input_hash: Sha256
    model_revision: Revision
    mode: Literal["need", "sales"]
    maturity: Literal["provisional", "validated"]
    entries: list[RankEntry]
