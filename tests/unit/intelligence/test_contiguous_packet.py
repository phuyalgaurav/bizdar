"""v4 groups short lines while preserving complete literal source coverage."""

from datetime import timedelta
from uuid import uuid4

import pytest

from bizdar.evidence.packets import build_packet, validate_packet_spans


def packed(business, documents):
    return build_packet(
        business,
        documents,
        language="en",
        cutoff_at=max(d.artifact.captured_at for d in documents) + timedelta(seconds=1),
        packet_version="evidence-packet-v4",
    )


def test_short_multiline_page_fits_without_dropping_navigation_or_counterevidence(evidence_factory):
    text = "\n".join(f"Section {i}: current business information." for i in range(35))
    text += "\nWe do not want to hire a website provider."
    b, d, _ = evidence_factory(text=text)
    legacy = build_packet(
        b, [d], language="en", cutoff_at=d.artifact.captured_at + timedelta(seconds=1)
    )
    result = packed(b, [d])
    assert not legacy.coverage_complete
    assert result.coverage_complete and len(result.observations) <= 8
    assert "".join(o.quote for o in result.observations) == d.text
    assert "We do not want" in "".join(o.quote for o in result.observations)
    validate_packet_spans(result, [d])


def test_v4_replay_rejects_omitted_final_counterstatement(evidence_factory):
    b, d, _ = evidence_factory(
        text=("Working customer contact and service information. " * 12)
        + "We do not want website work."
    )
    packet = packed(b, [d])
    assert packet.coverage_complete and len(packet.observations) >= 2
    changed = packet.model_copy(update={"observations": packet.observations[:-1]})
    with pytest.raises(ValueError, match="coverage"):
        validate_packet_spans(changed, [d])


@pytest.mark.parametrize("kind", ["too_long", "truncated"])
def test_grouping_does_not_relax_length_or_parser_truncation_gates(evidence_factory, kind):
    b, d, _ = evidence_factory(
        text=(" ".join(f"Distinct source statement {i}: customer route {i}." for i in range(100)))
        if kind == "too_long"
        else "Short source"
    )
    if kind == "truncated":
        d = d.model_copy(update={"truncated": True})
    result = packed(b, [d])
    assert not result.coverage_complete
    with pytest.raises(ValueError, match="coverage"):
        validate_packet_spans(result.model_copy(update={"coverage_complete": True}), [d])


def test_cross_capture_repetition_keeps_both_source_attributions(evidence_factory):
    b, d, _ = evidence_factory(text="Repeated customer path details. " * 20)
    other = d.model_copy(
        update={"artifact": d.artifact.model_copy(update={"artifact_id": uuid4()})}
    )
    b.artifacts.append(other.artifact)
    packet = packed(b, [d, other])
    assert packet.coverage_complete and packet.repeated_spans
    validate_packet_spans(packet, [d, other])
    changed = packet.model_copy(update={"repeated_spans": packet.repeated_spans[:-1]})
    with pytest.raises(ValueError, match="coverage"):
        validate_packet_spans(changed, [d, other])
