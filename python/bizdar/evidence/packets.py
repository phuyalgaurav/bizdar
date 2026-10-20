"""Evidence provenance, literal spans and explicit context/freshness coverage."""

import hashlib
import json
from datetime import datetime, timedelta
from typing import Annotated, Literal
from urllib.parse import urlsplit
from uuid import NAMESPACE_URL, UUID, uuid5

from pydantic import Field, model_validator

from bizdar.contracts.acquisition import BusinessEvidence, EvidenceArtifact
from bizdar.contracts.common import Record, Sha256, Timestamp

EXTRACTOR_VERSION = "normalized-text-v1"


def content_hash(value: dict) -> str:
    return hashlib.sha256(
        json.dumps(
            value, sort_keys=True, ensure_ascii=False, separators=(",", ":"), allow_nan=False
        ).encode("utf-8")
    ).hexdigest()


class TextDocument(Record):
    business_id: UUID
    artifact: EvidenceArtifact
    text: Annotated[str, Field(max_length=100000)]
    text_sha256: Sha256
    extractor_version: str = EXTRACTOR_VERSION
    truncated: bool = False

    @model_validator(mode="after")
    def verify_text(self):
        if self.extractor_version != EXTRACTOR_VERSION:
            raise ValueError("unsupported text extractor version")
        if hashlib.sha256(self.text.encode()).hexdigest() != self.text_sha256:
            raise ValueError("normalized text checksum mismatch")
        return self


class Observation(Record):
    observation_id: UUID
    business_id: UUID
    artifact_id: UUID
    artifact_sha256: Sha256
    text_sha256: Sha256
    quote: Annotated[str, Field(min_length=1, max_length=400)]
    start: Annotated[int, Field(ge=0)]
    end: Annotated[int, Field(gt=0)]
    captured_at: Timestamp
    source_url: str
    first_party: bool

    @model_validator(mode="after")
    def literal_span(self):
        if self.end - self.start != len(self.quote):
            raise ValueError("observation span length mismatch")
        return self


class EvidencePacket(Record):
    business_id: UUID
    canonical_name: str
    language: str
    identity_state: Literal["unresolved", "verified", "contradicted"]
    cutoff_at: Timestamp
    observations: Annotated[list[Observation], Field(max_length=8)]
    missing_fields: list[str]
    coverage_complete: bool
    policy_version: str = "evidence-packet-v2"
    max_age_days: Annotated[int, Field(ge=1, le=365)] = 30

    @model_validator(mode="after")
    def verify_observations(self):
        ids = [o.observation_id for o in self.observations]
        if len(ids) != len(set(ids)):
            raise ValueError("duplicate observation IDs")
        if any(
            o.business_id != self.business_id or o.captured_at > self.cutoff_at
            for o in self.observations
        ):
            raise ValueError("observation identity/cutoff mismatch")
        return self

    def fingerprint(self) -> str:
        return content_hash(self.model_dump(mode="json"))


def _first_party(url: str, official: str | None) -> bool:
    if not official:
        return False
    host = (urlsplit(url).hostname or "").removeprefix("www.").rstrip(".")
    owned = (urlsplit(official).hostname or "").removeprefix("www.").rstrip(".")
    return bool(owned) and (host == owned or host.endswith("." + owned))


def build_packet(
    business: BusinessEvidence,
    documents: list[TextDocument],
    *,
    language: str,
    cutoff_at: datetime,
    max_age_days: int = 30,
    max_chars: int = 2400,
) -> EvidencePacket:
    from bizdar.contracts.registry import validate_message

    business = validate_message("acquisition/business-evidence", business.model_dump(mode="json"))
    if cutoff_at.tzinfo is None or cutoff_at.utcoffset() is None:
        raise ValueError("cutoff requires a timezone")
    if not 1 <= max_age_days <= 365 or not 400 <= max_chars <= 3000:
        raise ValueError("invalid packet freshness/context bounds")
    known = {item.artifact_id: item for item in business.artifacts}
    if len(known) != len(business.artifacts):
        raise ValueError("duplicate artifact IDs")
    validated, processed, extractions = [], set(), {}
    for supplied in documents:
        document = TextDocument.model_validate(supplied.model_dump(mode="json"))
        artifact = document.artifact
        if (
            document.business_id != business.business_id
            or known.get(artifact.artifact_id) != artifact
        ):
            raise ValueError("document does not belong to supplied business/capture")
        if artifact.captured_at > cutoff_at:
            raise ValueError("future capture cannot enter a feature snapshot")
        if artifact.artifact_id in processed:
            raise ValueError("duplicate document for capture")
        processed.add(artifact.artifact_id)
        previous = extractions.setdefault(artifact.sha256, document.text_sha256)
        if previous != document.text_sha256:
            raise ValueError("conflicting extraction for identical capture bytes")
        validated.append(document)

    # Resolve duplicated bytes before context selection using a canonical order.
    # Owned sources take attribution priority, then newest capture and stable IDs.
    official = str(business.official_url) if business.official_url else None
    validated.sort(
        key=lambda doc: (
            not _first_party(str(doc.artifact.source_url), official),
            -doc.artifact.captured_at.timestamp(),
            str(doc.artifact.source_url),
            str(doc.artifact.artifact_id),
        )
    )
    observations, missing = [], set(business.missing_fields)
    complete, used, seen = True, 0, set()
    for document in validated:
        artifact = document.artifact
        if artifact.captured_at < cutoff_at - timedelta(days=max_age_days):
            missing.add("stale_evidence")
            complete = False
            continue
        if document.truncated:
            missing.add("truncated_document")
            complete = False
        offset = 0
        for line in document.text.splitlines(keepends=True):
            stripped = line.strip()
            if not stripped:
                offset += len(line)
                continue
            start = offset + line.index(stripped)
            # Exact normalized-text offsets, never claimed to be original HTML byte offsets.
            for relative in range(0, len(stripped), 400):
                quote = stripped[relative : relative + 400]
                start_at = start + relative
                signature = (artifact.sha256, document.text_sha256, start_at, quote)
                if signature in seen:
                    continue
                seen.add(signature)
                if len(observations) >= 8 or used + len(quote) > max_chars:
                    missing.add("packet_context_limit")
                    complete = False
                    continue
                assert document.text[start_at : start_at + len(quote)] == quote
                observations.append(
                    Observation(
                        observation_id=uuid5(
                            NAMESPACE_URL,
                            f"{business.business_id}:{artifact.sha256}:"
                            f"{document.text_sha256}:{start_at}:{EXTRACTOR_VERSION}",
                        ),
                        business_id=business.business_id,
                        artifact_id=artifact.artifact_id,
                        artifact_sha256=artifact.sha256,
                        text_sha256=document.text_sha256,
                        quote=quote,
                        start=start_at,
                        end=start_at + len(quote),
                        captured_at=artifact.captured_at,
                        source_url=str(artifact.source_url),
                        first_party=_first_party(
                            str(artifact.source_url),
                            str(business.official_url) if business.official_url else None,
                        ),
                    )
                )
                used += len(quote)
            offset += len(line)
    if not observations:
        missing.add("no_current_text_evidence")
    if set(known) != processed:
        missing.add("unprocessed_artifacts")
        complete = False
    return EvidencePacket(
        business_id=business.business_id,
        canonical_name=business.canonical_name,
        language=language,
        identity_state=business.identity_state,
        cutoff_at=cutoff_at,
        observations=observations,
        missing_fields=sorted(missing),
        coverage_complete=complete,
        max_age_days=max_age_days,
    )
