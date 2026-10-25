"""Evidence provenance, literal spans and explicit context/freshness coverage."""

import hashlib
import json
from datetime import datetime, timedelta
from typing import Annotated, Literal
from urllib.parse import urlsplit
from uuid import NAMESPACE_URL, UUID, uuid5

from pydantic import Field, HttpUrl, model_validator

from bizdar.contracts.acquisition import BusinessEvidence, EvidenceArtifact
from bizdar.contracts.common import Record, Sha256, Timestamp

LEGACY_EXTRACTOR_VERSION = "normalized-text-v1"
EXTRACTOR_VERSION = "normalized-text-v2"
SUPPORTED_EXTRACTORS = {LEGACY_EXTRACTOR_VERSION, EXTRACTOR_VERSION}
PACKET_VERSION = "evidence-packet-v3"
SUPPORTED_PACKET_VERSIONS = {PACKET_VERSION, "evidence-packet-v4"}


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
        if self.extractor_version not in SUPPORTED_EXTRACTORS:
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


class RepeatedSpan(Record):
    """Another capture containing the canonical observation's exact normalized quote."""

    observation_id: UUID
    artifact_id: UUID
    text_sha256: Sha256
    start: Annotated[int, Field(ge=0)]
    end: Annotated[int, Field(gt=0)]


class EvidencePacket(Record):
    business_id: UUID
    canonical_name: str
    language: str
    identity_state: Literal["unresolved", "verified", "contradicted", "business_verified"]
    cutoff_at: Timestamp
    observations: Annotated[list[Observation], Field(max_length=8)]
    missing_fields: list[str]
    coverage_complete: bool
    policy_version: str = PACKET_VERSION
    max_age_days: Annotated[int, Field(ge=1, le=365)] = 30
    # Omit absent additive fields to preserve the exact serialized v1/v2 hash inputs.
    official_url: HttpUrl | None = Field(default=None, exclude_if=lambda value: value is None)
    identity_valid_until: Timestamp | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    captures: list[EvidenceArtifact] = Field(
        default_factory=list, max_length=8, exclude_if=lambda value: not value
    )
    repeated_spans: list[RepeatedSpan] = Field(
        default_factory=list, max_length=56, exclude_if=lambda value: not value
    )
    # Missing entries mean v1, preserving previously saved packet hashes and replay.
    text_extractors: dict[UUID, Literal["normalized-text-v1", "normalized-text-v2"]] = Field(
        default_factory=dict, max_length=8, exclude_if=lambda value: not value
    )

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
        if self.policy_version in {"evidence-packet-v1", "evidence-packet-v2"}:
            if self.identity_state == "business_verified" or self.identity_valid_until is not None:
                raise ValueError("registered-business identity requires capture provenance")
            if self.official_url or self.captures or self.repeated_spans or self.text_extractors:
                raise ValueError("legacy packet cannot contain v3 provenance fields")
            return self
        if self.policy_version not in SUPPORTED_PACKET_VERSIONS:
            raise ValueError("unsupported evidence packet policy")
        captures = {item.artifact_id: item for item in self.captures}
        if not captures or len(captures) != len(self.captures):
            raise ValueError("packet requires a unique capture manifest")
        if not set(self.text_extractors) <= set(captures):
            raise ValueError("text extractor references an unknown capture")
        if any(item.captured_at > self.cutoff_at for item in self.captures):
            raise ValueError("capture manifest contains future evidence")
        if self.coverage_complete and any(
            item.captured_at < self.cutoff_at - timedelta(days=self.max_age_days)
            for item in self.captures
        ):
            raise ValueError("complete packet contains stale capture evidence")
        if (self.identity_state == "verified") != (self.official_url is not None):
            raise ValueError("packet official URL disagrees with identity state")
        if self.identity_state == "business_verified":
            if (
                self.identity_valid_until is None
                or not self.cutoff_at
                < self.identity_valid_until
                <= self.cutoff_at + timedelta(days=1)
            ):
                raise ValueError("registered-business proof requires its original bounded expiry")
        elif self.identity_valid_until is not None:
            raise ValueError("website identity cannot carry registered-business proof expiry")
        if len({item.quote for item in self.observations}) != len(self.observations):
            raise ValueError("v3 packet contains repeated canonical quotes")
        official = str(self.official_url) if self.official_url else None
        text_hashes = {}
        for observation in self.observations:
            capture = captures.get(observation.artifact_id)
            if (
                capture is None
                or observation.artifact_sha256 != capture.sha256
                or observation.source_url != str(capture.source_url)
                or observation.captured_at != capture.captured_at
                or observation.first_party != _first_party(str(capture.source_url), official)
            ):
                raise ValueError("observation differs from capture manifest/ownership")
            previous = text_hashes.setdefault(observation.artifact_id, observation.text_sha256)
            if previous != observation.text_sha256:
                raise ValueError("conflicting normalized-text hashes for capture")
        observations = {item.observation_id: item for item in self.observations}
        seen = set()
        for repeat in self.repeated_spans:
            canonical = observations.get(repeat.observation_id)
            key = (repeat.observation_id, repeat.artifact_id)
            if (
                canonical is None
                or repeat.artifact_id not in captures
                or key in seen
                or repeat.artifact_id == canonical.artifact_id
                or repeat.end - repeat.start != len(canonical.quote)
            ):
                raise ValueError("invalid repeated-span provenance")
            seen.add(key)
            previous = text_hashes.setdefault(repeat.artifact_id, repeat.text_sha256)
            if previous != repeat.text_sha256:
                raise ValueError("conflicting normalized-text hashes for repeated capture")
        return self

    def fingerprint(self) -> str:
        return content_hash(self.model_dump(mode="json"))


def _first_party(url: str, official: str | None) -> bool:
    if not official:
        return False
    host = (urlsplit(url).hostname or "").removeprefix("www.").rstrip(".")
    owned = (urlsplit(official).hostname or "").removeprefix("www.").rstrip(".")
    return bool(owned) and (host == owned or host.endswith("." + owned))


def _source_spans(text: str, version: str):
    if version == "evidence-packet-v4":
        # Retain every source character while sharing the small observation
        # budget across adjacent short lines. Prefer a nearby whitespace edge.
        start = 0
        while start < len(text):
            end = min(start + 400, len(text))
            if end < len(text):
                boundary = max(
                    text.rfind("\n", start + 320, end), text.rfind(" ", start + 320, end)
                )
                if boundary >= 0:
                    end = boundary + 1
            quote = text[start:end]
            if quote.strip():
                yield start, quote
            start = end
        return
    offset = 0
    for line in text.splitlines(keepends=True):
        stripped = line.strip()
        if stripped:
            first = offset + line.index(stripped)
            for relative in range(0, len(stripped), 400):
                yield first + relative, stripped[relative : relative + 400]
        offset += len(line)


def build_packet(
    business: BusinessEvidence,
    documents: list[TextDocument],
    *,
    language: str,
    cutoff_at: datetime,
    max_age_days: int = 30,
    max_chars: int = 2400,
    packet_version: Literal["evidence-packet-v3", "evidence-packet-v4"] = PACKET_VERSION,
) -> EvidencePacket:
    from bizdar.contracts.registry import validate_message

    business = validate_message("acquisition/business-evidence", business.model_dump(mode="json"))
    if cutoff_at.tzinfo is None or cutoff_at.utcoffset() is None:
        raise ValueError("cutoff requires a timezone")
    if not 1 <= max_age_days <= 365 or not 400 <= max_chars <= 3000:
        raise ValueError("invalid packet freshness/context bounds")
    if packet_version not in SUPPORTED_PACKET_VERSIONS:
        raise ValueError("unsupported packet packing policy")
    known = {item.artifact_id: item for item in business.artifacts}
    if len(business.artifacts) > 8:
        raise ValueError("packet handoff supports at most eight captures")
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
    complete, used, seen, repeated, repeat_keys = True, 0, {}, [], set()
    for document in validated:
        artifact = document.artifact
        if artifact.captured_at < cutoff_at - timedelta(days=max_age_days):
            missing.add("stale_evidence")
            complete = False
            continue
        if document.truncated:
            missing.add("truncated_document")
            complete = False
        for start_at, quote in _source_spans(document.text, packet_version):
            canonical = seen.get(quote)
            if canonical is not None:
                key = (canonical.observation_id, artifact.artifact_id)
                if artifact.artifact_id != canonical.artifact_id and key not in repeat_keys:
                    repeat_keys.add(key)
                    repeated.append(
                        RepeatedSpan(
                            observation_id=canonical.observation_id,
                            artifact_id=artifact.artifact_id,
                            text_sha256=document.text_sha256,
                            start=start_at,
                            end=start_at + len(quote),
                        )
                    )
                continue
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
                        f"{document.text_sha256}:{start_at}:{document.extractor_version}:{packet_version}"
                        if packet_version == "evidence-packet-v4"
                        else f"{business.business_id}:{artifact.sha256}:{document.text_sha256}:"
                        f"{start_at}:{document.extractor_version}",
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
                    first_party=_first_party(str(artifact.source_url), official),
                )
            )
            seen[quote] = observations[-1]
            used += len(quote)
    if not observations:
        missing.add("no_current_text_evidence")
    if set(known) != processed:
        missing.add("unprocessed_artifacts")
        complete = False
    packet = EvidencePacket(
        business_id=business.business_id,
        policy_version=packet_version,
        canonical_name=business.canonical_name,
        language=language,
        identity_state=business.identity_state,
        cutoff_at=cutoff_at,
        observations=observations,
        missing_fields=sorted(missing),
        coverage_complete=complete,
        max_age_days=max_age_days,
        official_url=business.official_url,
        identity_valid_until=(
            business.extensions.get("bizdar.identity_valid_until")
            if business.identity_state == "business_verified"
            else None
        ),
        captures=sorted(business.artifacts, key=lambda artifact: str(artifact.artifact_id)),
        repeated_spans=sorted(
            repeated, key=lambda span: (str(span.observation_id), str(span.artifact_id))
        ),
        text_extractors={
            doc.artifact.artifact_id: doc.extractor_version
            for doc in validated
            if doc.extractor_version != LEGACY_EXTRACTOR_VERSION
        },
    )
    validate_packet_spans(packet, validated)
    return packet


def validate_packet_spans(packet: EvidencePacket, documents: list[TextDocument]) -> None:
    """Replay spans and complete coverage against documents derived from verified raw bytes."""
    packet = EvidencePacket.model_validate(packet.model_dump(mode="json"))
    if packet.policy_version not in SUPPORTED_PACKET_VERSIONS:
        raise ValueError("span replay requires a v3 capture manifest")
    captures = {item.artifact_id: item for item in packet.captures}
    supplied = {}
    for item in documents:
        document = TextDocument.model_validate(item.model_dump(mode="json"))
        if (
            document.business_id != packet.business_id
            or captures.get(document.artifact.artifact_id) != document.artifact
            or document.artifact.artifact_id in supplied
        ):
            raise ValueError("replay document differs from packet capture manifest")
        if document.extractor_version != packet.text_extractors.get(
            document.artifact.artifact_id, LEGACY_EXTRACTOR_VERSION
        ):
            raise ValueError("replay text extractor differs from packet capture revision")
        supplied[document.artifact.artifact_id] = document
    if packet.coverage_complete and set(captures) != set(supplied):
        raise ValueError("complete packet replay requires every capture document")
    represented = {artifact_id: set() for artifact_id in supplied}
    for observation in packet.observations:
        spans = [
            (observation.artifact_id, observation.text_sha256, observation.start, observation.end)
        ]
        spans += [
            (span.artifact_id, span.text_sha256, span.start, span.end)
            for span in packet.repeated_spans
            if span.observation_id == observation.observation_id
        ]
        for artifact_id, text_hash, start, end in spans:
            document = supplied.get(artifact_id)
            if (
                document is None
                or document.text_sha256 != text_hash
                or document.text[start:end] != observation.quote
            ):
                raise ValueError("cited span differs from normalized source text")
            represented[artifact_id].add(observation.quote)
    if packet.coverage_complete:
        for artifact_id, document in supplied.items():
            expected = {quote for _, quote in _source_spans(document.text, packet.policy_version)}
            if document.truncated or represented[artifact_id] != expected:
                raise ValueError("complete coverage differs from normalized source content")
