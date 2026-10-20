import json
from datetime import UTC, datetime
from pathlib import Path

import pytest
from bizdar.evidence.extract import extract_capture
from bizdar.evidence.packets import EvidencePacket, build_packet, validate_packet_spans
from bizdar.features.assess import AssessmentPolicy, feature_hash

CUTOFF = datetime(2026, 10, 20, tzinfo=UTC)


@pytest.mark.parametrize(
    "html",
    [
        "<p>We do <strong>not</strong> want repair.</p>",
        "<p>We do\n <a href='/x'><em>not</em></a> want repair.</p>",
        "<p>We do <!-- comment -->not want repair.</p>",
    ],
)
def test_inline_markup_preserves_complete_negative_statement(evidence_factory, html):
    business, raw, body = evidence_factory(text=html, mime="text/html")
    document = extract_capture(business.business_id, raw.artifact, body).document
    assert document.text == "We do not want repair."
    packet = build_packet(business, [document], language="en", cutoff_at=CUTOFF)
    assert [item.quote for item in packet.observations] == [document.text]
    validate_packet_spans(packet, [document])


def test_repeated_inline_html_keeps_counterstatement_in_the_model_packet(evidence_factory):
    positive = "We want repair."
    negative = "We do not want repair."
    html = "<p>We <b>want</b> repair.</p>" * 100
    html += "<p>We do <strong>not</strong> want repair.</p>"
    business, raw, body = evidence_factory(text=html, mime="text/html")
    document = extract_capture(business.business_id, raw.artifact, body).document
    packet = build_packet(business, [document], language="en", cutoff_at=CUTOFF)
    assert packet.coverage_complete
    assert [item.quote for item in packet.observations] == [positive, negative]


def test_block_end_breaks_and_table_cells_keep_separate_evidence(evidence_factory):
    html = "<div>first</div>tail<br>third<table><tr><td>fourth</td><td>fifth</td></tr></table>"
    business, raw, body = evidence_factory(text=html, mime="text/html")
    document = extract_capture(business.business_id, raw.artifact, body).document
    assert [line for line in document.text.splitlines() if line] == [
        "first",
        "tail",
        "third",
        "fourth",
        "fifth",
    ]


def test_legacy_v3_html_extraction_and_packet_hashes_replay_unchanged():
    fixture = json.loads(
        (Path(__file__).parents[1] / "fixtures/intelligence/legacy-packet-v3.json").read_text()
    )
    packet = EvidencePacket.model_validate(fixture["packet"])
    artifact = packet.captures[0]
    document = extract_capture(
        packet.business_id,
        artifact,
        fixture["raw_html"].encode(),
        extractor_version="normalized-text-v1",
    ).document
    assert document.model_dump(mode="json") == fixture["document"]
    assert packet.model_dump(mode="json") == fixture["packet"]
    assert packet.fingerprint() == fixture["packet_fingerprint"]
    assert feature_hash(packet, fixture["service"], AssessmentPolicy()) == fixture["feature_hash"]
    validate_packet_spans(packet, [document])
    current = extract_capture(packet.business_id, artifact, fixture["raw_html"].encode()).document
    with pytest.raises(ValueError, match="extractor"):
        validate_packet_spans(packet, [current])


def test_replay_checks_extractor_revision_even_when_plain_text_hash_is_unchanged(evidence_factory):
    business, supplied, body = evidence_factory()
    current = extract_capture(business.business_id, supplied.artifact, body).document
    legacy = extract_capture(
        business.business_id, supplied.artifact, body, extractor_version="normalized-text-v1"
    ).document
    assert current.text_sha256 == legacy.text_sha256
    packet = build_packet(business, [current], language="en", cutoff_at=CUTOFF)
    assert packet.text_extractors == {supplied.artifact.artifact_id: "normalized-text-v2"}
    with pytest.raises(ValueError, match="extractor"):
        validate_packet_spans(packet, [legacy])
    changed = packet.model_dump(mode="json")
    changed["text_extractors"]["00000000-0000-0000-0000-000000000000"] = "normalized-text-v2"
    with pytest.raises(ValueError, match="unknown capture"):
        EvidencePacket.model_validate(changed)


def test_deep_inline_markup_keeps_context_without_recursing(evidence_factory):
    html = "<p>We do " + "<b>" * 2000 + "not" + "</b>" * 2000 + " want repair.</p>"
    business, supplied, body = evidence_factory(text=html, mime="text/html")
    document = extract_capture(business.business_id, supplied.artifact, body).document
    assert document.text == "We do not want repair."
