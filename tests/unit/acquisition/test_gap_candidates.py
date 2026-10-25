"""Search snippets select work; they are never website-gap proof."""

from copy import deepcopy
from uuid import uuid4

import pytest

from bizdar.discovery.gap_candidates import match_candidates


@pytest.fixture
def candidates():
    record = {
        "record_id": uuid4(),
        "country": "CA",
        "canonical_name": "Synthetic Plumbing Inc.",
        "fields": {"normalized": {"business_phone": "5192172389"}},
    }
    hit = {
        "url": "https://www.ibegin.com/directory/ca/ontario/town/synthetic-plumbing/",
        "title": "Synthetic Plumbing in Town, Ontario",
        "content": "Telephone: (519) 217-2389 · Fax: n/a · Website URL: n/a · Facebook: n/a",
    }
    return record, hit


def test_exact_explicit_field_name_and_full_phone_choose_only_registry_records(candidates):
    record, hit = candidates
    assert match_candidates([record], [hit]) == {record["record_id"]: hit["url"]}


@pytest.mark.parametrize(
    "case",
    [
        "website_present",
        "other_na",
        "phone",
        "name",
        "country",
        "declared_website",
        "duplicate",
        "foreign_path",
        "spoofed_host",
        "malformed_url",
    ],
)
def test_ambiguous_or_unmatched_snippets_do_not_choose_a_business(candidates, case):
    record, hit = deepcopy(candidates)
    records = [record]
    if case == "website_present":
        hit["content"] = hit["content"].replace(
            "Website URL: n/a", "Website URL: https://example.com/"
        )
    elif case == "other_na":
        hit["content"] = hit["content"].replace("Website URL: n/a", "Website URL:")
    elif case == "phone":
        hit["content"] = hit["content"].replace("519", "416")
    elif case == "name":
        hit["title"] = "Different Plumbing"
    elif case == "country":
        record["country"] = "US"
    elif case == "declared_website":
        record["fields"]["normalized"]["website"] = "https://example.com/"
    elif case == "duplicate":
        records.append({**record, "record_id": uuid4()})
    elif case == "foreign_path":
        hit["url"] = hit["url"].replace("/ca/ontario", "/us/california")
    elif case == "spoofed_host":
        hit["url"] = hit["url"].replace("ibegin.com/", "ibegin.com.example.com/")
    else:
        hit["url"] = "https://[invalid"
    assert match_candidates(records, [hit]) == {}
