"""Acquisition handoffs (domain steward A)."""

from typing import Annotated, Literal
from uuid import UUID

from pydantic import Field, HttpUrl

from bizdar.contracts.common import ArtifactPath, Country, Message, Record, Sha256, Timestamp


class SourceCandidate(Message):
    candidate_id: UUID
    mission_id: UUID
    publisher: Annotated[str, Field(min_length=1, max_length=300)]
    title: Annotated[str, Field(min_length=1, max_length=500)]
    catalog_url: HttpUrl
    landing_url: HttpUrl
    distribution_url: HttpUrl | None = None
    countries: list[Country]
    granularity: Literal["business_entities", "aggregate_statistics", "other_entities", "unknown"]
    discovered_at: Timestamp
    metadata_hash: Sha256
    policy_status: Literal["unknown", "allowed", "denied"]
    # Only the versioned policy engine can produce this; model confidence grants no rights.
    policy_rule: str | None = None
    license_evidence_ref: str | None = None


class EvidenceArtifact(Record):
    artifact_id: UUID
    sha256: Sha256
    path: ArtifactPath
    source_url: HttpUrl
    captured_at: Timestamp
    mime_type: Annotated[str, Field(min_length=1, max_length=100)]
    byte_count: Annotated[int, Field(ge=0)]


class BusinessEvidence(Message):
    business_id: UUID
    location_id: UUID | None = None
    canonical_name: Annotated[str, Field(min_length=1, max_length=500)]
    country: Country
    identity_state: Literal["unresolved", "verified", "contradicted", "business_verified"]
    official_url: HttpUrl | None = None
    identity_evidence_refs: list[UUID]
    artifacts: Annotated[list[EvidenceArtifact], Field(min_length=1)]
    missing_fields: list[str]
