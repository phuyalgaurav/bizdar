"""Reviewed directory paths are versioned; arbitrary hosted company sites stay unknown."""

import pytest

from bizdar.discovery.identity import discovery_site
from bizdar.discovery.presence import POLICY, evaluate, listing_host
from bizdar.discovery.preview import canonical
from bizdar.discovery.profiles import capture_profile_host, profile_host, reviewed_profile_host
from bizdar.discovery.site_hints import website_hints
from tests.unit.acquisition.test_presence import researched as researched

TITLE = "Synthetic Plumbing card company • Canadian business list of companies 2026"
OPENBIZ = "https://openbiz.ca/industry/12345-synthetic-plumbing/"
MOBILE = "https://mobile.canada411.ca/search/si/4/Plumbing/Toronto+ON/?pgLen=25"


@pytest.mark.parametrize(
    "url,publisher",
    [
        (OPENBIZ, "openbiz.ca"),
        (OPENBIZ.replace("industry", "general"), "openbiz.ca"),
        (OPENBIZ.replace("industry", "region"), "openbiz.ca"),
        (MOBILE, "yellowpages.ca"),
        (MOBILE.replace("mobile.", "m."), "yellowpages.ca"),
        (MOBILE.replace("mobile.", "www."), "yellowpages.ca"),
        (MOBILE.replace("?pgLen=25", ""), "yellowpages.ca"),
    ],
)
def test_exact_profiles_identify_the_publisher_without_changing_historical_coverage(url, publisher):
    assert reviewed_profile_host(url, title=TITLE) == publisher
    assert capture_profile_host(url, title=TITLE) == publisher
    assert profile_host(url, title=TITLE) is None
    assert listing_host(url, title=TITLE) == publisher
    for version in ["bounded-website-presence-v8", "bounded-website-presence-v9"]:
        assert listing_host(url, title=TITLE, policy_version=version) is None
    assert not discovery_site(url, title=TITLE)


@pytest.mark.parametrize(
    "url,title",
    [
        (OPENBIZ, "Synthetic Plumbing official website"),
        ("https://openbiz.ca/", TITLE),
        ("https://openbiz.ca/synthetic-plumbing/", TITLE),
        (OPENBIZ.replace("openbiz.ca", "business.openbiz.ca"), TITLE),
        (OPENBIZ.replace("openbiz.ca", "openbiz.ca.evil.example"), TITLE),
        (OPENBIZ.replace("https://", "https://user:secret@"), TITLE),
        (OPENBIZ + "?website=https://company.example/", TITLE),
        (OPENBIZ + "#website", TITLE),
        (OPENBIZ.replace("12345-", ""), TITLE),
        (MOBILE.replace("mobile.canada411.ca", "business.canada411.ca"), TITLE),
        (MOBILE.replace("pgLen=25", "pgLen=25&pgLen=25"), TITLE),
        (MOBILE.replace("pgLen=25", "pgLen=25&redirect=https://company.example/"), TITLE),
        (MOBILE.replace("pgLen=25", "pgLen=200"), TITLE),
        (MOBILE.replace("/4/", "/0/"), TITLE),
        (MOBILE.replace("Plumbing", "Plumbing%2Fother"), TITLE),
        (MOBILE.replace("/search/si/", "/company/"), TITLE),
        ("https://canada411.ca/person/5192172389", TITLE),
        ("https://company.canada411.ca/", TITLE),
        ("https://grafsplumbinginc.jobbersites.com/", TITLE),
        ("https://www.thepumpshop.ca/", TITLE),
        ("https://ottawavalleyguide.ca/welldrilling.html", TITLE),
    ],
)
def test_unreviewed_paths_queries_titles_and_company_sites_are_not_reclassified(url, title):
    assert reviewed_profile_host(url, title=title) is None


def test_complete_search_recognizes_reviewed_profiles_only_in_current_policy(researched):
    row, searches, store = researched
    results = [
        {"url": OPENBIZ, "title": TITLE, "content": "Phone 519-217-2389"},
        {"url": MOBILE, "title": "Synthetic Plumbing - directory", "content": "5192172389"},
    ]
    for item in searches:
        item["report"]["artifact"] = store.add(
            canonical({"results": results, "unresponsive_engines": []})
        )
    assert evaluate(row, searches, store)["version"] == POLICY
    assert evaluate(row, searches, store, policy_version="bounded-website-presence-v9") is None
    # A company URL beyond the discovery shortlist remains counterevidence.
    results = results * 10 + [
        {"url": "https://www.thepumpshop.ca/", "title": "A real company website"}
    ]
    searches[0]["report"]["artifact"] = store.add(
        canonical({"results": results, "unresponsive_engines": []})
    )
    assert evaluate(row, searches, store) is None


@pytest.mark.parametrize("source", [OPENBIZ, MOBILE])
def test_company_website_embedded_in_reviewed_publisher_remains_a_capture_and_absence_fence(
    researched, source
):
    row, searches, store = researched
    results = [
        {
            "url": source,
            "title": TITLE,
            "content": "Phone 519-217-2389 Website: www.syntheticplumbing.example",
        }
    ]
    assert website_hints(row, results)[0]["url"] == "https://www.syntheticplumbing.example/"
    for item in searches:
        item["report"]["artifact"] = store.add(
            canonical({"results": results, "unresponsive_engines": []})
        )
    assert evaluate(row, searches, store) is None


def test_mobile_canada411_does_not_count_as_a_second_yellowpages_publisher(researched):
    row, searches, store = researched
    results = [
        {"url": MOBILE, "title": "Synthetic Plumbing", "content": "5192172389"},
        {
            "url": "https://yellowpages.ca/synthetic",
            "title": "Synthetic Plumbing",
            "content": "5192172389",
        },
    ]
    for item in searches:
        item["report"]["artifact"] = store.add(
            canonical({"results": results, "unresponsive_engines": []})
        )
    assert evaluate(row, searches, store) is None
