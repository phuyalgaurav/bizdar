"""Formatting repairs use declared aliases and preserve historical proof semantics."""

import hashlib

import pytest

from bizdar.discovery.identity import name_matches, trading_names
from bizdar.discovery.name_formatting import research_name_matches, research_names
from bizdar.discovery.presence import evaluate, queries
from bizdar.discovery.preview import canonical
from tests.unit.acquisition.test_directory_presence import BODY, ROW, artifact
from tests.unit.acquisition.test_identity import check
from tests.unit.acquisition.test_presence import researched as researched


@pytest.mark.parametrize("marker", ["O/A", "o/a", "T/A", "t / a"])
def test_adjacent_explicit_alias_is_parsed_without_guessing_a_brand(marker):
    source = f"123456 ONTARIO LTD.{marker} Synthetic Well Drilling"
    assert research_names(source) == ["Synthetic Well Drilling"]
    assert trading_names(source) == [source]
    assert research_name_matches(source, "Synthetic WellDrilling in Town")
    assert not name_matches(source, "Synthetic WellDrilling in Town")


@pytest.mark.parametrize(
    ("source", "declared", "expected"),
    [
        ("Synthetic Well Drilling", "Synthetic WellDrilling in Town", True),
        ("Blue Oak Plumbing", "BlueOak Plumbing in Town", True),
        ("Red Oak Plumbing", "BlueOak Plumbing in Town", False),
        ("Ontario Well Drilling", "Ontario WellDrilling", False),
        ("123456 Ontario Ltd.", "123456 Ontario Ltd.", False),
        ("PV Plumbing and Water", "Plumbing Village", False),
        ("WM. Wright Well Drillers", "William Wright Well Drillers", False),
        ("Balaton Meats", "Balaton Meat Products", False),
        ("Legal Name: 123456 Inc., Operating Name: BlueOak Plumbing", "Blue Oak Plumbing", True),
    ],
)
def test_formatting_does_not_invent_aliases_expand_initials_or_match_generic_names(
    source, declared, expected
):
    assert research_name_matches(source, declared) is expected


def test_identity_v3_repairs_formatting_but_v2_keeps_original_semantics_and_phone_fence():
    source = "123456 ONTARIO LTD.O/A Synthetic Well Drilling"
    html = '<meta property="og:site_name" content="Synthetic WellDrilling"><p>519-217-2389</p>'
    assert (
        check(html, name=source, policy_version="registry-site-identity-v3").outcome == "verified"
    )
    assert (
        check(html, name=source, policy_version="registry-site-identity-v2").outcome == "unresolved"
    )
    assert (
        check(
            html, name=source, policy_version="registry-site-identity-v3", phone="5192172388"
        ).outcome
        == "unresolved"
    )


def test_directory_v5_repairs_declared_alias_but_historical_v4_does_not():
    from bizdar.discovery.directory_presence import listing

    row = dict(ROW, canonical_name="123456 ONTARIO LTD.O/A Synthetic Plumbing")
    body = BODY.encode()
    captured = artifact(body)
    assert listing(row, captured, body)["state"] == "missing"
    assert listing(row, captured, body, policy_version="explicit-directory-website-gap-v4") is None


def test_presence_query_format_is_versioned():
    row = dict(ROW, canonical_name="123456 ONTARIO LTD.O/A Synthetic Plumbing")
    assert queries(row)[0] == 'synthetic plumbing "519-217-2389" Canada'
    assert queries(row, policy_version="bounded-website-presence-v7")[0] != queries(row)[0]


def test_presence_v8_matches_joined_titles_but_v7_does_not_and_all_results_still_count(researched):
    row, searches, store = researched
    row["canonical_name"] = "Synthetic Well Drilling"
    for item, query in zip(searches, queries(row), strict=True):
        item["request"]["query"] = query
        item["report"]["input_ref"] = (
            "urn:sha256:" + hashlib.sha256(canonical(item["request"])).hexdigest()
        )
        results = [
            {
                "url": f"https://{domain}/synthetic",
                "title": "Synthetic WellDrilling in Town",
                "content": "5192172389",
            }
            for domain in ["canpages.ca", "yellowpages.ca"]
        ]
        item["report"]["artifact"] = store.add(
            canonical({"results": results, "unresponsive_engines": []})
        )
    assert (
        evaluate(row, searches, store, policy_version="bounded-website-presence-v8")["version"]
        == "bounded-website-presence-v8"
    )
    assert (
        evaluate(row, searches, store, policy_version="bounded-website-presence-v9")["version"]
        == "bounded-website-presence-v9"
    )
    assert evaluate(row, searches, store)["version"] == "bounded-website-presence-v10"
    assert evaluate(row, searches, store, policy_version="bounded-website-presence-v7") is None
    results.append({"url": "https://synthetic.example/", "title": "Synthetic WellDrilling"})
    searches[0]["report"]["artifact"] = store.add(
        canonical({"results": results, "unresponsive_engines": []})
    )
    assert evaluate(row, searches, store) is None
