"""Business-bound captures outrank unrelated sites; raw counterevidence is retained."""

import copy
import hashlib

import pytest

from bizdar.discovery.capture_selection import search_results, select_captures
from bizdar.discovery.identity import discovery_site
from bizdar.discovery.presence import listing_host
from bizdar.discovery.profiles import capture_profile_host, profile_host
from bizdar.discovery.site_hints import website_hints

ROW = {
    "canonical_name": "Synthetic Plumbing Inc.",
    "country": "CA",
    "fields": {"normalized": {"business_phone": "5192172389"}},
}
PUBLISHERS = [
    "https://canadianbusinessphonebook.com/on/Synthetic_Plumbing.html",
    "https://thelocalbusinessdirectory.ca/on/Synthetic_Plumbing.html",
    "https://citybusinesslisting.com/company/Synthetic_Plumbing/",
]


@pytest.mark.parametrize("url", PUBLISHERS)
def test_reviewed_profile_is_skipped_without_reinterpreting_absence_coverage(url):
    assert capture_profile_host(url)
    assert not discovery_site(url)
    assert profile_host(url) is None
    for policy in [
        "bounded-website-presence-v3",
        "bounded-website-presence-v6",
        "bounded-website-presence-v7",
        "bounded-website-presence-v8",
        "bounded-website-presence-v9",
        "bounded-website-presence-v10",
    ]:
        assert listing_host(url, policy_version=policy, title="Synthetic Plumbing") is None
    assert select_captures(ROW, [{"url": url, "title": "Synthetic Plumbing"}], []) == []


@pytest.mark.parametrize(
    "url",
    [
        "https://company.canadianbusinessphonebook.com/on/Synthetic.html",
        "https://canadianbusinessphonebook.com.evil.example/on/Synthetic.html",
        "https://canadianbusinessphonebook.com/company-website/",
        "https://thelocalbusinessdirectory.ca/",
        "https://citybusinesslisting.com/my-business-home/",
        "https://citybusinesslisting.com/company/Synthetic/?redirect=https://example.com",
        "https://citybusinesslisting.com:8443/company/Synthetic/",
        "https://user:secret@citybusinesslisting.com/company/Synthetic/",
        "https://citybusinesslisting.com/company/Synthetic/#website",
    ],
)
def test_unreviewed_paths_and_custom_company_sites_remain_candidates(url):
    assert capture_profile_host(url) is None


def test_business_evidence_is_ranked_before_one_unrelated_host_without_mutating_results():
    candidates = [
        {"url": "https://unrelated.example/", "title": "Other Company"},
        {"url": "https://another.example/", "title": "Other Company"},
        {"url": "https://named.example/", "title": "Synthetic Plumbing"},
        {"url": "https://phone.example/", "title": "Home"},
        {"url": "https://supplied.example/", "title": "Home"},
    ]
    results = [{"url": "https://phone.example/", "title": "Home", "content": "Call (519) 217-2389"}]
    original = copy.deepcopy((candidates, results))
    chosen = select_captures(ROW, candidates, results, trusted_urls=["https://supplied.example/"])
    assert [c["url"] for c in chosen] == [
        "https://supplied.example/",
        "https://phone.example/",
        "https://named.example/",
        "https://unrelated.example/",
    ]
    assert (candidates, results) == original


def test_phone_from_another_result_does_not_bind_unrelated_hosts():
    candidates = [
        {"url": url, "title": "Home"}
        for url in ["https://first.example/", "https://second.example/", "https://third.example/"]
    ]
    results = [{"url": "https://third.example/", "title": "Home", "content": "519-217-2389"}]
    assert [c["url"] for c in select_captures(ROW, candidates, results)] == [
        "https://third.example/",
        "https://first.example/",
    ]


@pytest.mark.parametrize("url", PUBLISHERS)
def test_embedded_company_site_is_still_selected_from_a_skipped_directory(url):
    results = [
        {"url": url, "title": "Synthetic Plumbing", "content": "Website: www.synthetic.example.com"}
    ]
    hints = website_hints(ROW, results)
    assert hints and hints[0]["url"] == "https://www.synthetic.example.com/"
    chosen = select_captures(
        ROW, [*hints, *results], results, trusted_urls=[x["url"] for x in hints]
    )
    assert [c["url"] for c in chosen] == ["https://www.synthetic.example.com/"]


def test_generic_titles_and_known_hosted_business_sites_keep_a_fallback():
    candidates = [
        {"url": "https://grafsplumbinginc.jobbersites.com/", "title": "Home"},
        {"url": "https://www.thepumpshop.ca/", "title": "Home"},
    ]
    assert select_captures(ROW, candidates, []) == candidates[:1]
    assert (
        select_captures(ROW, candidates, [], trusted_urls=[c["url"] for c in candidates])
        == candidates
    )


def test_capture_selection_cannot_use_tampered_result_bytes():
    class Store:
        def read(self, *args, **kwargs):
            return b"PRIVATE_CORRUPT_BODY"

    report = {"artifact": {"sha256": hashlib.sha256(b"original").hexdigest(), "byte_count": 8}}
    with pytest.raises(ValueError, match="checksum differs"):
        search_results(Store(), report)


def test_unselected_possible_company_site_still_blocks_absence():
    from datetime import UTC, datetime

    from bizdar.discovery.presence import evaluate, queries
    from bizdar.discovery.preview import canonical

    candidates = [
        {"url": "https://first.example/", "title": "Other"},
        {"url": "https://possible-company.example/", "title": "Home"},
    ]
    results = [
        *candidates,
        {"url": "https://canpages.ca/synthetic-519-217-2389", "title": "Synthetic Plumbing"},
        {"url": "https://yellowpages.ca/synthetic", "title": "Synthetic Plumbing"},
    ]
    assert select_captures(ROW, candidates, results) == candidates[:1]
    body = canonical({"results": results, "unresponsive_engines": []})
    digest = hashlib.sha256(body).hexdigest()

    class Store:
        def read(self, key, **kwargs):
            assert key == digest
            return body

    searches = []
    for query in queries(ROW):
        request = {
            "version": "local-business-search-v1",
            "origin": "http://127.0.0.1:1",
            "query": query,
            "engines": ["brave", "duckduckgo"],
        }
        searches.append(
            {
                "request": request,
                "report": {
                    "status": "captured",
                    "unresponsive_engines": [],
                    "captured_at": datetime.now(UTC).isoformat(),
                    "input_ref": "urn:sha256:" + hashlib.sha256(canonical(request)).hexdigest(),
                    "artifact": {"sha256": digest, "byte_count": len(body)},
                },
            }
        )
    assert evaluate(ROW, searches, Store()) is None
