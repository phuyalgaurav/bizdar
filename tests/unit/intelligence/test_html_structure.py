from datetime import UTC, datetime
from uuid import uuid4

import pytest

from bizdar.evidence.extract import extract_capture, extract_document, validate_html_structure
from bizdar.evidence.html_structure import HtmlStructure
from bizdar.evidence.packets import build_packet
from bizdar.features.assess import assess_service, validate_assessment

pytest.importorskip("bs4")
CUTOFF = datetime(2026, 10, 20, tzinfo=UTC)


def interpret(evidence_factory, text, mime="text/html"):
    business, raw, body = evidence_factory(text=text, mime=mime)
    return business, extract_capture(business.business_id, raw.artifact, body), body


def test_static_source_counts_and_private_attribute_values_are_not_copied(evidence_factory):
    html = """<html lang=" ne "><head><title> Café\nShop </title><title>Other</title>
    <meta name="VIEWPORT" content="width=device-width"><script src="http://127.0.0.1:1/private"></script>
    <script>throw new Error("DO_NOT_COPY_SCRIPT"); const x="<form>";</script></head><body>
    <h1>Business</h1><form action="http://127.0.0.1:1/private">
    <input type="PASSWORD" value="DO_NOT_COPY_VALUE"></form>
    <template><form>Hidden inert text</form></template><img src="http://127.0.0.1:1/private">
    <img alt=""><img alt="Logo"><a href="http://127.0.0.1:1/private">Contact</a></body></html>"""
    business, result, body = interpret(evidence_factory, html)
    facts = result.html_structure
    assert facts.first_title_text == "Café Shop" and facts.first_html_lang == "ne"
    assert facts.source_title_elements == 2 and facts.source_viewport_meta == 1
    assert facts.source_forms == 2 and facts.source_password_inputs == 1
    assert facts.source_images == 3
    assert facts.images_without_alt_attribute == facts.images_with_empty_alt == 1
    assert facts.source_scripts == 2 and facts.scripts_with_src_attribute == 1
    assert facts.source_anchors == facts.source_h1_elements == 1
    assert "DO_NOT_COPY" not in result.model_dump_json()
    assert "Hidden inert text" not in result.document.text
    assert result.document == extract_document(business.business_id, facts.artifact, body)
    validate_html_structure(facts, body)


def test_empty_html_has_observed_zero_counts_and_missing_metadata(evidence_factory):
    _, result, _ = interpret(evidence_factory, "")
    assert result.document.text == ""
    assert result.html_structure.first_title_text is None
    assert result.html_structure.first_html_lang is None
    assert result.html_structure.source_forms == result.html_structure.source_viewport_meta == 0


def test_plain_text_has_unavailable_html_measurements_not_zero_defaults(evidence_factory):
    _, result, _ = interpret(evidence_factory, "<form>literal plain text</form>", "text/plain")
    assert result.html_structure is None
    assert result.document.text == "<form>literal plain text</form>"


def test_large_title_and_language_are_bounded_with_explicit_truncation(evidence_factory):
    _, result, body = interpret(
        evidence_factory, '<html lang="' + "a" * 100 + '"><title>' + "T" * 700 + "</title></html>"
    )
    assert result.html_structure.first_title_text == "T" * 500
    assert result.html_structure.title_truncated
    assert result.html_structure.first_html_lang == "a" * 64
    assert result.html_structure.language_truncated
    validate_html_structure(result.html_structure, body)


def test_replay_rejects_plausible_but_changed_counts_or_parser_runtime(evidence_factory):
    _, result, body = interpret(evidence_factory, "<title>Business</title><form></form>")
    for update in ({"source_forms": 2}, {"parser_runtime": "different-environment"}):
        changed = result.html_structure.model_copy(update=update)
        with pytest.raises(ValueError, match="replayed source/runtime"):
            validate_html_structure(changed, body)
    with pytest.raises(ValueError, match="checksum"):
        validate_html_structure(result.html_structure, body + b"changed")


@pytest.mark.parametrize(
    "update",
    [
        {"source_images": 0, "images_without_alt_attribute": 1},
        {"source_scripts": 0, "scripts_with_src_attribute": 1},
        {"source_forms": True},
        {"source_title_elements": 0},
        {"title_truncated": True},
    ],
)
def test_saved_structure_rejects_inconsistent_counts_and_truncation(evidence_factory, update):
    _, result, _ = interpret(evidence_factory, "<title>Business</title>")
    data = result.html_structure.model_dump(mode="json")
    data.update(update)
    with pytest.raises(ValueError):
        HtmlStructure.model_validate(data)


def test_diagnostics_are_bound_to_manifest_but_do_not_invent_need_or_intent(
    evidence_factory, backend
):
    business, result, _ = interpret(
        evidence_factory, "<p>Our website contact form is broken. We request repair.</p>"
    )
    packet = build_packet(business, [result.document], language="en", cutoff_at=CUTOFF)
    plain = assess_service(
        packet, service="website_repair", opportunity_id=uuid4(), backend=backend
    )
    measured = assess_service(
        packet,
        service="website_repair",
        opportunity_id=uuid4(),
        backend=backend,
        html_structure=[result.html_structure],
    )
    assert plain.prediction.feature_hash == measured.prediction.feature_hash
    assert plain.raw_decision == measured.raw_decision
    assert plain.prediction.severity == measured.prediction.severity
    assert measured.html_structure[0].source_viewport_meta == 0
    assert measured.prediction.p_paid_90 is None
    assert "html_structure" not in plain.model_dump(mode="json")
    validate_assessment(measured)
    foreign = result.html_structure.model_copy(
        update={
            "artifact": result.html_structure.artifact.model_copy(update={"artifact_id": uuid4()})
        }
    )
    with pytest.raises(ValueError, match="capture manifest"):
        assess_service(
            packet,
            service="website_repair",
            opportunity_id=uuid4(),
            backend=backend,
            html_structure=[foreign],
        )
    tampered = measured.model_copy(update={"html_structure": [foreign]})
    with pytest.raises(ValueError, match="capture manifest"):
        validate_assessment(tampered)


def test_explicit_collection_cannot_silently_omit_an_html_capture(evidence_factory, backend):
    business, result, _ = interpret(evidence_factory, "<p>Business text.</p>")
    packet = build_packet(business, [result.document], language="en", cutoff_at=CUTOFF)
    with pytest.raises(ValueError, match="exactly the HTML capture manifest"):
        assess_service(
            packet,
            service="website_repair",
            opportunity_id=uuid4(),
            backend=backend,
            html_structure=[],
        )
    assert backend.calls == 0
