import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import UUID, uuid4

import pytest
from bizdar.evidence.packets import EvidencePacket, build_packet, validate_packet_spans
from bizdar.features.assess import AssessmentPolicy, assess_service, feature_hash
from pydantic import HttpUrl

CUTOFF = datetime(2026, 10, 20, tzinfo=UTC)


def packet(business, documents):
    return build_packet(business, documents, language="en", cutoff_at=CUTOFF)


def test_legacy_packet_serialization_and_saved_feature_hash_remain_unchanged():
    fixture = json.loads(
        (Path(__file__).parents[1] / "fixtures/intelligence/legacy-packet-v2.json").read_text()
    )
    saved = EvidencePacket.model_validate(fixture["packet"])
    assert saved.model_dump(mode="json") == fixture["packet"]
    assert saved.fingerprint() == fixture["packet_fingerprint"]
    assert (
        feature_hash(saved, fixture["service"], AssessmentPolicy(**fixture["assessment_policy"]))
        == fixture["feature_hash"]
    )


def test_repeated_page_text_no_longer_exhausts_context(evidence_factory, backend):
    statement = "The website returns HTTP 503. The owner requests repair."
    business, document, _ = evidence_factory(text="\n".join([statement] * 100))
    result = packet(business, [document])
    assert result.coverage_complete and len(result.observations) == 1
    assert result.observations[0].quote == statement
    assert result.repeated_spans == []  # Same capture is still only one originating source.
    validate_packet_spans(result, [document])
    assessed = assess_service(
        result, service="website_repair", opportunity_id=uuid4(), backend=backend
    )
    assert backend.calls == 1 and assessed.prediction.p_paid_90 is None


def test_exact_quote_dedup_preserves_cross_capture_sources_and_literal_offsets(evidence_factory):
    statement = "Our website is broken."
    business, first, _ = evidence_factory(text=statement)
    _, second, _ = evidence_factory(
        text="Another page header\n" + statement, business_id=business.business_id
    )
    second.artifact = second.artifact.model_copy(update={"captured_at": CUTOFF - timedelta(days=2)})
    business.artifacts.append(second.artifact)
    result = packet(business, [second, first])
    assert result.coverage_complete and len(result.observations) == 2
    observation = next(item for item in result.observations if item.quote == statement)
    assert observation.artifact_id == first.artifact.artifact_id
    assert len(result.repeated_spans) == 1
    repeat = result.repeated_spans[0]
    assert repeat.observation_id == observation.observation_id
    assert repeat.artifact_id == second.artifact.artifact_id
    assert second.text[repeat.start : repeat.end] == statement
    validate_packet_spans(result, [first, second])
    assert packet(business, [first, second]) == result


def test_all_eight_captures_are_retained_without_duplicate_evidence_votes(evidence_factory):
    business, original, _ = evidence_factory(text="A literal statement.")
    documents = [
        original.model_copy(
            update={
                "artifact": original.artifact.model_copy(
                    update={
                        "artifact_id": UUID(int=i),
                        "source_url": HttpUrl(f"https://example.org/page-{i}"),
                    }
                )
            }
        )
        for i in range(1, 9)
    ]
    business.artifacts = [item.artifact for item in documents]
    result = packet(business, documents)
    assert len(result.captures) == 8 and len(result.observations) == 1
    assert len(result.repeated_spans) == 7
    validate_packet_spans(result, documents)
    business.artifacts.append(original.artifact)
    with pytest.raises(ValueError, match="eight captures"):
        packet(business, [*documents, original])


def test_counterevidence_is_never_deduplicated_with_a_positive_claim(evidence_factory):
    positive, negative = "We want website repair.", "We do not want website repair."
    business, document, _ = evidence_factory(text="\n".join([positive] * 100 + [negative]))
    result = packet(business, [document])
    assert result.coverage_complete
    assert [item.quote for item in result.observations] == [positive, negative]
    business, document, _ = evidence_factory(
        text="\n".join(f"Fact {i}: " + "x" * 300 for i in range(10))
    )
    limited = packet(business, [document])
    assert not limited.coverage_complete and "packet_context_limit" in limited.missing_fields


@pytest.mark.parametrize(
    "change",
    [
        "hash",
        "url",
        "ownership",
        "captured",
        "missing_manifest",
        "future_manifest",
        "unknown_policy",
    ],
)
def test_observations_must_match_manifest_and_first_party_identity(evidence_factory, change):
    business, document, _ = evidence_factory()
    data = packet(business, [document]).model_dump(mode="json")
    observation = data["observations"][0]
    if change == "hash":
        observation["artifact_sha256"] = "0" * 64
    elif change == "url":
        observation["source_url"] = "https://other.example/"
    elif change == "ownership":
        observation["first_party"] = False
    elif change == "captured":
        observation["captured_at"] = CUTOFF.isoformat()
    elif change == "missing_manifest":
        data["captures"] = []
    elif change == "future_manifest":
        data["captures"][0]["captured_at"] = (CUTOFF + timedelta(days=1)).isoformat()
    elif change == "unknown_policy":
        data["policy_version"] = "invented-policy"
    with pytest.raises(ValueError):
        EvidencePacket.model_validate(data)


def test_span_replay_rejects_changed_quote_even_when_lengths_match(evidence_factory):
    business, document, _ = evidence_factory()
    result = packet(business, [document])
    changed = result.model_copy(deep=True)
    changed.observations[0].quote = "X" * len(changed.observations[0].quote)
    with pytest.raises(ValueError, match="normalized source text"):
        validate_packet_spans(changed, [document])
    with pytest.raises(ValueError, match="every capture document"):
        validate_packet_spans(result, [])


def test_repeated_span_replay_rejects_shifted_or_unbound_source(evidence_factory):
    business, first, _ = evidence_factory(text="Repeated quote.")
    _, second, _ = evidence_factory(
        text="Prefix\nRepeated quote.", business_id=business.business_id
    )
    business.artifacts.append(second.artifact)
    result = packet(business, [first, second])
    changed = result.model_copy(deep=True)
    changed.repeated_spans[0].start += 1
    changed.repeated_spans[0].end += 1
    with pytest.raises(ValueError, match="normalized source text"):
        validate_packet_spans(changed, [first, second])
    changed = result.model_dump(mode="json")
    changed["repeated_spans"][0]["artifact_id"] = str(uuid4())
    with pytest.raises(ValueError, match="provenance"):
        EvidencePacket.model_validate(changed)
