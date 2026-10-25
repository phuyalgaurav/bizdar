"""Identity must use retained first-party captures and independent registry contact evidence."""

import hashlib
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest

from bizdar.contracts.acquisition import EvidenceArtifact
from bizdar.discovery.identity import name_matches, trading_names, verify_site_identity

NOW = datetime(2026, 10, 21, 12, tzinfo=UTC)


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        ("2741551 ONTARIO INC.", []),
        ("Ontario Well Drilling Services", []),
        ("12345 Ontario Inc. o/a Upper Grand Plumbing", ["Upper Grand Plumbing"]),
        ("The Pump Shop", ["The Pump Shop"]),
        (
            "Legal Name: 12345 ONTARIO INC., Operating Name: Upper Grand Plumbing, Grand Pumps",
            ["Upper Grand Plumbing", "Grand Pumps"],
        ),
        ("１２３４５ Ontario Limited", []),
    ],
)
def test_unverifiable_numbered_or_generic_names_do_not_start_search(name, expected):
    assert trading_names(name) == expected


def check(
    html,
    *,
    name="12345 Ontario Inc. o/a Upper Grand Plumbing Solutions",
    phone="(519) 217-2389",
    url="https://example.com/",
    at=NOW,
    registry_website=None,
    policy_version="registry-site-identity-v2",
):
    body = html.encode()
    sha = hashlib.sha256(body).hexdigest()
    artifact = EvidenceArtifact(
        artifact_id=uuid4(),
        sha256=sha,
        path=f"sha256/{sha[:2]}/{sha}",
        source_url=url,
        captured_at=at,
        mime_type="text/html",
        byte_count=len(body),
    )
    return verify_site_identity(
        business_id=uuid4(),
        source_record_id=uuid4(),
        registry_artifact_id=uuid4(),
        name=name,
        country="CA",
        phone=phone,
        artifact=artifact,
        body=body,
        now=NOW,
        registry_website=registry_website,
        policy_version=policy_version,
    )


def test_first_party_name_and_full_registry_phone_are_both_required():
    good = (
        '<meta property="og:site_name" content="Upper Grand Plumbing Solutions">'
        "<p>Call +1 519-217-2389</p>"
    )
    assert check(good).outcome == "verified"
    assert check(good, phone="(519) 217-2388").outcome == "unresolved"
    assert check(good.replace("Upper Grand", "Lower Grand")).outcome == "unresolved"
    assert check(good, url="https://yellowpages.ca/listing").outcome == "unresolved"
    assert check(good, at=NOW - timedelta(days=8)).outcome == "unresolved"
    assert check(good, at=NOW + timedelta(seconds=1)).outcome == "unresolved"


def test_directory_heading_or_generic_name_and_phone_do_not_establish_ownership():
    directory = (
        "<title>Upper Grand Plumbing Solutions profile</title>"
        "<h1>Upper Grand Plumbing Solutions</h1><p>519-217-2389</p>"
        "<footer>© 2026 Some Directory</footer>"
    )
    assert check(directory).outcome == "unresolved"
    assert not name_matches("Ontario Plumbing Services", "Ontario Plumbing Services")
    assert not name_matches("12345 Ontario Inc.", "12345 Ontario Inc.")
    assert not name_matches(
        "Blue Oak Plumbing Water Well Drilling Services",
        "Red Oak Plumbing Water Well Drilling Services",
    )


def test_structured_organization_must_declare_its_own_root_url():
    template = (
        '<script type="application/ld+json">{"@type":"Plumber",'
        '"name":"Upper Grand Plumbing Solutions","url":"%s"}</script>'
        "<p>519-217-2389</p>"
    )
    assert check(template % "https://example.com/").outcome == "verified"
    assert check(template % "https://other.example.com/").outcome == "unresolved"
    assert check(template % "https://example.com/listing/company").outcome == "unresolved"
    assert check(template % "javascript://example.com/").outcome == "unresolved"
    assert check(template % "https://example.com:bad/").outcome == "unresolved"
    assert check(template % "https://user:pass@example.com/").outcome == "unresolved"


def test_hidden_script_phone_and_parked_copy_cannot_verify_identity():
    ownership = '<meta property="og:site_name" content="Upper Grand Plumbing Solutions">'
    assert check(ownership + '<script>var phone="519-217-2389";</script>').outcome == "unresolved"
    assert (
        check(ownership + "<p>This domain is for sale. Call 519-217-2389</p>").outcome
        == "unresolved"
    )
    assert (
        check(ownership + '<a href="tel:+15192172389">Call our business</a>').outcome == "verified"
    )


def test_checksum_failure_is_not_an_identity_abstention():
    body = b"original"
    sha = hashlib.sha256(body).hexdigest()
    a = EvidenceArtifact(
        artifact_id=uuid4(),
        sha256=sha,
        path=f"sha256/{sha[:2]}/{sha}",
        source_url="https://example.com/",
        captured_at=NOW,
        mime_type="text/html",
        byte_count=len(body),
    )
    with pytest.raises(ValueError, match="checksum"):
        verify_site_identity(
            business_id=uuid4(),
            source_record_id=uuid4(),
            registry_artifact_id=uuid4(),
            name="Upper Grand",
            country="CA",
            phone="5192172389",
            artifact=a,
            body=b"changed!",
            now=NOW,
        )


def test_registry_listed_website_plus_owned_name_verifies_without_phone():
    body = '<meta property="og:site_name" content="Upper Grand Plumbing Solutions">'
    result = check(body, phone="", registry_website="https://example.com/")
    assert result.outcome == "verified"
    assert result.reasons == ["registry_website_and_owned_name_match"]
    assert result.phone_quote is None
    assert (
        check(
            "<title>Upper Grand Plumbing Solutions | Contact</title>",
            phone="",
            registry_website="https://example.com/",
        ).outcome
        == "verified"
    )
    assert check(body, phone="", registry_website="https://other.example/").outcome == "unresolved"
    assert (
        check(
            "<p>Upper Grand Plumbing Solutions</p>",
            phone="",
            registry_website="https://example.com/",
        ).outcome
        == "unresolved"
    )


def test_legacy_identity_replays_phone_requirement_and_coming_soon_hold():
    body = '<meta property="og:site_name" content="Upper Grand Plumbing Solutions">'
    assert (
        check(
            body,
            phone="",
            registry_website="https://example.com/",
            policy_version="registry-site-identity-v1",
        ).outcome
        == "unresolved"
    )
    placeholder = body + "<p>Website coming soon. Call 519-217-2389.</p>"
    assert check(placeholder, registry_website="https://example.com/").outcome == "verified"
    assert check(placeholder, policy_version="registry-site-identity-v1").outcome == "unresolved"
    assert (
        check(body + "<p>Buy this domain</p>", registry_website="https://example.com/").outcome
        == "unresolved"
    )
