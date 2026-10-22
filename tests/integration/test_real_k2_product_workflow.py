"""Opt-in real checkpoint through C's restricted storage and operator interfaces.

All businesses, contact routes, policy declarations and payments are synthetic.
No fetching or sending is performed by this test.
"""

import csv
import io
import json
import os
import shutil
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import uuid4

import pytest
from test_score_worker import (
    test_queued_html_capture_to_real_k2_assessment_and_provisional_rank as _real_score,
)

from bizdar.contracts.api import SalesEvent
from bizdar.contracts.registry import validate_message
from bizdar.features.assess import ServiceAssessment
from bizdar.platform.artifacts import ArtifactStore
from bizdar.platform.exports import preview_export, reviewed_csv
from bizdar.platform.jobs import JobQueue
from bizdar.platform.ranks import enqueue_rank_publication, publish_rank, rank_page
from bizdar.platform.sales import record_sales_event
from bizdar.platform.workflow import (
    AttemptInput,
    CampaignInput,
    EligibilityError,
    OfferInput,
    PolicyInput,
    ReviewInput,
    RouteInput,
    record_workflow,
)

pytestmark = pytest.mark.integration


def test_real_k2_to_restricted_rank_review_export_attempt_and_optout(
    database, runtime_roles, tmp_path, monkeypatch
):
    if not os.environ.get("BIZDAR_MODEL_DIR"):
        pytest.skip("set BIZDAR_MODEL_DIR explicitly for real-K2 product boundary acceptance")
    destination = os.environ.get("BIZDAR_ACCEPTANCE_DIRECTORY")
    score_evidence = tmp_path / "score-evidence"
    monkeypatch.setenv("BIZDAR_ACCEPTANCE_DIRECTORY", str(score_evidence))
    _real_score(database, tmp_path)
    scored = json.loads((score_evidence / "score-worker-real-k2.json").read_text())
    assessment = ServiceAssessment.model_validate(scored["assessment"])
    prediction = assessment.prediction
    snapshot = validate_message("intelligence/rank-snapshot", scored["rank_snapshot"])
    with database.connect() as admin:
        # Complete the synthetic producer's canonical/provenance registration for C.
        admin.execute(
            "UPDATE businesses SET canonical_name=%s,operating_state='active' WHERE id=%s",
            (assessment.packet.canonical_name, prediction.business_id),
        )
        admin.execute(
            "INSERT INTO opportunities(id,business_id,service) VALUES (%s,%s,%s)",
            (prediction.opportunity_id, prediction.business_id, prediction.service),
        )
        for capture in assessment.packet.captures:
            admin.execute(
                "INSERT INTO evidence_artifacts(id,sha256,path,source_url,mime_type,"
                "byte_count,captured_at) "
                "VALUES (%s,%s,%s,%s,%s,%s,%s)",
                (
                    capture.artifact_id,
                    capture.sha256,
                    capture.path,
                    str(capture.source_url),
                    capture.mime_type,
                    capture.byte_count,
                    capture.captured_at,
                ),
            )
        source_record = admin.execute(
            "SELECT id FROM source_records WHERE business_id=%s", (prediction.business_id,)
        ).fetchone()["id"]
    now = datetime.now(UTC)
    actor = "synthetic_acceptance_operator"
    with runtime_roles.connect("operator") as operator:
        offer = OfferInput(
            schema_version="1.0",
            id=uuid4(),
            service="website_repair",
            label="Synthetic repair",
            currency="USD",
            quoted_amount="100.00",
            delivery_commitment="Synthetic test delivery",
        )
        record_workflow(operator, offer, actor=actor)
        record_workflow(
            operator,
            CampaignInput(
                schema_version="1.0",
                id=snapshot.campaign_id,
                name="Synthetic real-K2 integration",
                offer_id=offer.id,
                channel="email",
            ),
            actor=actor,
        )
    with runtime_roles.connect("worker") as worker, ArtifactStore(tmp_path) as store:
        job_id = enqueue_rank_publication(
            worker, store, snapshot, [scored["immutable_result_ref"]], recipe_sha256="d" * 64
        )
        claim = JobQueue(worker).claim("real-k2-product-acceptance", job_types=["rank_refresh"])
        assert claim.job_id == job_id
        assert publish_rank(worker, claim, store) == snapshot.run_id
    with runtime_roles.connect("reader") as reader:
        assert rank_page(reader, snapshot.run_id)["entries"][0]["rank_position"] == 1
    with runtime_roles.connect("operator") as operator:
        route = RouteInput(
            schema_version="1.0",
            id=uuid4(),
            business_id=prediction.business_id,
            channel="email",
            target="Owner@example.org",
            official_domain="example.org",
            recipient_type="corporate",
            language="en",
            source_record_id=source_record,
            evidence_ref="fixture:synthetic-contact",
            verified_at=now - timedelta(minutes=1),
            valid_until=now + timedelta(days=1),
        )
        record_workflow(operator, route, actor=actor)
        record_workflow(
            operator,
            PolicyInput(
                schema_version="1.0",
                id=uuid4(),
                campaign_id=snapshot.campaign_id,
                country="US",
                sender_country="NP",
                recipient_type="corporate",
                channel="email",
                language="en",
                basis="Synthetic test basis, not legal clearance",
                rule_version="synthetic-v1",
                evidence_ref="fixture:policy",
                reviewed_at=now - timedelta(minutes=1),
                valid_until=now + timedelta(days=1),
            ),
            actor=actor,
        )
        review = ReviewInput(
            schema_version="1.0",
            id=uuid4(),
            business_id=prediction.business_id,
            opportunity_id=prediction.opportunity_id,
            campaign_id=snapshot.campaign_id,
            route_id=route.id,
            prediction_id=prediction.prediction_id,
            evidence_ref=scored["immutable_result_ref"],
        )
        record_workflow(operator, review, actor=actor)
        preview = preview_export(operator, snapshot.run_id, [review.id])
        identifier = uuid4()

        def export():
            return reviewed_csv(
                operator,
                export_id=identifier,
                run_id=snapshot.run_id,
                review_ids=[review.id],
                expected_fingerprint=preview["fingerprint"],
                actor=actor,
            )

        rows = list(csv.DictReader(io.StringIO(export().decode())))
        assert len(rows) == 1 and rows[0]["target"] == route.target
        attempt = AttemptInput(
            schema_version="1.0",
            id=uuid4(),
            review_id=review.id,
            attempted_at=datetime.now(UTC),
            evidence_ref="fixture:manual-attempt-no-send",
        )
        record_workflow(operator, attempt, actor=actor)
        receipt_time = datetime.now(UTC)
        payment = SalesEvent(
            schema_version="1.0",
            event_id=uuid4(),
            business_id=prediction.business_id,
            opportunity_id=prediction.opportunity_id,
            attempt_id=attempt.id,
            event_type="payment",
            event_at=receipt_time,
            recorded_at=receipt_time,
            amount="10.00",
            currency="USD",
            evidence_ref="fixture:synthetic-deposit",
            extensions={"synthetic_fixture": True, "bizdar.sales": {"payment_kind": "deposit"}},
        )
        record_sales_event(operator, payment, actor=actor)
        record_sales_event(operator, payment, actor=actor)
        optout_time = datetime.now(UTC)
        record_sales_event(
            operator,
            SalesEvent(
                schema_version="1.0",
                event_id=uuid4(),
                business_id=prediction.business_id,
                event_type="opt_out",
                event_at=optout_time,
                recorded_at=optout_time,
                evidence_ref="fixture:synthetic-optout",
            ),
            actor=actor,
        )
        with pytest.raises(EligibilityError):
            export()
        assert (
            operator.execute(
                "SELECT count(*) AS n FROM sales_events WHERE event_type='payment'"
            ).fetchone()["n"]
            == 1
        )
    if destination:
        output = Path(destination)
        output.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(
            score_evidence / "score-worker-real-k2.json",
            output / "real-k2-product-source-score.json",
        )
        (output / "real-k2-product-workflow.json").write_text(
            json.dumps(
                {
                    "recorded_at": datetime.now(UTC).isoformat(),
                    "synthetic_only": True,
                    "automatic_sending": False,
                    "model_revision": scored["assessment"]["prediction"]["model_revision"],
                    "device": scored["device"],
                    "model_assessment_ref": scored["immutable_result_ref"],
                    "rank_run_id": str(snapshot.run_id),
                    "restricted_rank_publication": True,
                    "reader_pagination": True,
                    "reviewed_export_rows": len(rows),
                    "manual_attempt_recorded": True,
                    "payment_replay_deduplicated": True,
                    "optout_blocks_old_export": True,
                    "purchase_probability": prediction.p_paid_90,
                    "live_discovery_verified": False,
                    "browser_workflow_verified": False,
                    "commercial_revenue_claim": False,
                },
                indent=2,
            )
            + "\n"
        )
