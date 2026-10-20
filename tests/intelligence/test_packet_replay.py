import hashlib
from datetime import UTC, datetime, timedelta
from itertools import permutations
from uuid import UUID

import pytest
from bizdar.evidence.packets import build_packet
from pydantic import HttpUrl

CUTOFF = datetime(2026, 10, 20, tzinfo=UTC)


def capture(document, *, number, url, age=1):
    artifact = document.artifact.model_copy(
        update={
            "artifact_id": UUID(int=number),
            "source_url": HttpUrl(url),
            "captured_at": CUTOFF - timedelta(days=age),
        }
    )
    return document.model_copy(update={"artifact": artifact})


def packet_for(business, documents, **kwargs):
    return build_packet(business, documents, language="en", cutoff_at=CUTOFF, **kwargs)


def test_duplicate_bytes_choose_owned_then_newest_capture_independent_of_order(evidence_factory):
    business, document, _ = evidence_factory()
    documents = [
        capture(document, number=1, url="https://directory.example/entry", age=0),
        capture(document, number=2, url="https://example.org/old", age=3),
        capture(document, number=3, url="https://example.org/current", age=1),
    ]
    business.artifacts = [doc.artifact for doc in documents]
    expected = packet_for(business, documents)
    assert expected.coverage_complete and len(expected.observations) == 1
    assert expected.observations[0].artifact_id == UUID(int=3)
    assert expected.observations[0].first_party
    for order in permutations(documents):
        assert packet_for(business, list(order)) == expected


def test_context_selection_and_fingerprint_are_stable_under_shuffled_inputs(evidence_factory):
    business, first, _ = evidence_factory(text="A" * 400)
    _, second, _ = evidence_factory(text="B" * 400, business_id=business.business_id)
    _, third, _ = evidence_factory(text="C" * 400, business_id=business.business_id)
    documents = [
        capture(first, number=1, url="https://example.org/a", age=3),
        capture(second, number=2, url="https://example.org/b", age=1),
        capture(third, number=3, url="https://directory.example/c", age=0),
    ]
    business.artifacts = [doc.artifact for doc in reversed(documents)]
    expected = packet_for(business, documents, max_chars=400)
    assert expected.observations[0].quote == "B" * 400
    assert not expected.coverage_complete
    assert "packet_context_limit" in expected.missing_fields
    for order in permutations(documents):
        actual = packet_for(business, list(order), max_chars=400)
        assert actual.fingerprint() == expected.fingerprint()


def test_repeated_capture_and_conflicting_extraction_are_rejected(evidence_factory):
    business, document, _ = evidence_factory()
    with pytest.raises(ValueError, match="duplicate document"):
        packet_for(business, [document, document])
    other = capture(document, number=2, url="https://example.org/copy")
    business.artifacts.append(other.artifact)
    changed = other.model_copy(
        update={"text": "different", "text_sha256": hashlib.sha256(b"different").hexdigest()}
    )
    with pytest.raises(ValueError, match="conflicting extraction"):
        packet_for(business, [document, changed])


def test_replay_requires_supported_extractor_and_validates_even_omitted_documents(evidence_factory):
    business, document, _ = evidence_factory(text="X" * 800)
    unsupported = document.model_copy(update={"extractor_version": "invented-v99"})
    with pytest.raises(ValueError, match="extractor version"):
        packet_for(business, [unsupported])
    future = capture(document, number=2, url="https://example.org/future", age=-1)
    business.artifacts.append(future.artifact)
    with pytest.raises(ValueError, match="future"):
        packet_for(business, [document, future], max_chars=400)


def test_stale_duplicate_does_not_hide_incomplete_coverage(evidence_factory):
    business, document, _ = evidence_factory()
    stale = capture(document, number=2, url="https://example.org/stale", age=40)
    business.artifacts.append(stale.artifact)
    result = packet_for(business, [document, stale])
    assert len(result.observations) == 1
    assert not result.coverage_complete and "stale_evidence" in result.missing_fields
