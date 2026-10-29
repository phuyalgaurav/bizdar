"""Absence is a bounded search finding, never inferred from failed transport."""

import copy
import hashlib
from datetime import UTC, datetime, timedelta

import pytest

from bizdar.discovery.presence import POLICY, evaluate, queries
from bizdar.discovery.preview import canonical


class MemoryStore:
    def __init__(self):
        self.bodies = {}

    def read(self, key, **kwargs):
        return self.bodies[key]

    def add(self, body):
        key = hashlib.sha256(body).hexdigest()
        self.bodies[key] = body
        return {"sha256": key, "byte_count": len(body)}


@pytest.fixture
def researched():
    row = {
        "canonical_name": "Synthetic Plumbing Inc.",
        "country": "CA",
        "fields": {"normalized": {"business_phone": "(519) 217-2389"}},
    }
    store = MemoryStore()
    searches = []
    for query in queries(row):
        request = {
            "version": "local-business-search-v1",
            "origin": "http://127.0.0.1:1",
            "query": query,
            "engines": ["brave", "duckduckgo"],
        }
        results = [
            {
                "url": "https://www.canpages.ca/synthetic-519-217-2389",
                "title": "Synthetic Plumbing",
            },
            {"url": "https://www.yellowpages.ca/synthetic", "title": "Synthetic Plumbing Inc."},
        ]
        report = {
            "status": "captured",
            "unresponsive_engines": [],
            "captured_at": datetime.now(UTC).isoformat(),
            "input_ref": "urn:sha256:" + hashlib.sha256(canonical(request)).hexdigest(),
            "candidates": results,
            "artifact": store.add(canonical({"results": results, "unresponsive_engines": []})),
        }
        searches.append({"request": request, "report": report})
    return row, searches, store


def test_complete_name_and_phone_searches_support_only_the_bounded_finding(researched):
    row, searches, store = researched
    proof = evaluate(row, searches, store)
    assert proof["problem"] == "no_official_website_found"
    assert proof["label"] == "No website found"
    assert len(proof["listings"]) == 2
    assert proof["queries"] == ['synthetic plumbing "519-217-2389" Canada', '"519-217-2389" Canada']
    assert datetime.fromisoformat(proof["valid_until"]) < datetime.now(UTC) + timedelta(days=1)


@pytest.mark.parametrize(
    "policy",
    [
        "bounded-website-presence-v3",
        "bounded-website-presence-v4",
        "bounded-website-presence-v5",
        "bounded-website-presence-v6",
        "bounded-website-presence-v7",
        "bounded-website-presence-v8",
        "bounded-website-presence-v9",
        "bounded-website-presence-v10",
    ],
)
@pytest.mark.parametrize(
    "link", ["Website: www.syntheticplumbing.example", "Website · syntheticplumbing.example"]
)
def test_embedded_company_website_blocks_current_and_legacy_absence_findings(
    researched, policy, link
):
    row, searches, store = researched
    results = list(searches[0]["report"]["candidates"])
    results.extend([{"url": "https://www.canpages.ca/other", "title": "Another Business"}] * 20)
    results.append(
        {"url": "https://www.canpages.ca/synthetic", "title": "Synthetic Plumbing", "content": link}
    )
    searches[0]["report"]["artifact"] = store.add(
        canonical({"results": results, "unresponsive_engines": []})
    )
    assert evaluate(row, searches, store, policy_version=policy) is None


def test_n49_business_profile_is_third_party_and_legacy_policy_keeps_its_semantics(researched):
    from bizdar.discovery.presence import LEGACY_POLICY, POLICY, listing_host

    row, searches, store = researched
    current = evaluate(row, searches, store)
    assert evaluate(row, searches, store, policy_version=LEGACY_POLICY) == dict(
        current, version=LEGACY_POLICY
    )
    response = {
        "results": [
            {
                "url": "https://www.n49.com/biz/123/synthetic/",
                "title": "Synthetic Plumbing",
                "content": "519-217-2389",
            },
            {"url": "https://www.canpages.ca/synthetic", "title": "Synthetic Plumbing"},
        ],
        "unresponsive_engines": [],
    }
    for search in searches:
        search["report"]["artifact"] = store.add(canonical(response))
    assert evaluate(row, searches, store)["version"] == POLICY
    assert evaluate(row, searches, store, policy_version=LEGACY_POLICY) is None
    assert listing_host("https://www.n49.com/") is None
    assert listing_host("https://n49.com.example.com/biz/123/") is None


@pytest.mark.parametrize(
    "profile",
    [
        "https://phonepages.ca/ON/Toronto/Synthetic-Plumbing-b123",
        "https://canadapages.com/synthetic-plumbing-toronto-on-5192172389/",
        "https://canadaregistry.ca/listing/synthetic-plumbing.html",
        "https://nexdu.com/ca/toronto-on/business/synthetic-plumbing-123",
        "https://411reverselookup.ca/519-217-2389/",
        "https://kijiji.ca/v-services/toronto/synthetic-plumbing/123",
    ],
)
def test_new_profile_membership_does_not_reinterpret_legacy_searches(researched, profile):
    row, searches, store = researched
    results = [
        {"url": profile, "title": "Synthetic Plumbing", "content": "519-217-2389"},
        {"url": "https://canpages.ca/synthetic", "title": "Synthetic Plumbing"},
    ]
    for search in searches:
        search["report"]["artifact"] = store.add(
            canonical({"results": results, "unresponsive_engines": []})
        )
    assert evaluate(row, searches, store)["version"] == POLICY
    assert evaluate(row, searches, store, policy_version="bounded-website-presence-v6")
    for legacy in [
        "bounded-website-presence-v3",
        "bounded-website-presence-v4",
        "bounded-website-presence-v5",
    ]:
        assert evaluate(row, searches, store, policy_version=legacy) is None
    results[0]["content"] += " Website: www.syntheticplumbing.example"
    searches[0]["report"]["artifact"] = store.add(
        canonical({"results": results, "unresponsive_engines": []})
    )
    assert evaluate(row, searches, store) is None


def test_association_document_is_not_an_official_site_or_a_matching_business_provider(researched):
    row, searches, store = researched
    results = [
        {
            "url": "https://ogwa.ca/wp-content/uploads/2026/01/OGWA-Directory-2026.pdf",
            "title": "Ontario Ground Water Association",
            "content": "Synthetic Plumbing 519-217-2389",
        },
        {"url": "https://canpages.ca/synthetic-519-217-2389", "title": "Synthetic Plumbing"},
    ]
    for search in searches:
        search["report"]["artifact"] = store.add(
            canonical({"results": results, "unresponsive_engines": []})
        )
    assert evaluate(row, searches, store) is None
    results.append({"url": "https://yellowpages.ca/synthetic", "title": "Synthetic Plumbing"})
    for search in searches:
        search["report"]["artifact"] = store.add(
            canonical({"results": results, "unresponsive_engines": []})
        )
    assert evaluate(row, searches, store) is not None


@pytest.mark.parametrize(
    "case",
    [
        "empty",
        "partial",
        "partial_raw",
        "unrelated",
        "one_provider",
        "website_at_result_11",
        "wrong_query",
        "stale",
        "phone_missing",
        "registry_website",
        "phone_query_unrelated",
    ],
)
def test_ambiguous_missing_or_counterevidence_never_produces_a_lead(researched, case):
    row, searches, store = researched
    response = {
        "results": copy.deepcopy(searches[1]["report"]["candidates"]),
        "unresponsive_engines": [],
    }
    if case == "empty":
        response["results"] = []
    elif case == "partial":
        searches[1]["report"]["unresponsive_engines"] = [["brave", "timeout"]]
    elif case == "partial_raw":
        response["unresponsive_engines"] = [["brave", "timeout"]]
    elif case in {"unrelated", "phone_query_unrelated"}:
        for result in response["results"]:
            result["title"] = "Different Business"
        if case == "unrelated":
            searches[0]["report"]["artifact"] = store.add(canonical(response))
    elif case == "one_provider":
        response["results"][1]["url"] = "https://ca.canpages.ca/other"
        searches[0]["report"]["artifact"] = store.add(canonical(response))
    elif case == "website_at_result_11":
        response["results"] = response["results"] * 5 + [
            {"url": "https://www.thepumpshop.ca/", "title": "A working business website"}
        ]
    elif case == "wrong_query":
        searches[1]["request"]["query"] = "a different phone"
    elif case == "stale":
        searches[1]["report"]["captured_at"] = (datetime.now(UTC) - timedelta(days=2)).isoformat()
    elif case == "phone_missing":
        row["fields"]["normalized"] = {}
    elif case == "registry_website":
        row["fields"]["normalized"]["website"] = "https://example.com/"
    searches[1]["report"]["artifact"] = store.add(canonical(response))
    assert evaluate(row, searches, store) is None


@pytest.mark.parametrize("engine", ["brave", "duckduckgo"])
def test_single_engine_discovery_cannot_qualify_absence_even_with_two_directory_results(
    researched, engine
):
    row, searches, store = researched
    for item in searches:
        item["request"]["engines"] = [engine]
        item["report"]["input_ref"] = (
            "urn:sha256:" + hashlib.sha256(canonical(item["request"])).hexdigest()
        )
    assert evaluate(row, searches, store) is None


def test_corrupt_search_bytes_are_not_accepted(researched):
    row, searches, store = researched
    store.bodies[searches[0]["report"]["artifact"]["sha256"]] = b"changed"
    with pytest.raises(ValueError, match="checksum"):
        evaluate(row, searches, store)


def test_full_country_names_disambiguate_country_from_us_state(researched):
    row, _, _ = researched
    assert all("Canada" in query and not query.endswith(" CA") for query in queries(row))
    row["country"] = "AU"
    row["fields"]["normalized"]["business_phone"] = "0412 345 678"
    assert queries(row)[1] == '"0412345678" Australia'


def test_third_party_directory_is_never_a_company_site():
    from bizdar.discovery.identity import discovery_site

    for url in (
        "https://www.buildzoom.com/contractor/business",
        "https://nextdoor.com/pages/business/",
        "https://local.yahoo.com/business",
        "https://welldrillerfinder.com/places/business/",
    ):
        assert not discovery_site(url)
    assert discovery_site("https://www.thepumpshop.ca/")


def test_registry_result_is_context_but_does_not_replace_two_named_providers(researched):
    row, searches, store = researched
    response = {
        "results": [
            {"url": "https://files.ontario.ca/contractors.csv", "title": "Government of Ontario"},
            *searches[0]["report"]["candidates"],
        ],
        "unresponsive_engines": [],
    }
    searches[0]["report"]["artifact"] = store.add(canonical(response))
    assert evaluate(row, searches, store) is not None
    response["results"] = response["results"][:2]
    for search in searches:
        search["report"]["artifact"] = store.add(canonical(response))
    assert evaluate(row, searches, store) is None


def test_name_only_matches_cannot_substitute_for_matching_registered_phone(researched):
    row, searches, store = researched
    for search in searches:
        response = {
            "results": [
                {
                    "url": "https://www.canpages.ca/synthetic-212-555-0100",
                    "title": "Synthetic Plumbing",
                },
                {"url": "https://www.yellowpages.ca/synthetic", "title": "Synthetic Plumbing"},
            ],
            "unresponsive_engines": [],
        }
        search["report"]["artifact"] = store.add(canonical(response))
    assert evaluate(row, searches, store) is None


def split_providers(searches):
    result = []
    for item in searches:
        for engine in ("brave", "duckduckgo"):
            split = copy.deepcopy(item)
            split["request"]["engines"] = [engine]
            split["report"]["input_ref"] = (
                "urn:sha256:" + hashlib.sha256(canonical(split["request"])).hexdigest()
            )
            result.append(split)
    return result


def test_independent_fresh_captures_cover_both_providers_without_changing_legacy(researched):
    row, searches, store = researched
    split = split_providers(searches)
    earlier = datetime.now(UTC) - timedelta(minutes=12)
    split[0]["report"]["captured_at"] = earlier.isoformat()
    proof = evaluate(row, split, store)
    assert proof and datetime.fromisoformat(proof["valid_until"]) == earlier + timedelta(days=1)
    assert evaluate(row, split, store, policy_version="bounded-website-presence-v6") is None


@pytest.mark.parametrize(
    "case",
    [
        "missing",
        "duplicate",
        "overlap",
        "wrong_query",
        "wrong_origin",
        "stale",
        "partial",
        "counterevidence",
        "embedded_site",
        "bad_binding",
    ],
)
def test_independent_captures_never_replace_missing_or_conflicting_coverage(researched, case):
    row, searches, store = researched
    split = split_providers(searches)
    if case == "missing":
        split.pop()
    elif case == "duplicate":
        split[1] = copy.deepcopy(split[0])
    elif case == "overlap":
        split.append(copy.deepcopy(searches[0]))
    elif case == "wrong_query":
        split[1]["request"]["query"] = queries(row)[1]
    elif case == "wrong_origin":
        split[1]["request"]["origin"] = "http://127.0.0.1:9999"
        split[1]["report"]["input_ref"] = (
            "urn:sha256:" + hashlib.sha256(canonical(split[1]["request"])).hexdigest()
        )
    elif case == "stale":
        split[1]["report"]["captured_at"] = (datetime.now(UTC) - timedelta(days=2)).isoformat()
    elif case == "partial":
        split[1]["report"]["unresponsive_engines"] = [["duckduckgo", "CAPTCHA"]]
    elif case in {"counterevidence", "embedded_site"}:
        results = list(split[1]["report"]["candidates"])
        results.extend([{"url": "https://canpages.ca/other", "title": "Other business"}] * 10)
        results.append(
            {"url": "https://working.example.com/", "title": "Synthetic Plumbing"}
            if case == "counterevidence"
            else {
                "url": "https://canpages.ca/synthetic",
                "title": "Synthetic Plumbing",
                "content": "Website: www.working.example.com",
            }
        )
        split[1]["report"]["artifact"] = store.add(
            canonical({"results": results, "unresponsive_engines": []})
        )
    elif case == "bad_binding":
        split[1]["report"]["input_ref"] = "urn:sha256:" + "0" * 64
    assert evaluate(row, split, store) is None
