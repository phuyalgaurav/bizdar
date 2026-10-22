"""Real stored rank/source inputs with explicitly synthetic contact policy and receipts."""

from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from test_rank_publication import cohort as cohort
from test_rank_publication import queued

from bizdar.contracts.api import SuppressionCommand
from bizdar.platform import ranks
from bizdar.platform.jobs import InputConflictError
from bizdar.platform.suppressions import suppress
from bizdar.platform.workflow import (
    AttemptInput,
    CampaignInput,
    EligibilityError,
    OfferInput,
    PolicyInput,
    ReviewInput,
    RouteInput,
    action_eligibility,
    record_workflow,
)

pytestmark = pytest.mark.integration


@pytest.fixture
def workflow(cohort, runtime_roles):
    conn, store, _, cutoff, assessments = cohort
    conn.execute("UPDATE businesses SET operating_state='active'")
    actor = "synthetic_operator"
    now = datetime.now(UTC)
    with runtime_roles.connect("operator") as operator:
        offer = OfferInput(
            schema_version="1.0",
            id=uuid4(),
            service="website_repair",
            label="Synthetic offer",
            currency="USD",
            quoted_amount="100.123456",
            delivery_commitment="Synthetic test commitment",
        )
        record_workflow(operator, offer, actor=actor)
        campaign = CampaignInput(
            schema_version="1.0",
            id=uuid4(),
            name="Synthetic campaign",
            offer_id=offer.id,
            channel="email",
        )
        record_workflow(operator, campaign, actor=actor)
    snapshot, claim = queued(cohort, campaign=campaign.id)
    with runtime_roles.connect("worker") as worker:
        ranks.publish_rank(worker, claim, store)
    prediction = assessments[0].prediction
    source, release, record = uuid4(), uuid4(), uuid4()
    conn.execute(
        "INSERT INTO source_registry(id,name,base_url,policy_status,policy_rule,"
        "license_evidence_ref) "
        "VALUES (%s,'Synthetic source','https://example.org','allowed','test-rule','fixture:license')",
        (source,),
    )
    conn.execute(
        "INSERT INTO source_releases(id,source_id,release_key,manifest_hash,"
        "schema_hash,captured_at) "
        "VALUES (%s,%s,'synthetic',%s,%s,%s)",
        (release, source, "a" * 64, "b" * 64, cutoff),
    )
    conn.execute(
        "INSERT INTO source_records(id,source_release_id,external_id,raw_hash,fields,business_id) "
        "VALUES (%s,%s,'synthetic',%s,'{}',%s)",
        (record, release, "c" * 64, prediction.business_id),
    )
    route = RouteInput(
        schema_version="1.0",
        id=uuid4(),
        business_id=prediction.business_id,
        channel="email",
        target="Sales@Example.org",
        official_domain="example.org",
        recipient_type="corporate",
        language="en",
        source_record_id=record,
        evidence_ref="fixture:contact",
        verified_at=now - timedelta(minutes=1),
        valid_until=now + timedelta(days=1),
    )
    policy = PolicyInput(
        schema_version="1.0",
        id=uuid4(),
        campaign_id=campaign.id,
        country="US",
        sender_country="NP",
        recipient_type="corporate",
        channel="email",
        language="en",
        basis="Synthetic test policy, not real permission",
        rule_version="synthetic-v1",
        evidence_ref="fixture:policy",
        reviewed_at=now - timedelta(minutes=1),
        valid_until=now + timedelta(days=1),
    )
    with runtime_roles.connect("operator") as operator:
        record_workflow(operator, route, actor=actor)
        record_workflow(operator, policy, actor=actor)
    review = ReviewInput(
        schema_version="1.0",
        id=uuid4(),
        business_id=prediction.business_id,
        opportunity_id=prediction.opportunity_id,
        campaign_id=campaign.id,
        route_id=route.id,
        prediction_id=prediction.prediction_id,
        evidence_ref="fixture:review",
    )
    return {
        "cohort": cohort,
        "roles": runtime_roles,
        "actor": actor,
        "source": source,
        "review": review,
        "policy": policy,
        "route": route,
        "snapshot": snapshot,
    }


def test_researched_reviewed_manual_attempt_workflow_is_idempotent(workflow):
    roles = workflow["roles"]
    review = workflow["review"]
    with roles.connect("operator") as operator:
        assert action_eligibility(operator, review)["eligible"] is True
        assert record_workflow(operator, review, actor=workflow["actor"]) == review.id
        record_workflow(operator, review, actor=workflow["actor"])
        attempt = AttemptInput(
            schema_version="1.0",
            id=uuid4(),
            review_id=review.id,
            attempted_at=datetime.now(UTC),
            evidence_ref="fixture:manual-attempt",
        )
        assert record_workflow(operator, attempt, actor=workflow["actor"]) == attempt.id
        record_workflow(operator, attempt, actor=workflow["actor"])
        with pytest.raises(InputConflictError):
            record_workflow(
                operator,
                attempt.model_copy(update={"evidence_ref": "fixture:changed"}),
                actor=workflow["actor"],
            )
        row = operator.execute(
            "SELECT domain,contact_hash,eligibility_snapshot FROM outreach_attempts"
        ).fetchone()
        assert row["domain"] == "example.org"
        assert row["contact_hash"] == workflow["route"].contact_hash
        assert row["eligibility_snapshot"]["eligible"] is True
        assert operator.execute("SELECT count(*) AS n FROM outreach_attempts").fetchone()["n"] == 1


@pytest.mark.parametrize(
    "change,reason",
    [
        ("source_denied", "source_not_currently_admitted"),
        ("source_expired", "source_not_currently_admitted"),
        ("identity_changed", "prediction_identity_language_or_evidence_unresolved"),
        ("closed", "business_not_active"),
        ("paused", "campaign_or_offer_unavailable"),
        ("route_deleted", "contact_unresolved_stale_or_incompatible"),
    ],
)
def test_current_gate_fails_closed_when_stored_state_changes(workflow, change, reason):
    conn = workflow["cohort"][0]
    review = workflow["review"]
    statements = {
        "source_denied": (
            "UPDATE source_registry SET policy_status='denied' WHERE id=%s",
            workflow["source"],
        ),
        "source_expired": (
            "UPDATE source_registry SET policy_valid_until=clock_timestamp()-interval '1 second' "
            "WHERE id=%s",
            workflow["source"],
        ),
        "identity_changed": (
            "UPDATE businesses SET canonical_name='Corrected identity' WHERE id=%s",
            review.business_id,
        ),
        "closed": (
            "UPDATE businesses SET operating_state='closed' WHERE id=%s",
            review.business_id,
        ),
        "paused": ("UPDATE campaigns SET state='paused' WHERE id=%s", review.campaign_id),
        "route_deleted": (
            "UPDATE contact_routes SET status='deleted' WHERE id=%s",
            review.route_id,
        ),
    }
    query, identifier = statements[change]
    conn.execute(query, (identifier,))
    result = action_eligibility(conn, review)
    assert result["eligible"] is False and reason in result["reasons"]
    with workflow["roles"].connect("operator") as operator:
        with pytest.raises(EligibilityError):
            record_workflow(operator, review, actor=workflow["actor"])


@pytest.mark.parametrize("scope", ["business", "account", "campaign", "domain", "contact"])
def test_all_suppression_scopes_block_actions_after_review(workflow, scope):
    review = workflow["review"]
    with workflow["roles"].connect("operator") as operator:
        record_workflow(operator, review, actor=workflow["actor"])
        targets = {
            "business": str(review.business_id),
            "account": str(review.business_id),
            "campaign": str(review.campaign_id),
            "domain": "example.org",
            "contact": workflow["route"].contact_hash,
        }
        suppress(
            operator,
            SuppressionCommand(
                schema_version="1.0",
                suppression_id=uuid4(),
                scope=scope,
                target_key=targets[scope],
                reason="Synthetic opt-out",
                effective_at=datetime.now(UTC),
            ),
            actor=workflow["actor"],
        )
        result = action_eligibility(operator, review)
        assert result["eligible"] is False and "suppressed" in result["reasons"]
        attempt = AttemptInput(
            schema_version="1.0",
            id=uuid4(),
            review_id=review.id,
            attempted_at=datetime.now(UTC),
            evidence_ref="fixture:attempt",
        )
        with pytest.raises(EligibilityError):
            record_workflow(operator, attempt, actor=workflow["actor"])
        assert operator.execute("SELECT count(*) AS n FROM outreach_attempts").fetchone()["n"] == 0


@pytest.mark.parametrize("mode", ["expired", "language", "recipient", "country", "replaced"])
def test_unknown_expired_or_changed_policy_invalidates_review(workflow, mode):
    policy = workflow["policy"]
    review = workflow["review"]
    now = datetime.now(UTC)
    changes = {"id": uuid4(), "reviewed_at": now - timedelta(days=2)}
    changes.update(
        {
            "expired": {"valid_until": now - timedelta(days=1)},
            "language": {"language": "ne"},
            "recipient": {"recipient_type": "sole_trader"},
            "country": {"country": "CA"},
            "replaced": {"rule_version": "synthetic-v2"},
        }[mode]
    )
    with workflow["roles"].connect("operator") as operator:
        record_workflow(operator, review, actor=workflow["actor"])
        record_workflow(operator, policy.model_copy(update=changes), actor=workflow["actor"])
        attempt = AttemptInput(
            schema_version="1.0",
            id=uuid4(),
            review_id=review.id,
            attempted_at=datetime.now(UTC),
            evidence_ref="fixture:attempt",
        )
        with pytest.raises(EligibilityError):
            record_workflow(operator, attempt, actor=workflow["actor"])


def test_unknown_ids_and_legacy_unreviewed_rows_do_not_become_eligible(workflow):
    review = workflow["review"].model_copy(update={"business_id": uuid4(), "route_id": uuid4()})
    result = action_eligibility(workflow["cohort"][0], review)
    assert result["eligible"] is False


def test_manual_attempt_cannot_pretend_to_have_followed_a_later_review(workflow):
    with workflow["roles"].connect("operator") as operator:
        record_workflow(operator, workflow["review"], actor=workflow["actor"])
        prior = AttemptInput(
            schema_version="1.0",
            id=uuid4(),
            review_id=workflow["review"].id,
            attempted_at=datetime.now(UTC) - timedelta(days=1),
            evidence_ref="fixture:prior-attempt",
        )
        with pytest.raises(ValueError, match="workflow input"):
            record_workflow(operator, prior, actor=workflow["actor"])
        assert operator.execute("SELECT count(*) AS n FROM outreach_attempts").fetchone()["n"] == 0


@pytest.mark.parametrize(
    "cohort",
    [{"cutoff_days": 35, "max_age_days": 90}, {"cutoff_days": 35, "max_age_days": 30}],
    indirect=True,
)
def test_evidence_freshness_uses_the_captured_packet_expiry(workflow, cohort):
    declared_age = cohort[4][0].packet.max_age_days
    result = action_eligibility(cohort[0], workflow["review"])
    assert result["eligible"] is (declared_age == 90)
    if declared_age == 30:
        assert "prediction_identity_language_or_evidence_unresolved" in result["reasons"]
