"""Connect corroborated captures to the score queue and fenced research ranking.

Healthy sites are assessed too. A model score never overrides the measured repair
qualification, grants contact permission, or establishes a purchase probability.
"""

import hashlib
import io
import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import UUID, uuid4, uuid5

from bs4 import BeautifulSoup

from bizdar.contracts.acquisition import BusinessEvidence
from bizdar.contracts.intelligence import ScoreJobInput
from bizdar.contracts.jobs import JobEnvelope
from bizdar.contracts.registry import validate_message
from bizdar.discovery.delivery import qualify_repair
from bizdar.discovery.gap_scoring import PROOF_KEY, business_evidence, language, validate_input
from bizdar.discovery.pipeline import NAMESPACE, _audit
from bizdar.discovery.preview import canonical
from bizdar.discovery.readiness import POLICY as READINESS_POLICY
from bizdar.discovery.readiness import evaluate as evaluate_readiness
from bizdar.discovery.site_audit import current_identity
from bizdar.features.assess import ServiceAssessment, validate_assessment
from bizdar.features.worker import prepare_evidence, run_once
from bizdar.models.client import LocalDecisionClient
from bizdar.platform.artifacts import ArtifactStore
from bizdar.platform.config import load_config
from bizdar.platform.database import connect
from bizdar.platform.fingerprints import job_fingerprint
from bizdar.platform.health import model_readiness
from bizdar.platform.jobs import JobQueue
from bizdar.platform.ranks import RankPublicationInput, enqueue_rank_publication, publish_rank
from bizdar.platform.services import service_environment
from bizdar.ranking.provisional import RankCandidate, rank_provisional

LEGACY_CAMPAIGN_ID = uuid5(NAMESPACE, "automatic-website-repair-research")
CAMPAIGN_ID = uuid5(NAMESPACE, "automatic-website-gap-research")
POLICY = "automatic-website-gap-intelligence-v2"


def recipe(root, config):
    return hashlib.sha256(
        canonical(
            {
                "policy": POLICY,
                "model_revision": config.model.revision,
                "components": {
                    name: hashlib.sha256((root / name).read_bytes()).hexdigest()
                    for name in (
                        "src/bizdar/discovery/intelligence.py",
                        "src/bizdar/discovery/readiness.py",
                        "src/bizdar/discovery/directory_presence.py",
                        "src/bizdar/discovery/gap_scoring.py",
                        "src/bizdar/features/worker.py",
                        "src/bizdar/features/assess.py",
                        "src/bizdar/evidence/extract.py",
                        "src/bizdar/evidence/packets.py",
                    )
                },
            }
        )
    ).hexdigest()


def site_input_key(identity, service, language, recipe_sha256, cutoff_day):
    """One exact public page/context; never a transferable business prediction."""
    return hashlib.sha256(
        canonical(
            {
                "version": "website-score-content-v1",
                "producer_recipe": recipe_sha256,
                "canonical_name": identity.row["canonical_name"],
                "country": identity.row["country"],
                "official_url": identity.payload["identity"]["website_url"],
                "body_sha256": identity.artifact.sha256,
                "mime_type": identity.artifact.mime_type,
                "service": service,
                "language": language,
                "cutoff_day_utc": cutoff_day,
            }
        )
    ).hexdigest()


def current_site_input_exists(conn, store, key, recipe_sha256, service, language, cutoff_day):
    rows = conn.execute(
        "SELECT entity_id,extensions->>'identity_ref' AS identity_ref FROM jobs "
        "WHERE job_type='score' AND status IN ('pending','running','succeeded') "
        "AND extensions->>'producer_recipe'=%s AND extensions->>'site_input_sha256'=%s "
        "AND created_at>clock_timestamp()-interval '1 day' "
        "ORDER BY created_at DESC,id DESC LIMIT 12",
        (recipe_sha256, key),
    ).fetchall()
    for row in rows:
        try:
            identity = current_identity(
                conn, store, row["entity_id"], expected_ref=row["identity_ref"]
            )
        except (ValueError, OSError):
            continue
        if site_input_key(identity, service, language, recipe_sha256, cutoff_day) == key:
            return True
    return False


def enqueue_sites(conn, store, recipe_sha256, *, limit):
    """One stable job per current identity/capture/recipe, including negative cases."""
    rows = conn.execute(
        "WITH latest AS (SELECT DISTINCT ON (entity_id) entity_id,payload,recorded_at "
        "FROM audit_events WHERE action='discovery.identity_checked' "
        "ORDER BY entity_id,recorded_at DESC,id DESC) "
        "SELECT i.* FROM latest i LEFT JOIN LATERAL (SELECT recorded_at "
        "FROM audit_events d WHERE d.entity_id=i.entity_id "
        "AND d.action='discovery.score_input_duplicate' "
        "AND d.payload->>'identity_ref'=i.payload->>'result_ref' "
        "AND d.payload->>'recipe_sha256'=%s ORDER BY recorded_at DESC,id DESC LIMIT 1) "
        "duplicate ON true WHERE payload->>'outcome'='verified' AND NOT EXISTS "
        "(SELECT 1 FROM jobs j WHERE j.job_type='score' AND j.entity_id=i.entity_id "
        "AND j.extensions->>'identity_ref'=i.payload->>'result_ref' "
        "AND j.extensions->>'producer_recipe'=%s) AND NOT EXISTS "
        "(SELECT 1 FROM audit_events h WHERE h.entity_id=i.entity_id "
        "AND h.action='discovery.score_input_held' "
        "AND h.recorded_at>clock_timestamp()-interval '1 hour' "
        "AND h.payload->>'identity_ref'=i.payload->>'result_ref' "
        "AND h.payload->>'recipe_sha256'=%s) "
        "ORDER BY duplicate.recorded_at NULLS FIRST,EXISTS(SELECT 1 FROM audit_events r "
        "WHERE r.entity_id=i.entity_id AND r.action='discovery.website_readiness_checked' "
        "AND r.payload->>'identity_ref'=i.payload->>'result_ref' "
        "AND r.payload->>'version'=%s AND r.payload->>'outcome'='pre_launch' "
        "AND (r.payload->>'valid_until')::timestamptz>clock_timestamp()) DESC,"
        "i.recorded_at DESC,entity_id LIMIT %s",
        (recipe_sha256, recipe_sha256, recipe_sha256, READINESS_POLICY, max(50, limit * 10)),
    ).fetchall()
    queued, held, duplicates = [], 0, 0
    seen_inputs = set()
    for row in rows:
        if len(queued) == limit:
            break
        try:
            identity = current_identity(conn, store, row["entity_id"])
        except ValueError:
            _audit(
                conn,
                row["entity_id"],
                "discovery.score_input_held",
                {
                    "identity_ref": row["payload"]["result_ref"],
                    "recipe_sha256": recipe_sha256,
                    "reason": "identity_requires_refresh",
                },
            )
            held += 1
            continue
        # Do not label French/unknown-language captures as English to force inference.
        html = BeautifulSoup(identity.body, "html.parser").find("html")
        language = (html.get("lang", "und") if html else "und").strip().lower() or "und"
        if not 2 <= len(language) <= 20:
            language = "und"
        # BCP-47 regional English tags (including en-CA) use the English policy.
        if language.split("-", 1)[0] == "en":
            language = "en"
        readiness = evaluate_readiness(identity.artifact, identity.body)
        service = (
            "website_creation"
            if readiness and datetime.fromisoformat(readiness["valid_until"]) > datetime.now(UTC)
            else "website_repair"
        )
        active = conn.execute(
            "SELECT id FROM opportunities WHERE business_id=%s AND service=%s "
            "AND location_id IS NULL AND state='active'",
            (identity.business_id, service),
        ).fetchone()
        payload = ScoreJobInput(
            schema_version="1.0",
            business=BusinessEvidence(
                schema_version="1.0",
                business_id=identity.business_id,
                canonical_name=identity.row["canonical_name"],
                country=identity.row["country"],
                identity_state="verified",
                official_url=identity.payload["identity"]["website_url"],
                identity_evidence_refs=[
                    UUID(identity.row["fields"]["evidence_artifact_id"]),
                    identity.artifact.artifact_id,
                ],
                artifacts=[identity.artifact],
                missing_fields=[],
            ),
            source_id=identity.row["source_id"],
            opportunity_id=(
                active["id"]
                if active
                else uuid5(NAMESPACE, service + "-research:" + str(identity.business_id))
            ),
            service=service,
            language=language,
            cutoff_at=row["recorded_at"],
            extensions={"identity_ref": identity.payload["result_ref"]},
        )
        _, packet = prepare_evidence(payload, store)
        if not packet.coverage_complete or not packet.observations:
            _audit(
                conn,
                identity.business_id,
                "discovery.score_input_held",
                {
                    "identity_ref": identity.payload["result_ref"],
                    "recipe_sha256": recipe_sha256,
                    "reason": "incomplete_evidence_packet",
                    "missing_fields": packet.missing_fields,
                },
                reason="Model admission held by the same replayable coverage guard as the worker",
            )
            held += 1
            continue
        cutoff_day = payload.cutoff_at.astimezone(UTC).date().isoformat()
        key = site_input_key(identity, service, language, recipe_sha256, cutoff_day)
        if key in seen_inputs or current_site_input_exists(
            conn, store, key, recipe_sha256, service, language, cutoff_day
        ):
            duplicates += 1
            seen_inputs.add(key)
            # Queue rotation only: no assessment, prediction or qualification is
            # copied, and no time-based hold can hide a newly eligible owner.
            _audit(
                conn,
                identity.business_id,
                "discovery.score_input_duplicate",
                {
                    "identity_ref": row["payload"]["result_ref"],
                    "recipe_sha256": recipe_sha256,
                    "site_input_sha256": key,
                },
            )
            continue
        saved = store.put(
            io.BytesIO(canonical(payload.model_dump(mode="json"))), max_bytes=256 << 10
        )
        queued.append(
            JobQueue(conn).enqueue(
                JobEnvelope(
                    schema_version="1.0",
                    job_id=uuid4(),
                    job_type="score",
                    entity_id=identity.business_id,
                    payload_ref=saved.ref,
                    input_fingerprint=job_fingerprint(
                        "score", saved.ref, saved.sha256, recipe_sha256
                    ),
                    available_at=datetime.now(UTC),
                    extensions={
                        "identity_ref": identity.payload["result_ref"],
                        "producer_recipe": recipe_sha256,
                        "producer": POLICY,
                        "site_input_sha256": key,
                    },
                )
            )
        )
        seen_inputs.add(key)
    return {
        "enqueued": len(queued),
        "identity_held": held,
        **({"duplicate_site_inputs": duplicates} if duplicates else {}),
    }


def enqueue_directory_gaps(conn, store, root, artifacts, recipe_sha256, *, limit):
    """Prioritize a measured website gap without inventing an official website."""
    from bizdar.discovery.directory_presence import current_snapshot

    rows = conn.execute(
        "WITH latest AS (SELECT DISTINCT ON(entity_id) entity_id,payload FROM audit_events "
        "WHERE action='discovery.directory_presence_checked' "
        "ORDER BY entity_id,recorded_at DESC,id DESC) SELECT * FROM latest i "
        "WHERE payload->>'outcome'='no_website_listed' AND NOT EXISTS(SELECT 1 FROM jobs j "
        "WHERE j.job_type='score' AND j.entity_id=i.entity_id "
        "AND j.extensions->>%s=i.payload->>'proof_ref' "
        "AND j.extensions->>'producer_recipe'=%s) ORDER BY entity_id LIMIT %s",
        (PROOF_KEY, recipe_sha256, max(50, limit * 10)),
    ).fetchall()
    queued, held = 0, 0
    for row in rows:
        if queued == limit:
            break
        try:
            snapshot = current_snapshot(conn, store, root, artifacts, row["entity_id"])
            active = conn.execute(
                "SELECT id FROM opportunities WHERE business_id=%s "
                "AND service='website_creation' AND location_id IS NULL AND state='active'",
                (snapshot.business_id,),
            ).fetchone()
            extensions = {
                "identity_ref": snapshot.proof["identity_ref"],
                PROOF_KEY: snapshot.proof_ref,
            }
            payload = ScoreJobInput(
                schema_version="1.0",
                business=business_evidence(snapshot),
                source_id=snapshot.row["source_id"],
                opportunity_id=active["id"]
                if active
                else uuid5(NAMESPACE, "website_creation-research:" + str(snapshot.business_id)),
                service="website_creation",
                language=language(snapshot.body),
                cutoff_at=snapshot.recorded_at,
                extensions=extensions,
            )
            _, packet = prepare_evidence(payload, store)
            if not packet.coverage_complete or not packet.observations:
                raise ValueError("incomplete directory evidence packet")
            saved = store.put(
                io.BytesIO(canonical(payload.model_dump(mode="json"))), max_bytes=256 << 10
            )
            JobQueue(conn).enqueue(
                JobEnvelope(
                    schema_version="1.0",
                    job_id=uuid4(),
                    job_type="score",
                    entity_id=snapshot.business_id,
                    payload_ref=saved.ref,
                    input_fingerprint=job_fingerprint(
                        "score", saved.ref, saved.sha256, recipe_sha256
                    ),
                    available_at=datetime.now(UTC),
                    extensions=dict(extensions, producer_recipe=recipe_sha256, producer=POLICY),
                )
            )
            queued += 1
        except (ValueError, KeyError, TypeError, RuntimeError):
            held += 1
    return {"enqueued": queued, "identity_held": held}


def qualify_service(conn, store, business_id, service, *, directory=None):
    """Select the service's measured gap independently of its model assessment."""
    if service == "website_creation":
        if directory is not None:
            if directory.business_id != business_id:
                raise ValueError("directory qualification business differs")
            proof = dict(directory.proof, proof_ref=directory.proof_ref)
        else:
            identity = current_identity(conn, store, business_id)
            proof = evaluate_readiness(identity.artifact, identity.body)
            if not proof or datetime.fromisoformat(proof["valid_until"]) <= datetime.now(UTC):
                raise ValueError("a current placeholder homepage is required")
            proof = dict(proof, identity_ref=identity.payload["result_ref"])
        root = conn.execute(
            "WITH RECURSIVE ancestry AS (SELECT id,parent_id FROM businesses WHERE id=%s "
            "UNION SELECT b.id,b.parent_id FROM businesses b JOIN ancestry a ON b.id=a.parent_id) "
            "SELECT id FROM ancestry WHERE parent_id IS NULL",
            (business_id,),
        ).fetchone()
        if root is None:
            raise ValueError("business account is unavailable")
        return proof, {"account_id": str(root["id"])}
    if service != "website_repair":
        raise ValueError("automatic research does not qualify this service")
    event = conn.execute(
        "SELECT id,entity_id,payload FROM audit_events WHERE action='discovery.site_audited' "
        "AND entity_id=%s ORDER BY recorded_at DESC,id DESC LIMIT 1",
        (business_id,),
    ).fetchone()
    if event is None:
        raise ValueError("repair proof is unavailable")
    _, context = qualify_repair(conn, store, event)
    return {"result_ref": event["payload"]["result_ref"]}, context


def publish_pending(conn, worker, store, *, source_root=None, artifacts=None):
    """Resume queued publication before producing another snapshot of the same cohort."""
    for _ in range(2):
        queue = JobQueue(worker)
        claim = queue.claim(
            "automatic-research-rank", lease_seconds=120, job_types=["rank_refresh"]
        )
        if claim is None:
            break
        try:
            manifest = RankPublicationInput.model_validate_json(
                store.read(claim.payload_ref[11:], max_bytes=2 << 20)
            )
            snapshot = validate_message(
                "intelligence/rank-snapshot",
                json.loads(store.read(manifest.snapshot_ref[11:], max_bytes=8 << 20)),
            )
            if snapshot.campaign_id in {CAMPAIGN_ID, LEGACY_CAMPAIGN_ID}:
                assessments = {}
                for ref in manifest.assessment_refs:
                    assessed = ServiceAssessment.model_validate_json(
                        store.read(ref[11:], max_bytes=256 << 10)
                    )
                    assessments[assessed.prediction.prediction_id] = (ref, assessed)
                for entry in snapshot.entries:
                    opportunity = conn.execute(
                        "SELECT service FROM opportunities WHERE id=%s AND business_id=%s",
                        (entry.opportunity_id, entry.business_id),
                    ).fetchone()
                    if opportunity is None or (
                        snapshot.campaign_id == LEGACY_CAMPAIGN_ID
                        and opportunity["service"] != "website_repair"
                    ):
                        raise ValueError("automatic research opportunity differs")
                    directory = None
                    selected = assessments.get(entry.prediction_id)
                    if selected is None:
                        raise ValueError("rank assessment is missing")
                    assessment_ref, assessment = selected
                    if assessment.packet.official_url is None:
                        admitted = conn.execute(
                            "SELECT payload_ref FROM jobs WHERE job_type='score' "
                            "AND status='succeeded' AND result_ref=%s "
                            "AND entity_id=%s ORDER BY completed_at DESC,id DESC LIMIT 1",
                            (assessment_ref, entry.business_id),
                        ).fetchone()
                        if admitted is None:
                            raise ValueError("directory assessment lacks its admitted score job")
                        payload = ScoreJobInput.model_validate_json(
                            store.read(admitted["payload_ref"][11:], max_bytes=256 << 10)
                        )
                        directory = validate_input(
                            conn,
                            store,
                            source_root or Path(__file__).resolve().parents[3],
                            artifacts
                            or Path(source_root or Path(__file__).resolve().parents[3])
                            / "data/artifacts",
                            payload,
                        )
                        if assessment.packet != prepare_evidence(payload, store)[1]:
                            raise ValueError("directory ranking evidence differs")
                    qualify_service(
                        conn,
                        store,
                        entry.business_id,
                        opportunity["service"],
                        directory=directory,
                    )
            publish_rank(worker, claim, store)
        except (ValueError, OSError) as error:
            queue.fail(
                claim.job_id,
                claim.lease_token,
                kind="rank_replay_or_qualification_held",
                retryable=isinstance(error, OSError),
                available_at=datetime.now(UTC) + timedelta(minutes=1),
            )


def publish_sites(conn, worker, store, recipe_sha256, *, source_root=None, artifacts=None):
    """Publish a research cohort only after replay and current measured qualification."""
    rows = conn.execute(
        "SELECT DISTINCT ON (entity_id) id,entity_id,result_ref,payload_ref,extensions "
        "FROM jobs WHERE job_type='score' AND status='succeeded' "
        "AND extensions->>'producer'=%s AND extensions->>'producer_recipe'=%s "
        "ORDER BY entity_id,completed_at DESC,id DESC LIMIT 10000",
        (POLICY, recipe_sha256),
    ).fetchall()
    candidates, references, cohort = [], {}, []
    held = 0
    for row in rows:
        try:
            requested = ScoreJobInput.model_validate_json(
                store.read(row["payload_ref"][11:], max_bytes=256 << 10)
            )
            directory = None
            if PROOF_KEY in requested.extensions:
                directory = validate_input(
                    conn,
                    store,
                    source_root or Path(__file__).resolve().parents[3],
                    artifacts
                    or Path(source_root or Path(__file__).resolve().parents[3]) / "data/artifacts",
                    requested,
                )
                identity = directory
            else:
                identity = current_identity(conn, store, row["entity_id"])
                if identity.payload["result_ref"] != row["extensions"]["identity_ref"]:
                    raise ValueError("score identity changed")
            assessed = ServiceAssessment.model_validate_json(
                store.read(row["result_ref"][11:], max_bytes=256 << 10)
            )
            validate_assessment(assessed)
            if directory is not None and assessed.packet != prepare_evidence(requested, store)[1]:
                raise ValueError("directory assessment differs from its admitted packet")
            if (
                assessed.packet.business_id != identity.business_id
                or assessed.packet.canonical_name != identity.row["canonical_name"]
                or assessed.packet.captures != [identity.artifact]
            ):
                raise ValueError("assessment business differs")
            if (
                requested.service != assessed.prediction.service
                or requested.opportunity_id != assessed.prediction.opportunity_id
            ):
                raise ValueError("assessment service differs from its admitted job")
            eligible = False
            context = None
            proof = None
            try:
                proof, context = qualify_service(
                    conn, store, identity.business_id, requested.service, directory=directory
                )
                eligible = True
            except ValueError:
                pass
            cohort.append(
                [
                    str(row["id"]),
                    row["result_ref"],
                    eligible,
                    proof,
                ]
            )
            if not conn.execute(
                "SELECT 1 FROM audit_events WHERE action='discovery.service_assessed' "
                "AND entity_id=%s LIMIT 1",
                (row["id"],),
            ).fetchone():
                _audit(
                    conn,
                    row["id"],
                    "discovery.service_assessed",
                    {
                        "business_id": str(identity.business_id),
                        "result_ref": row["result_ref"],
                        "outcome": assessed.outcome,
                        "model_exercised": assessed.raw_decision is not None,
                        "severity": assessed.prediction.severity,
                        "service": assessed.prediction.service,
                    },
                    reason="Retained K2 assessment; qualification and contact remain separate",
                )
            if not eligible:
                continue
            conn.execute(
                "INSERT INTO opportunities(id,business_id,service) VALUES (%s,%s,%s) "
                "ON CONFLICT DO NOTHING",
                (assessed.prediction.opportunity_id, identity.business_id, requested.service),
            )
            candidates.append(
                RankCandidate(
                    assessment=assessed,
                    account_id=UUID(context["account_id"]),
                    research_allowed=True,
                    operating_state=identity.row["operating_state"],
                )
            )
            references[assessed.prediction.prediction_id] = row["result_ref"]
        except ValueError:
            held += 1
    cohort_hash = hashlib.sha256(canonical([recipe_sha256, sorted(cohort)])).hexdigest()
    publish_pending(conn, worker, store, source_root=source_root, artifacts=artifacts)
    head = conn.execute(
        "SELECT r.snapshot FROM campaign_rank_heads h JOIN ranking_runs r ON r.id=h.run_id "
        "WHERE h.campaign_id=%s AND h.mode='need'",
        (CAMPAIGN_ID,),
    ).fetchone()
    if not cohort and not head:
        return {"assessed": 0, "ranked_entries": 0, "published": False, "held": held}
    if head and head["snapshot"].get("extensions", {}).get("cohort_hash") == cohort_hash:
        return {
            "assessed": len(cohort),
            "published": False,
            "held": held,
            "ranked_entries": len(head["snapshot"]["entries"]),
        }
    # Research lists do not require an invented commercial offer or outreach channel.
    conn.execute(
        "INSERT INTO campaigns(id,name) VALUES (%s,'Website problem research') "
        "ON CONFLICT DO NOTHING",
        (CAMPAIGN_ID,),
    )
    snapshot = rank_provisional(
        candidates, run_id=uuid4(), campaign_id=CAMPAIGN_ID, cutoff_at=datetime.now(UTC)
    )
    snapshot.extensions.update(
        cohort_hash=cohort_hash,
        assessed_businesses=len(cohort),
        measured_need_excluded=len(cohort) - len(candidates),
    )
    selected = {entry.prediction_id for entry in snapshot.entries}
    enqueue_rank_publication(
        conn, store, snapshot, [references[p] for p in selected], recipe_sha256=recipe_sha256
    )
    publish_pending(conn, worker, store, source_root=source_root, artifacts=artifacts)
    published = (
        conn.execute(
            "SELECT 1 FROM ranking_runs WHERE id=%s AND status='published'", (snapshot.run_id,)
        ).fetchone()
        is not None
    )
    return {
        "assessed": len(cohort),
        "ranked_entries": len(snapshot.entries),
        "published": bool(published),
        "held": held,
    }


class CountingBackend:
    def __init__(self, backend):
        self.backend, self.calls = backend, 0

    def decide(self, request):
        self.calls += 1
        return self.backend.decide(request)


def score_sites(root, runtime, *, businesses=2, backend=None):
    if not 1 <= businesses <= 12:
        raise ValueError("score batch must be in 1..12")
    config = load_config(root / "config/runtime.toml")
    artifacts = runtime / config.data_directory / "artifacts"
    admin = service_environment(runtime)["BIZDAR_DATABASE_URL"]
    worker_dsn = service_environment(runtime, role="worker")["BIZDAR_DATABASE_URL"]
    counted = CountingBackend(backend or LocalDecisionClient(config.model.base_url, timeout=12))
    with (
        connect(admin) as conn,
        connect(worker_dsn) as worker,
        ArtifactStore(artifacts, storage_policy=config.storage) as store,
    ):
        if not conn.execute(
            "SELECT pg_try_advisory_lock(hashtext('bizdar.site_intelligence'),"
            "hashtext(current_database())) AS acquired"
        ).fetchone()["acquired"]:
            return {"state": "waiting_for_score_worker", "model_calls": 0}
        signature = recipe(root, config)
        model = (
            model_readiness(config)
            if backend is None
            else {"ready": True, "reason": "explicit_backend"}
        )
        from bizdar.discovery.directory_presence import review_records
        from bizdar.discovery.pipeline import crawler_binary
        from bizdar.discovery.readiness import review_sites

        readiness = review_sites(conn, store)
        directory_gaps = review_records(conn, store, root, crawler_binary(root), artifacts)
        gap_inputs = enqueue_directory_gaps(
            conn, store, root, artifacts, signature, limit=businesses
        )
        result = enqueue_sites(conn, store, signature, limit=businesses - gap_inputs["enqueued"])
        result["enqueued"] += gap_inputs["enqueued"]
        result["identity_held"] += gap_inputs["identity_held"]
        result["directory_score_inputs"] = gap_inputs
        result["website_readiness"] = readiness
        result["directory_website_gaps"] = directory_gaps
        JobQueue(worker).reap_expired()
        completed = 0
        for _ in range(businesses if model["ready"] else 0):
            if not run_once(
                worker_dsn, artifacts, counted, storage_policy=config.storage, source_root=root
            ):
                break
            completed += 1
        result.update(
            publish_sites(conn, worker, store, signature, source_root=root, artifacts=artifacts)
        )
        queue = conn.execute(
            "SELECT count(*) FILTER(WHERE status IN ('pending','running')) AS pending,"
            "count(*) FILTER(WHERE status='dead') AS dead FROM jobs WHERE job_type='score'"
        ).fetchone()
        result.update(
            state="waiting_for_model"
            if not model["ready"]
            else "score_work_pending"
            if queue["pending"]
            else "completed",
            model=model,
            score_queue=queue,
            claimed_score_jobs=completed,
            model_calls=counted.calls,
        )
        return result
