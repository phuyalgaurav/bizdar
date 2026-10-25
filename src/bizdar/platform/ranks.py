"""C's fenced publication and fixed-run reads of B's provisional ranking output.

No inference, fetching, scoring formula, or contact/export authorization lives here.
"""

import io
import json
from collections.abc import Sequence
from datetime import UTC, datetime, timedelta
from typing import Annotated, Literal
from urllib.parse import urlsplit
from uuid import UUID, uuid4

import psycopg
from psycopg.types.json import Jsonb
from pydantic import Field

from bizdar.contracts.common import Message
from bizdar.contracts.intelligence import RankSnapshot
from bizdar.contracts.jobs import ClaimedJob, JobEnvelope
from bizdar.contracts.registry import validate_message
from bizdar.evidence.extract import extract_capture, validate_html_structure
from bizdar.evidence.packets import validate_packet_spans
from bizdar.features.assess import POLICY_VERSION, ServiceAssessment, validate_assessment
from bizdar.platform.artifacts import ArtifactStore
from bizdar.platform.database import require_idle
from bizdar.platform.fingerprints import job_fingerprint
from bizdar.platform.jobs import InputConflictError, JobQueue, _translate
from bizdar.ranking.validation import validate_rank_snapshot

ArtifactRef = Annotated[str, Field(pattern=r"^urn:sha256:[a-f0-9]{64}$")]
MAX_BYTES = 64 * 1024 * 1024


class RankPublicationInput(Message):
    """New internal rank_refresh payload v1; existing wire envelopes are unchanged."""

    kind: Literal["rank-publication-v1"] = "rank-publication-v1"
    snapshot_ref: ArtifactRef
    assessment_refs: Annotated[list[ArtifactRef], Field(max_length=10000)]


def _bytes(value: dict) -> bytes:
    return json.dumps(
        value, sort_keys=True, ensure_ascii=False, separators=(",", ":"), allow_nan=False
    ).encode()


def enqueue_rank_publication(
    conn: psycopg.Connection,
    store: ArtifactStore,
    snapshot: RankSnapshot,
    assessment_refs: Sequence[str],
    *,
    recipe_sha256: str,
    mission_id: UUID | None = None,
) -> UUID:
    """Persist the publication manifest before enqueuing; recipe covers caller code/config."""
    require_idle(conn)
    snapshot = validate_message("intelligence/rank-snapshot", snapshot.model_dump(mode="json"))
    body = _bytes(snapshot.model_dump(mode="json"))
    saved = store.put(io.BytesIO(body), max_bytes=8 * 1024 * 1024)
    payload = RankPublicationInput(
        schema_version="1.0", snapshot_ref=saved.ref, assessment_refs=sorted(assessment_refs)
    )
    body = _bytes(payload.model_dump(mode="json"))
    manifest = store.put(io.BytesIO(body), max_bytes=2 * 1024 * 1024)
    return JobQueue(conn).enqueue(
        JobEnvelope(
            schema_version="1.0",
            job_id=uuid4(),
            job_type="rank_refresh",
            input_fingerprint=job_fingerprint(
                "rank_refresh", manifest.ref, manifest.sha256, recipe_sha256, mission_id=mission_id
            ),
            payload_ref=manifest.ref,
            available_at=datetime.now(UTC),
            mission_id=mission_id,
        )
    )


def _prepare(store, claim):
    total = 0

    def read(ref, maximum):
        nonlocal total
        if not ref.startswith("urn:sha256:"):
            raise ValueError("publication inputs must be content addressed")
        content = store.read(
            ref.removeprefix("urn:sha256:"), max_bytes=min(maximum, MAX_BYTES - total)
        )
        total += len(content)
        return content

    manifest = RankPublicationInput.model_validate_json(read(claim.payload_ref, 2 * 1024 * 1024))
    if len(set(manifest.assessment_refs)) != len(manifest.assessment_refs):
        raise ValueError("duplicate assessment reference")
    snapshot = validate_message(
        "intelligence/rank-snapshot", json.loads(read(manifest.snapshot_ref, 8 * 1024 * 1024))
    )
    if snapshot.maturity != "provisional" or len(snapshot.entries) > 10000:
        raise ValueError("this publisher supports bounded provisional snapshots only")
    assessments, references, captures, features = {}, {}, {}, {}
    for ref in manifest.assessment_refs:
        raw = json.loads(read(ref, 256 * 1024))
        validate_message("intelligence/service-prediction", raw["prediction"])
        assessment = ServiceAssessment.model_validate(raw)
        validate_assessment(assessment)
        p, packet = assessment.prediction, assessment.packet
        if assessment.outcome != "supported":
            raise ValueError("selected rank assessment must have supported evidence")
        if p.prediction_id in assessments:
            raise ValueError("duplicate prediction in publication")
        documents = []
        structures = {s.artifact.artifact_id: s for s in assessment.html_structure}
        for capture in packet.captures:
            previous = captures.setdefault(capture.artifact_id, capture)
            if previous != capture:
                raise ValueError("conflicting capture provenance")
            body = read("urn:sha256:" + capture.sha256, 8 * 1024 * 1024)
            if capture.artifact_id in structures:
                validate_html_structure(structures[capture.artifact_id], body)
            documents.append(
                extract_capture(
                    packet.business_id,
                    capture,
                    body,
                    extractor_version=packet.text_extractors.get(
                        capture.artifact_id, "normalized-text-v1"
                    ),
                ).document
            )
        validate_packet_spans(packet, documents)
        body = _bytes(
            {
                "packet": packet.model_dump(mode="json"),
                "service": p.service,
                "policy": assessment.policy.model_dump(mode="json"),
                "version": POLICY_VERSION,
            }
        )
        saved = store.put(io.BytesIO(body), max_bytes=256 * 1024)
        if saved.sha256 != p.feature_hash:
            raise ValueError("feature bytes do not match B's feature hash")
        features[p.feature_hash] = (p.business_id, p.service, packet.cutoff_at, saved.ref)
        assessments[p.prediction_id], references[p.prediction_id] = assessment, ref
    if set(assessments) != {entry.prediction_id for entry in snapshot.entries}:
        raise ValueError("publication requires exactly the selected assessments")
    return snapshot, assessments, references, captures, features


def publish_rank(conn: psycopg.Connection, claim: ClaimedJob, store: ArtifactStore) -> UUID:
    """Publish all relational results + campaign head + queue completion atomically.

    All artifact reads/replay/writes finish before the short SQL transaction.
    Existing businesses, opportunities, capture provenance, and campaign are required.
    """
    require_idle(conn)
    if claim.job_type != "rank_refresh" or claim.entity_id is not None:
        raise ValueError("rank publication requires a cohort rank_refresh job")
    snapshot, assessments, refs, captures, features = _prepare(store, claim)
    ownership = {
        r["id"]: r["business_id"]
        for r in conn.execute(
            "SELECT id,business_id FROM opportunities WHERE id=ANY(%s::uuid[]) AND state='active'",
            ([a.prediction.opportunity_id for a in assessments.values()],),
        )
    }
    validate_rank_snapshot(
        snapshot,
        [a.prediction for a in assessments.values()],
        opportunity_businesses=ownership,
        feature_cutoffs={h: v[2] for h, v in features.items()},
    )
    batch = [
        {
            "prediction": a.prediction.model_dump(mode="json"),
            "context": {
                "canonical_name": a.packet.canonical_name,
                "identity_state": a.packet.identity_state,
                "language": a.packet.language,
                "evidence_expires_at": (
                    min(
                        min(c.captured_at for c in a.packet.captures)
                        + timedelta(days=a.packet.max_age_days),
                        a.packet.identity_valid_until or datetime.max.replace(tzinfo=UTC),
                    )
                ).isoformat(),
                "official_domain": urlsplit(str(a.packet.official_url)).hostname,
            },
            "assessment_ref": refs[a.prediction.prediction_id],
            "feature": {
                "cutoff_at": a.packet.cutoff_at.isoformat(),
                "payload_ref": features[a.prediction.feature_hash][3],
            },
        }
        for a in assessments.values()
    ]
    try:
        with conn.transaction():
            conn.execute("SET LOCAL lock_timeout = '5s'")
            conn.execute("SET LOCAL statement_timeout = '10s'")
            conn.execute(
                "SELECT bizdar_publish_rank(%s,%s,%s,%s,%s,%s,%s,%s)",
                (
                    claim.job_id,
                    claim.lease_token,
                    claim.payload_ref,
                    claim.input_fingerprint,
                    claim.mission_id,
                    Jsonb(snapshot.model_dump(mode="json")),
                    Jsonb(batch),
                    Jsonb([c.model_dump(mode="json") for c in captures.values()]),
                ),
            )
    except psycopg.DatabaseError as error:
        if error.sqlstate == "BZ001":
            raise InputConflictError("rank publication inputs conflict") from error
        if error.sqlstate == "22023":
            raise ValueError("rank cutoff/input invalid") from error
        if error.sqlstate == "23514":
            raise ValueError("rank snapshot or capture provenance invalid") from error
        _translate(error)
    return snapshot.run_id


def current_rank_id(conn: psycopg.Connection, campaign_id: UUID, *, mode="need") -> UUID | None:
    require_idle(conn)
    row = conn.execute(
        "SELECT run_id FROM campaign_rank_heads WHERE campaign_id=%s AND mode=%s",
        (campaign_id, mode),
    ).fetchone()
    return row["run_id"] if row else None


def rank_page(conn: psycopg.Connection, run_id: UUID, *, after: int = 0, limit: int = 50) -> dict:
    """Stable research listing; original positions are preserved, never action eligibility."""
    require_idle(conn)
    if type(after) is not int or after < 0 or type(limit) is not int or not 1 <= limit <= 200:
        raise ValueError("rank cursor must be nonnegative and page size must be 1..200")
    run = conn.execute(
        "SELECT id,mode,maturity,cutoff_at FROM ranking_runs WHERE id=%s AND status='published'",
        (run_id,),
    ).fetchone()
    if run is None:
        raise LookupError("published rank run not found")
    entries = conn.execute(
        "SELECT business_id,opportunity_id,prediction_id,rank_position,sort_reasons "
        "FROM ranking_entries WHERE run_id=%s AND rank_position>%s "
        "ORDER BY rank_position LIMIT %s",
        (run_id, after, limit + 1),
    ).fetchall()
    return {
        **run,
        "entries": entries[:limit],
        "next_after": entries[limit - 1]["rank_position"] if len(entries) > limit else None,
        "eligibility_recheck_required": True,
    }
