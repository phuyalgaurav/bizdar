"""Site-wide placeholders are distinct from feature announcements and operational sites."""

import hashlib
from datetime import UTC, datetime
from uuid import uuid4

import pytest

from bizdar.contracts.acquisition import EvidenceArtifact
from bizdar.discovery.readiness import evaluate


def artifact(body, url="https://example.com/"):
    sha = hashlib.sha256(body).hexdigest()
    return EvidenceArtifact(
        artifact_id=uuid4(),
        sha256=sha,
        path=f"sha256/{sha[:2]}/{sha}",
        source_url=url,
        captured_at=datetime.now(UTC),
        mime_type="text/html",
        byte_count=len(body),
    )


@pytest.mark.parametrize(
    "case",
    [
        "site_placeholder",
        "feature_copy",
        "operational_links",
        "large_site",
        "hidden_heading",
        "foreign_product",
        "contact_page",
        "generic_thin_site",
        "social_and_phone",
        "invalid_link",
        "working_form",
        "app_button",
        "embedded_product",
        "hidden_service_link",
        "fragment_product_route",
        "script_product_route",
    ],
)
def test_only_small_site_wide_placeholders_become_review_leads(case):
    body = (
        "<title>Example Business</title><h1>Coming Soon</h1>"
        "<p>Example Business Inc. A new website is taking shape.</p>"
    )
    url = "https://example.com/"
    if case == "feature_copy":
        body = (
            "<h1>Example Business</h1><p>Our rewards feature is coming soon. "
            "Order our products today.</p><h2>Coming Soon</h2>"
        )
    if case == "operational_links":
        body += '<a href="/services">Our Services</a>'
    if case == "invalid_link":
        body += '<a href="https://[">Unknown destination</a>'
    if case == "working_form":
        body += '<form action="/apply"><input name="service"><button>Apply</button></form>'
    if case == "app_button":
        body += '<button onclick="openApp()">Open app</button>'
    if case == "embedded_product":
        body += '<iframe src="https://app.example.com/"></iframe>'
    if case == "hidden_service_link":
        body += '<nav hidden><a href="/services">Our services</a></nav>'
    if case == "fragment_product_route":
        body += '<a href="#products">Our products</a>'
    if case == "script_product_route":
        body += '<a href="javascript:openApp()">Open product</a>'
    if case == "large_site":
        body += "<p>" + ("Working products and services. " * 100) + "</p>"
    if case == "hidden_heading":
        body = body.replace("<h1>", "<h1 hidden>")
    if case == "foreign_product":
        body += '<a href="https://apps.example.com/product">Get the app</a>'
    if case == "contact_page":
        url += "contact/"
    if case == "generic_thin_site":
        body = "<h1>Example Business</h1><p>Visit or call us for business hours.</p>"
    if case == "social_and_phone":
        body += (
            '<a href="tel:5192172389">Call us</a>'
            '<a href="https://facebook.com/example">Facebook</a>'
        )
    raw = body.encode()
    result = evaluate(artifact(raw, url), raw)
    assert bool(result) == (case in {"site_placeholder", "social_and_phone"})


def test_capture_must_match_immutable_bytes():
    body = b"<h1>Coming Soon</h1><p>Example Business Inc.</p>"
    with pytest.raises(ValueError, match="checksum"):
        evaluate(artifact(body), body + b"changed")


@pytest.mark.parametrize("markup", ["p", "div", "span"])
def test_short_explicit_website_notice_does_not_depend_on_heading_markup(markup):
    raw = (
        "<title>Example Business</title><h1>Example Business</h1>"
        f"<{markup}>The website is under construction. Please do visit us later!</{markup}>"
    ).encode()
    result = evaluate(artifact(raw), raw)
    assert result and result["version"] == "website-readiness-review-v3"
    assert result["quote"] == "The website is under construction. Please do visit us later!"


def test_standalone_construction_notice_needs_website_return_context():
    raw = (
        b"<title>Example Towing Inc.</title><p>UNDER CONSTRUCTION</p>"
        b"<p>Sorry for the inconvenience - check back soon for the latest updates "
        b"from Example Towing Inc.</p><a href='tel:5192172389'>Call us</a>"
    )
    assert evaluate(artifact(raw), raw)["quote"] == "UNDER CONSTRUCTION"


@pytest.mark.parametrize(
    "extra",
    [
        "<a href='/services'>Services</a>",
        "<form><input name='order'><button>Order</button></form>",
        "<iframe src='https://app.example.com/'></iframe>",
        "<button onclick='book()'>Book</button>",
        "<nav hidden><a href='/products'>Products</a></nav>",
    ],
)
def test_body_notices_preserve_operational_counterevidence(extra):
    raw = (
        "<title>Example Business</title><div>The website is under construction.</div>" + extra
    ).encode()
    assert evaluate(artifact(raw), raw) is None


@pytest.mark.parametrize(
    "body",
    [
        "<div>Our new rewards feature is under construction.</div>",
        "<p>Coming soon</p><p>Order our products today.</p>",
        "<p>UNDER CONSTRUCTION</p><p>Our new housing development is taking shape.</p>",
        "<div hidden>The website is under construction.</div>",
        "<div aria-hidden='true'>The website is under construction.</div>",
        "<p>Our construction site is open for business.</p>",
    ],
)
def test_body_feature_announcements_and_hidden_notices_are_not_website_gaps(body):
    raw = ("<title>Example Business</title><h1>Example Business</h1>" + body).encode()
    assert evaluate(artifact(raw), raw) is None


def test_body_notice_fallback_remains_shorter_than_heading_rule():
    raw = (
        "<title>Example Business</title><div>The website is under construction.</div>"
        "<p>" + "Substantive current business information. " * 10 + "</p>"
    ).encode()
    assert evaluate(artifact(raw), raw) is None
