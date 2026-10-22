from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest

from bizdar.platform.workflow import RouteInput, domain_name


def route(**changes):
    now = datetime.now(UTC)
    return RouteInput(
        **{
            **dict(
                schema_version="1.0",
                id=uuid4(),
                business_id=uuid4(),
                channel="email",
                target="Sales@EXAMPLE.org.",
                official_domain="EXAMPLE.org.",
                recipient_type="corporate",
                language="EN",
                source_record_id=uuid4(),
                evidence_ref="fixture:synthetic-contact",
                verified_at=now,
                valid_until=now + timedelta(days=1),
            ),
            **changes,
        }
    )


def test_contact_canonicalization_preserves_email_local_case_and_hashes_actual_value():
    first = route()
    second = route(target="sales@example.org")
    assert first.target == "Sales@example.org" and first.target_domain == "example.org"
    assert first.language == "en" and first.official_domain == "example.org"
    assert first.contact_hash != second.contact_hash


@pytest.mark.parametrize(
    "value",
    [
        "https://example.org",
        "foo..org",
        "bad-.org",
        "-bad.org",
        "127.0.0.1",
        "localhost",
        "bad domain.org",
        "example.org:443",
    ],
)
def test_noncanonical_or_ambiguous_domains_are_rejected(value):
    with pytest.raises(ValueError):
        domain_name(value)


@pytest.mark.parametrize(
    "changes",
    [
        {"target": "Sales@example.org\n"},
        {"target_domain": "other.org"},
        {"channel": "website_form", "target": "https://user:password@example.org/form"},
        {"channel": "website_form", "target": "https://example.org:8443/form"},
        {"channel": "website_form", "target": "https://example.org/#fragment"},
        {"channel": "phone", "target": "0123456"},
    ],
)
def test_contact_context_cannot_be_omitted_or_disguised(changes):
    with pytest.raises(ValueError):
        route(**changes)


def test_https_route_and_idn_domain_normalize_without_dropping_query_context():
    parsed = route(
        channel="website_form", target="https://EXAMPLE.org:443/contact?department=sales"
    )
    assert parsed.target == "https://example.org/contact?department=sales"
    assert domain_name("b\u00fccher.example") == "xn--bcher-kva.example"
