"""Score job consumer for A's immutable evidence handoff. No fetching or domain-table writes."""

import json
import threading
from datetime import UTC, datetime, timedelta
from pathlib import Path
from urllib.parse import urlsplit

from jsonschema.exceptions import ValidationError as SchemaValidationError

from bizdar.contracts.registry import validate_message
from bizdar.evidence.extract import extract_capture
from bizdar.evidence.packets import build_packet
from bizdar.features.assess import assess_service
from bizdar.platform.artifacts import ArtifactStore
from bizdar.platform.database import connect
from bizdar.platform.jobs import JobQueue, StaleLeaseError
from bizdar.platform.resources import StoragePressure
from bizdar.platform.suppressions import eligible_business_ids


class ScoreRejected(ValueError):
    def __init__(self, kind):
        self.kind = kind
        super().__init__(kind)


class _LeaseRenewal:
    def __init__(self, dsn, claimed, lease_seconds):
        self.dsn, self.claimed, self.seconds = dsn, claimed, lease_seconds
        self.stop = threading.Event()
        self.lost = threading.Event()
        self.thread = threading.Thread(target=self._run, daemon=True)

    def _run(self):
        try:
            with connect(self.dsn) as conn:
                conn.execute("SET statement_timeout = '5s'")
                conn.execute("SET lock_timeout = '3s'")
                queue = JobQueue(conn)
                while not self.stop.wait(self.seconds / 3):
                    queue.heartbeat(
                        self.claimed.job_id, self.claimed.lease_token, lease_seconds=self.seconds
                    )
        except Exception:
            self.lost.set()

    def __enter__(self):
        self.thread.start()
        return self

    def __exit__(self, *_):
        self.stop.set()
        self.thread.join(timeout=10)
        if self.thread.is_alive():
            self.lost.set()


def _admitted(conn, business_id, source_id):
    return conn.execute(
        """SELECT EXISTS (
            SELECT 1 FROM source_records r
            JOIN source_releases sr ON sr.id=r.source_release_id
            JOIN source_registry source ON source.id=sr.source_id
            WHERE r.business_id=%s AND source.id=%s AND source.policy_status='allowed'
              AND (source.policy_valid_until IS NULL OR source.policy_valid_until>clock_timestamp())
        ) AS admitted""",
        (business_id, source_id),
    ).fetchone()["admitted"]


def prepare_evidence(payload, store):
    """Reproduce the worker packet for admission without model calls or writes."""
    interpreted = [
        extract_capture(
            payload.business.business_id,
            artifact,
            store.read(artifact.sha256, max_bytes=8 * 1024 * 1024),
        )
        for artifact in payload.business.artifacts
    ]
    packet = build_packet(
        payload.business,
        [item.document for item in interpreted],
        language=payload.language,
        cutoff_at=payload.cutoff_at,
    )
    if "packet_context_limit" in packet.missing_fields:
        refined = build_packet(
            payload.business,
            [item.document for item in interpreted],
            language=payload.language,
            cutoff_at=payload.cutoff_at,
            packet_version="evidence-packet-v4",
        )
        if refined.coverage_complete:
            packet = refined
    return interpreted, packet


def run_once(
    dsn: str,
    artifacts: Path,
    backend,
    *,
    worker_id="intelligence-score",
    lease_seconds=120,
    storage_policy=None,
    source_root=None,
):
    """Finish with an immutable assessment artifact reference, for C's validated ingestion.

    Current source admission and business/account suppression are checked before and
    after inference. Every export/action still needs C's current full-context gate.
    """
    with connect(dsn) as conn, ArtifactStore(artifacts, storage_policy=storage_policy) as store:
        conn.execute("SET statement_timeout = '10s'")
        conn.execute("SET lock_timeout = '5s'")
        try:
            store.check_capacity(max_bytes=256 * 1024)
        except StoragePressure:
            # Pause before claiming/inference; sustained pressure must not exhaust
            # attempts or turn an otherwise valid record into a terminal failure.
            return False
        queue = JobQueue(conn)
        claimed = queue.claim(worker_id, lease_seconds=lease_seconds, job_types=["score"])
        if claimed is None:
            return False
        try:
            if not claimed.payload_ref.startswith("urn:sha256:"):
                raise ScoreRejected("score_payload_not_content_addressed")
            data = store.read(claimed.payload_ref.removeprefix("urn:sha256:"), max_bytes=256 * 1024)
            payload = validate_message("intelligence/score-job-input", json.loads(data))
            if claimed.entity_id != payload.business.business_id:
                raise ScoreRejected("score_entity_mismatch")
            if payload.cutoff_at > datetime.now(UTC):
                raise ScoreRejected("score_future_cutoff")
            if not _admitted(conn, claimed.entity_id, payload.source_id):
                raise ScoreRejected("score_source_not_admitted")
            domain = (
                urlsplit(str(payload.business.official_url)).hostname
                if payload.business.official_url
                else None
            )
            if not eligible_business_ids(conn, [claimed.entity_id], domain=domain):
                raise ScoreRejected("score_suppressed")
            from bizdar.discovery.gap_scoring import requires_replay, validate_input

            def check_gap():
                if requires_replay(payload):
                    validate_input(
                        conn,
                        store,
                        source_root or Path(__file__).resolve().parents[3],
                        artifacts,
                        payload,
                    )

            check_gap()
            with _LeaseRenewal(dsn, claimed, lease_seconds) as renewal:
                interpreted, packet = prepare_evidence(payload, store)
                assessed = assess_service(
                    packet,
                    service=payload.service,
                    opportunity_id=payload.opportunity_id,
                    backend=backend,
                    html_structure=[
                        item.html_structure
                        for item in interpreted
                        if item.html_structure is not None
                    ],
                )
                if renewal.lost.is_set():
                    raise StaleLeaseError("score worker lost its renewal connection/token")
                if assessed.outcome == "model_error":
                    queue.fail(
                        claimed.job_id,
                        claimed.lease_token,
                        kind="model_unavailable_or_invalid",
                        retryable=True,
                        available_at=datetime.now(UTC)
                        + timedelta(seconds=min(3600, 30 * 2**claimed.attempt_count)),
                    )
                    return True
                if not _admitted(
                    conn, claimed.entity_id, payload.source_id
                ) or not eligible_business_ids(conn, [claimed.entity_id], domain=domain):
                    raise ScoreRejected("score_source_or_suppression_changed")
                check_gap()
                import io

                result = store.put(
                    io.BytesIO(assessed.model_dump_json().encode()), max_bytes=256 * 1024
                )
                queue.finish(claimed.job_id, claimed.lease_token, result_ref=result.ref)
        except StaleLeaseError:
            raise
        except OSError:
            # Storage availability is not evidence corruption. The queue still applies
            # its maximum-attempt limit and authoritative lease fence to this retry.
            queue.fail(
                claimed.job_id,
                claimed.lease_token,
                kind="score_storage_unavailable",
                retryable=True,
                available_at=datetime.now(UTC)
                + timedelta(seconds=min(3600, 30 * 2**claimed.attempt_count)),
            )
        except (ValueError, RuntimeError, SchemaValidationError) as error:
            queue.fail(
                claimed.job_id,
                claimed.lease_token,
                kind=error.kind
                if isinstance(error, ScoreRejected)
                else "invalid_score_input_or_processing_failure",
                retryable=False,
                available_at=datetime.now(UTC),
            )
        return True
