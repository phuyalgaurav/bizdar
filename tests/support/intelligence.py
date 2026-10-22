import hashlib
import math
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest

from bizdar.contracts.acquisition import BusinessEvidence, EvidenceArtifact
from bizdar.evidence.packets import TextDocument, build_packet
from bizdar.features.assess import assess_service
from bizdar.models.decisions import DecisionAnswer, DecisionResponse


class ScriptedBackend:
    """Explicit test double for boundary failures, never model-quality evidence."""

    device, dtype, max_tokens = "cpu", "float32", 2048

    def __init__(self, **answers):
        self.answers = {
            "support": "supported",
            "severity": "3",
            "intent": "explicit_request",
            "evidence": "obs_0",
            "field": "website",
            **answers,
        }
        self.calls = 0

    def decide(self, request):
        self.calls += 1
        answers = {}
        for key, question in request.questions.items():
            keys = question.option_keys()
            selected = self.answers.get(key, keys[0])
            if selected not in keys:
                selected = "unknown" if "unknown" in keys else keys[0]
            distribution = {
                option: 0.99 if option == selected else 0.01 / (len(keys) - 1) for option in keys
            }
            answers[key] = DecisionAnswer(
                probabilities=distribution,
                selected=selected,
                temperature_scaled_logits=[math.log(value) for value in distribution.values()],
            )
        return DecisionResponse(
            answers=answers, input_tokens=100, latency_ms=1, device="cpu", dtype="float32"
        )


@pytest.fixture
def backend():
    return ScriptedBackend()


@pytest.fixture
def evidence_factory():
    def factory(
        text="Our website contact form is broken. We want to hire a repair provider.",
        business_id=None,
        captured_at=None,
        identity="verified",
        mime="text/plain",
    ):
        body = text.encode()
        captured = captured_at or datetime(2026, 10, 20, tzinfo=UTC) - timedelta(days=1)
        digest = hashlib.sha256(body).hexdigest()
        artifact = EvidenceArtifact(
            artifact_id=uuid4(),
            sha256=digest,
            path=f"sha256/{digest[:2]}/{digest}",
            source_url="https://example.org/contact",
            captured_at=captured,
            mime_type=mime,
            byte_count=len(body),
        )
        business = BusinessEvidence(
            schema_version="1.0",
            business_id=business_id or uuid4(),
            canonical_name="Synthetic Business",
            country="US",
            identity_state=identity,
            official_url="https://example.org" if identity == "verified" else None,
            identity_evidence_refs=[uuid4(), uuid4()] if identity == "verified" else [],
            artifacts=[artifact],
            missing_fields=[],
        )
        document = TextDocument(
            business_id=business.business_id, artifact=artifact, text=text, text_sha256=digest
        )
        return business, document, body

    return factory


@pytest.fixture
def assessment_factory(evidence_factory):
    def factory(*, severity="3", intent="explicit_request", business_id=None, captured_at=None):
        business, doc, _ = evidence_factory(business_id=business_id, captured_at=captured_at)
        packet = build_packet(
            business, [doc], language="en", cutoff_at=datetime(2026, 10, 20, tzinfo=UTC)
        )
        return assess_service(
            packet,
            service="website_repair",
            opportunity_id=uuid4(),
            backend=ScriptedBackend(severity=severity, intent=intent),
        )

    return factory
