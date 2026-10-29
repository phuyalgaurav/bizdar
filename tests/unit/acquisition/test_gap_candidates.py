"""Search snippets select work; they are never website-gap proof."""

from copy import deepcopy
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest

from bizdar.discovery.gap_candidates import (
    QUERIES,
    city_hint,
    cohort_hash,
    match_candidates,
    query_pool,
    select_queries,
)


@pytest.fixture
def candidates():
    record = {
        "record_id": uuid4(),
        "business_id": uuid4(),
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


def test_omitted_snippet_field_selects_capture_without_asserting_a_missing_website(candidates):
    record, hit = deepcopy(candidates)
    hit["content"] = "Phone: (519) 217-2389 · Published: n/a"
    assert match_candidates([record], [hit]) == {record["record_id"]: hit["url"]}


def test_full_phone_lookup_scales_with_registry_plus_hits_not_their_product(
    candidates, monkeypatch
):
    from bizdar.discovery import gap_candidates

    row, hit = candidates
    records = [row] + [
        dict(row, record_id=uuid4(), fields={"normalized": {"business_phone": f"416{i:07d}"}})
        for i in range(500)
    ]
    original = gap_candidates.normalized_phone
    calls = 0

    def counted(*args):
        nonlocal calls
        calls += 1
        return original(*args)

    monkeypatch.setattr(gap_candidates, "normalized_phone", counted)
    assert match_candidates(records, [hit] * 20) == {row["record_id"]: hit["url"]}
    assert calls <= len(records) + 40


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


@pytest.mark.parametrize(
    ("normalized", "expected"),
    [
        ({"city": "  Toronto ", "region": "ON"}, "toronto"),
        ({"city": "Ottawa", "region": "Ontario"}, "ottawa"),
        ({"address": "7 Street, Sauble Beach, N0H2G0"}, "sauble beach"),
        ({"address": "7 Street, A Town, n0h 2g0"}, "a town"),
        ({"address": "7 Street, Quebec City, J0V1B0"}, None),
        ({"city": "Toronto", "region": "Quebec"}, None),
        ({"city": 'Toronto" OR site:example.com', "region": "ON"}, None),
        ({"address": "7 Street, Toronto, unknown"}, None),
        ({"address": "Toronto, N0H2G0"}, None),
    ],
)
def test_city_scope_uses_bounded_declared_or_postal_address_shape(candidates, normalized, expected):
    row, _ = deepcopy(candidates)
    row["fields"]["normalized"].update(normalized)
    assert city_hint(row) == expected


def test_query_rotation_moves_to_unvisited_towns_and_keeps_expired_work(candidates):
    row, _ = deepcopy(candidates)
    row["fields"]["normalized"].update(city="Toronto", region="ON")
    other = deepcopy(row)
    other.update(business_id=uuid4(), record_id=uuid4(), canonical_name="Synthetic Well Drilling")
    other["fields"]["normalized"].update(city="Ottawa")
    pool = query_pool([row, other])
    assert len(pool) == 6 and pool == query_pool([other, row])
    assert all('"519-217-2389"' in query for query in pool[:2])
    assert pool[2:4] == list(QUERIES)
    now = datetime.now(UTC)
    checked = {q: {"valid_until": (now + timedelta(hours=1)).isoformat()} for q in pool[:4]}
    assert select_queries(pool, checked, now=now) == pool[4:]
    assert all('"Website URL" "n/a"' in query for query in pool[2:])
    checked[pool[2]] = {"valid_until": now.isoformat()}
    assert select_queries(pool, checked, now=now)[0] == pool[2]
    assert (
        select_queries(
            pool,
            {q: {"valid_until": (now + timedelta(hours=1)).isoformat()} for q in pool},
            now=now,
        )
        == []
    )


def test_profile_lookups_prioritize_unchecked_businesses_and_deduplicate_captures(candidates):
    row, _ = deepcopy(candidates)
    row["identity_outcome"] = "unresolved"
    new = deepcopy(row)
    new.update(business_id=uuid4(), record_id=uuid4(), canonical_name="Zebra Plumbing")
    new["identity_outcome"] = ""
    pool = query_pool([row, new, deepcopy(row)])
    assert "zebra plumbing" in pool[0] and "synthetic plumbing" in pool[1]
    assert len(pool) == 4


def test_capture_ids_and_identity_progress_do_not_restart_query_rotation(candidates):
    row, _ = deepcopy(candidates)
    before = cohort_hash([row])
    row.update(record_id=uuid4(), identity_outcome="verified")
    assert cohort_hash([row]) == before
    row["fields"]["normalized"]["business_phone"] = "5192172390"
    assert cohort_hash([row]) != before
