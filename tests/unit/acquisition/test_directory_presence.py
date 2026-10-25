"""Explicit directory declarations require one scoped business identity and field."""

import hashlib
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest

from bizdar.contracts.acquisition import EvidenceArtifact
from bizdar.discovery.daily import DailyOptions, cycle_delay
from bizdar.discovery.directory_presence import listing

ROW = {
    "canonical_name": "Synthetic Plumbing Inc.",
    "country": "CA",
    "fields": {"normalized": {"business_phone": "5192172389"}},
}
BODY = """<h1>Synthetic Plumbing</h1><dl class="vcard">
<dt>Name:</dt><dd>Synthetic Plumbing</dd>
<dt>Province:</dt><dd><abbr class="country-name" title="Canada">CA</abbr></dd>
<dt>Telephone:</dt><dd><abbr title="+15192172389">(519) 217-2389</abbr></dd>
<dt>Fax:</dt><dd>n/a</dd><dt>Website URL:</dt><dd class="url"><em>n/a</em></dd></dl>"""


def artifact(body, **changes):
    digest = hashlib.sha256(body).hexdigest()
    return EvidenceArtifact.model_validate(
        dict(
            artifact_id=uuid4(),
            sha256=digest,
            path=f"sha256/{digest[:2]}/{digest}",
            source_url="https://www.ibegin.com/directory/ca/ontario/city/synthetic/",
            mime_type="text/html",
            byte_count=len(body),
            captured_at=datetime.now(UTC),
            **changes,
        )
    )


def test_explicit_website_field_is_not_confused_with_other_missing_fields():
    body = BODY.encode()
    result = listing(ROW, artifact(body), body)
    assert result == {"state": "missing", "quote": "Website URL: n/a", "name": "Synthetic Plumbing"}
    body = BODY.replace(
        '<dd class="url"><em>n/a</em></dd>', '<dd><a href="https://example.com/">Website</a></dd>'
    ).encode()
    assert listing(ROW, artifact(body), body)["state"] == "website"


@pytest.mark.parametrize(
    "case",
    [
        "blank",
        "absent",
        "duplicate",
        "different_name",
        "different_phone",
        "different_country",
        "borrowed_phone",
        "hidden",
        "hidden_section",
        "hidden_parent",
        "conflicting_records",
    ],
)
def test_missing_or_ambiguous_directory_fields_do_not_become_missing_website_claims(case):
    body = BODY
    if case == "blank":
        body = body.replace("<em>n/a</em>", "")
    elif case == "absent":
        body = body.replace("<dt>Website URL:</dt>", "<dt>Unrelated:</dt>")
    elif case == "duplicate":
        body = body.replace("</dl>", "<dt>Website URL:</dt><dd>https://example.com/</dd></dl>")
    elif case == "different_name":
        body = body.replace("<dd>Synthetic Plumbing</dd>", "<dd>Another Business</dd>")
    elif case == "different_phone":
        body = body.replace("519", "416")
    elif case == "different_country":
        body = body.replace('title="Canada"', 'title="United States"')
    elif case == "borrowed_phone":
        body = body.replace("<dt>Telephone:</dt>", "<dt>Unrelated:</dt>") + "<p>5192172389</p>"
    elif case == "hidden":
        body = body.replace('<dd class="url">', '<dd class="url" hidden>')
    elif case == "hidden_section":
        body = body.replace('<dl class="vcard">', '<dl class="vcard" aria-hidden="true">')
    elif case == "hidden_parent":
        body = "<div hidden>" + body + "</div>"
    elif case == "conflicting_records":
        body += BODY.replace("<em>n/a</em>", '<a href="https://example.com/">Website</a>')
    raw = body.encode()
    result = listing(ROW, artifact(raw), raw)
    assert result is None or result["state"] != "missing"


def test_stale_wrong_host_and_corrupt_captures_are_rejected():
    body = BODY.encode()
    captured = artifact(body)
    assert (
        listing(
            ROW,
            captured.model_copy(update={"captured_at": datetime.now(UTC) - timedelta(days=2)}),
            body,
        )
        is None
    )
    assert (
        listing(
            ROW,
            captured.model_copy(
                update={"source_url": "https://ibegin.com.example.com/directory/ca/"}
            ),
            body,
        )
        is None
    )
    with pytest.raises(ValueError, match="checksum"):
        listing(ROW, captured, body + b"changed")


@pytest.mark.parametrize(("offset", "expected"), [(30, 30), (900, 300), (-1, 15)])
def test_controller_uses_real_cooldown_deadline_without_spinning(offset, expected):
    now = datetime.now(UTC)
    result = {
        "research_pending_jobs": 3,
        "research_next_at": (now + timedelta(seconds=offset)).isoformat(),
    }
    assert cycle_delay(DailyOptions(), result, now=now) == expected
    result["state"] = "budget_held"
    assert cycle_delay(DailyOptions(), result, now=now) == 300
    result = {"research_pending_jobs": 3, "research_next_at": "invalid"}
    assert cycle_delay(DailyOptions(), result, now=now) == 300
