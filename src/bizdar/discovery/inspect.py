"""Recheck source rights/provenance and inspect captured distribution previews.

The producer is bizdar-crawl's preview mode. Saved local manifests are provenance,
not publisher authentication. This consumer independently verifies artifacts,
metadata pointers, current source-rule scope, and hop/format consistency before
creating reviewable staged sample records. It performs no network or DB writes.
"""

import hashlib
from datetime import UTC, datetime
from typing import Literal
from urllib.parse import quote_plus, urljoin, urlsplit, urlunsplit
from uuid import NAMESPACE_URL, UUID, uuid5

from pydantic import Field, model_validator

from bizdar.contracts.acquisition import SourceCandidate
from bizdar.contracts.common import Record, Sha256, Timestamp
from bizdar.contracts.registry import validate_message
from bizdar.discovery.preview import digest, preview_artifact, strict_json
from bizdar.discovery.rdf import Graph
from bizdar.mapping.recipes import apply_mapping, propose_mapping
from bizdar.platform.artifacts import Artifact, ArtifactStore


class SourceRule(Record):
    id: str
    catalog_origin: str
    publisher: str
    license_ids: list[str]
    distribution_origins: list[str]
    distribution_urls: list[str] = Field(
        default_factory=list, max_length=100, exclude_if=lambda value: not value
    )
    policy_evidence_url: str
    valid_until: Timestamp
    attribution_notice: str
    legacy_text_encoding: Literal["cp1252"] | None = None

    @model_validator(mode="after")
    def scoped_urls(self):
        for value in self.distribution_urls:
            parts = urlsplit(value)
            if (
                origin(value) not in self.distribution_origins
                or parts.username is not None
                or parts.password is not None
                or parts.fragment
            ):
                raise ValueError("source distribution URL outside approved origins")
        return self


class SourcePolicy(Record):
    version: Literal["source-preview-policy-v1"]
    rules: list[SourceRule] = Field(max_length=100)


class Approval(Record):
    rule: str
    evidence_ref: str
    origins: list[str]
    valid_until: Timestamp
    format: Literal["csv", "json", "jsonl", "geojson", "xlsx"]


class Admission(Record):
    status: Literal["preview_allowed", "rejected", "deferred", "quarantined"]
    reasons: list[str]
    format: str | None = None
    candidate: SourceCandidate
    approval: Approval | None = None


class Hop(Record):
    url: str
    status: int
    reservation_id: UUID
    body_bytes: int = Field(ge=0, le=(8 << 20) + 1)
    policy_rule: str


class ArtifactRecord(Record):
    sha256: Sha256 | Literal[""]
    byte_count: int = Field(ge=0, le=8 << 20)


class Capture(Record):
    requested_url: str
    source_url: str
    captured_at: Timestamp
    mime_type: str
    artifact: ArtifactRecord
    hops: list[Hop] | None = Field(default=None, max_length=4)


class PreviewResult(Record):
    admission: Admission
    capture: Capture | None = None
    status: Literal[
        "preview_allowed",
        "rejected",
        "deferred",
        "quarantined",
        "captured",
        "fetch_failed",
        "pending",
    ]
    error: str | None = None


class PreviewRun(Record):
    version: Literal["distribution-preview-run-v1"]
    catalog_run_sha256: Sha256
    policy_sha256: Sha256
    catalog_parser_version: Literal[
        "catalog-parser-v1",
        "catalog-parser-v2",
        "catalog-parser-v3",
        "catalog-parser-v4",
        "catalog-parser-v5",
    ]
    mission_id: UUID
    evaluated_at: Timestamp
    results: list[PreviewResult] = Field(max_length=1000)
    stop_reason: str


def origin(raw: str) -> str:
    url = urlsplit(raw)
    return url.scheme + "://" + url.netloc


def _resolved(base: str, ref: str) -> str:
    url = urlsplit(urljoin(base, ref))
    return urlunsplit((url.scheme, url.netloc, url.path, url.query, ""))


def _object(value) -> dict:
    if not isinstance(value, dict):
        raise ValueError("malformed_metadata_object")
    return value


def _objects(value) -> list[dict]:
    if not isinstance(value, list) or any(not isinstance(v, dict) for v in value):
        raise ValueError("malformed_metadata_array")
    return value


def _metadata_license(candidate: SourceCandidate, store: ArtifactStore) -> str:
    ext = candidate.extensions
    if ext.get("acquisition.family") not in {
        "ckan",
        "stac",
        "dcat-us",
        "dcat-rdf",
        "york-business-v1",
        "brampton-business-v1",
        "strathcona-business-v1",
    }:
        raise ValueError("unsupported_metadata_provenance_family")
    metadata = store.read(candidate.metadata_hash, max_bytes=8 << 20)
    dataset_id, metadata_url = (
        ext.get("acquisition.dataset_id"),
        ext.get("acquisition.metadata_url"),
    )
    if not isinstance(dataset_id, str) or not isinstance(metadata_url, str):
        raise ValueError("missing_metadata_lineage")
    if origin(metadata_url) != origin(str(candidate.catalog_url)):
        raise ValueError("metadata_origin_mismatch")
    family = ext.get("acquisition.family")
    if family == "dcat-rdf":
        return Graph(metadata, metadata_url).license_for(candidate)
    raw = strict_json(metadata.decode("utf-8-sig"))
    if not isinstance(raw, dict):
        raise ValueError("malformed_metadata_object")
    if family == "strathcona-business-v1":
        from bizdar.discovery.strathcona import metadata_license

        return metadata_license(candidate, raw, metadata_url)
    if family == "brampton-business-v1":
        from bizdar.discovery.brampton import metadata_license

        return metadata_license(candidate, raw, metadata_url)
    if family == "york-business-v1":
        from bizdar.discovery.york import metadata_license

        return metadata_license(candidate, raw, metadata_url)
    matches = []
    if family == "ckan" and raw.get("success") is True:
        for dataset in _objects(_object(raw.get("result")).get("results")):
            if (
                dataset.get("id") == dataset_id
                and not dataset.get("private")
                and dataset.get("state", "active") == "active"
            ):
                for resource in _objects(dataset.get("resources", [])):
                    if _resolved(metadata_url, resource.get("url", "")) == str(
                        candidate.distribution_url
                    ):
                        if dataset.get("title") != candidate.title:
                            raise ValueError("metadata_title_mismatch")
                        declared_publisher = _object(dataset.get("organization") or {}).get("title")
                        if declared_publisher and declared_publisher != candidate.publisher:
                            raise ValueError("metadata_publisher_mismatch")
                        matches.append(dataset.get("license_id", ""))
    elif family == "dcat-us":
        for dataset in _objects(raw.get("dataset")):
            if dataset.get("identifier") == dataset_id and dataset.get("title") == candidate.title:
                for distribution in _objects(dataset.get("distribution", [])):
                    if _resolved(metadata_url, distribution.get("downloadURL", "")) == str(
                        candidate.distribution_url
                    ):
                        matches.append(dataset.get("license", ""))
    elif family == "stac":
        for name, asset in _object(raw.get("assets", {})).items():
            asset = _object(asset)
            if f"{raw.get('id')}:{name}" == dataset_id and _resolved(
                metadata_url, asset.get("href", "")
            ) == str(candidate.distribution_url):
                matches.append(raw.get("license", ""))
    licenses = set(matches)
    if (
        len(licenses) != 1
        or not next(iter(licenses))
        or next(iter(licenses)) != ext.get("acquisition.declared_license")
    ):
        raise ValueError("license_or_distribution_not_supported_by_metadata")
    return next(iter(licenses))


def _authorize(
    entry: PreviewResult,
    policy: SourcePolicy,
    store: ArtifactStore,
    now: datetime,
    evaluated_at: datetime,
) -> SourceRule:
    c, approval, capture = entry.admission.candidate, entry.admission.approval, entry.capture
    validate_message("acquisition/source-candidate", c.model_dump(mode="json"))
    if (
        entry.admission.status != "preview_allowed"
        or approval is None
        or capture is None
        or c.distribution_url is None
    ):
        raise ValueError("missing_preview_admission")
    license_id = _metadata_license(c, store)
    matches = [
        r
        for r in policy.rules
        if r.catalog_origin == origin(str(c.catalog_url))
        and r.publisher == c.publisher
        and license_id in r.license_ids
        and (not r.distribution_urls or str(c.distribution_url) in r.distribution_urls)
    ]
    if len(matches) != 1:
        raise ValueError("unknown_or_conflicting_source_rules")
    rule = matches[0]
    rule_id = policy.version + ":" + rule.id
    ref = (
        "urn:sha256:"
        + c.metadata_hash
        + "#dataset="
        + quote_plus(str(c.extensions["acquisition.dataset_id"]), safe="")
    )
    if (
        c.policy_status != "allowed"
        or c.policy_rule != rule_id
        or c.license_evidence_ref != ref
        or approval.rule != rule_id
        or approval.evidence_ref != ref
        or approval.valid_until != rule.valid_until
        or not now < rule.valid_until
        or approval.origins != rule.distribution_origins
        or entry.admission.format != approval.format
        or not rule.attribution_notice
        or not rule.policy_evidence_url
        or not evaluated_at <= capture.captured_at <= now
        or not capture.captured_at < rule.valid_until
    ):
        raise ValueError("expired_or_inconsistent_source_admission")
    allowed_mimes = {
        "csv": {"text/csv", "application/csv", "text/plain"},
        "json": {"application/json"},
        "jsonl": {"application/x-ndjson", "application/ndjson", "text/plain"},
        "geojson": {"application/geo+json", "application/json"},
        "xlsx": {"application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"},
    }
    allowed_mimes[approval.format].add("application/octet-stream")
    if (
        capture.requested_url != str(c.distribution_url)
        or not capture.hops
        or capture.hops[0].url != capture.requested_url
        or capture.hops[-1].url != capture.source_url
        or capture.hops[-1].status != 200
        or capture.mime_type not in allowed_mimes[approval.format]
        or capture.hops[-1].body_bytes != capture.artifact.byte_count
        or sum(h.body_bytes for h in capture.hops) > 8 << 20
    ):
        raise ValueError("inconsistent_preview_capture")
    for i, hop in enumerate(capture.hops):
        if (
            origin(hop.url) not in rule.distribution_origins
            or hop.policy_rule != rule_id
            or i < len(capture.hops) - 1
            and hop.status not in {301, 302, 303, 307, 308}
        ):
            raise ValueError("preview_hop_outside_source_scope")
    return rule


def inspect_run(
    run_bytes: bytes, policy_bytes: bytes, store: ArtifactStore, *, now: datetime | None = None
) -> dict:
    if len(run_bytes) > 32 << 20 or len(policy_bytes) > 1 << 20:
        raise ValueError("manifest_byte_limit")
    run = PreviewRun.model_validate(strict_json(run_bytes.decode("utf-8")))
    policy = SourcePolicy.model_validate(strict_json(policy_bytes.decode("utf-8")))
    if hashlib.sha256(policy_bytes).hexdigest() != run.policy_sha256:
        raise ValueError("source_policy_hash_mismatch")
    now = now or datetime.now(UTC)
    if now.utcoffset() is None or run.evaluated_at > now:
        raise ValueError("invalid_inspection_time")
    results, seen = [], set()
    for entry in run.results:
        candidate = entry.admission.candidate
        if candidate.candidate_id in seen or candidate.mission_id != run.mission_id:
            raise ValueError("duplicate_candidate_or_mission_mismatch")
        seen.add(candidate.candidate_id)
        result = {
            "candidate_id": str(candidate.candidate_id),
            "status": entry.status,
            "reasons": list(entry.admission.reasons),
            "records": [],
        }
        if entry.status == "captured":
            try:
                rule = _authorize(entry, policy, store, now, run.evaluated_at)
                capture = entry.capture
                preview = preview_artifact(
                    store,
                    Artifact(capture.artifact.sha256, capture.artifact.byte_count),
                    fmt=entry.admission.format,
                    legacy_encoding=rule.legacy_text_encoding,
                )
                proposal = propose_mapping(
                    preview,
                    source_countries=candidate.countries,
                    evaluated_on=capture.captured_at.date(),
                )
                result.update(
                    preview=preview.model_dump(mode="json"),
                    mapping=proposal.model_dump(mode="json"),
                )
                result["status"] = proposal.status
                result["reasons"] = proposal.reasons
                if proposal.recipe is not None:
                    rows = apply_mapping(preview, proposal.recipe)
                    for row in rows:
                        record = row.model_dump(mode="json")
                        record.update(
                            source_candidate_id=str(candidate.candidate_id),
                            metadata_sha256=candidate.metadata_hash,
                            raw_artifact_sha256=preview.artifact_sha256,
                            mapping_sha256=proposal.recipe.sha256,
                            policy_rule=candidate.policy_rule,
                            attribution_notice=rule.attribution_notice,
                            identity_state="unresolved",
                        )
                        if row.status == "staged":
                            record["source_record_id"] = str(
                                uuid5(
                                    NAMESPACE_URL,
                                    digest(
                                        [
                                            "staged-source-row-v1",
                                            str(candidate.catalog_url),
                                            candidate.extensions["acquisition.dataset_id"],
                                            str(candidate.distribution_url),
                                            preview.artifact_sha256,
                                            row.fields["external_id"],
                                        ]
                                    ),
                                )
                            )
                        result["records"].append(record)
                    result["status"] = (
                        "preview_validated"
                        if all(r.status == "staged" for r in rows)
                        else "row_validation_failed"
                    )
            except (ValueError, OSError, TypeError, KeyError) as error:
                result.update(
                    status="quarantined", reasons=["preview_validation:" + str(error)], records=[]
                )
        results.append(result)
    return {
        "version": "source-inspection-v1",
        "preview_run_sha256": hashlib.sha256(run_bytes).hexdigest(),
        "policy_sha256": run.policy_sha256,
        "mission_id": str(run.mission_id),
        "checked_at": now.isoformat(),
        "scope": "sample records only; no canonical business or official-domain publication",
        "results": results,
    }
