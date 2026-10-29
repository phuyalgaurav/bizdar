"""New provider pairs require complete independent reports; older policies stay fixed."""

import copy
import hashlib

import pytest

from bizdar.discovery.presence import POLICY, review_searches
from bizdar.discovery.preview import canonical
from bizdar.platform.search_limits import EXA_PROFILE, EXA_VERSION
from tests.unit.acquisition.test_presence import researched as researched


def pair(researched):
    row, searches, store = researched
    brave = copy.deepcopy(searches[0])
    brave["request"]["engines"] = ["brave"]
    brave["report"]["input_ref"] = (
        "urn:sha256:" + hashlib.sha256(canonical(brave["request"])).hexdigest()
    )
    exa = copy.deepcopy(brave)
    exa["request"].update(
        version="anonymous-exa-search-v1", origin="https://mcp.exa.ai", engines=["exa"]
    )
    exa["report"].update(
        version=EXA_VERSION,
        input_ref="urn:sha256:" + hashlib.sha256(canonical(exa["request"])).hexdigest(),
    )
    response = {
        "_bizdar_exa_profile": EXA_PROFILE,
        "results": [
            {
                "url": "https://canpages.ca/synthetic",
                "title": "Synthetic Plumbing",
                "content": "519-217-2389",
            },
            {"url": "https://yellowpages.ca/synthetic", "title": "Synthetic Plumbing"},
        ],
        "unresponsive_engines": [],
    }
    exa["report"]["artifact"] = store.add(canonical(response))
    return row, [brave, exa], store, response


def test_new_policy_accepts_independent_complete_brave_exa_but_never_legacy_coverage(researched):
    row, searches, store, _ = pair(researched)
    expected = [searches[0]["request"]["query"]]
    assert review_searches(row, searches, store, expected, policy_version=POLICY)
    for policy in ["bounded-website-presence-v7", "bounded-website-presence-v8"]:
        assert review_searches(row, searches, store, expected, policy_version=policy) is None


@pytest.mark.parametrize(
    "case",
    [
        "missing",
        "duplicate",
        "wrong_query",
        "origin",
        "request_version",
        "report_version",
        "profile",
        "partial",
        "embedded_site",
        "pump_shop",
        "jobber_site",
    ],
)
def test_new_pair_keeps_each_query_provider_and_all_company_site_counterevidence(researched, case):
    row, searches, store, response = pair(researched)
    expected = [searches[0]["request"]["query"]]
    exa = searches[1]
    if case == "missing":
        searches = searches[:1]
    elif case == "duplicate":
        searches[1] = copy.deepcopy(searches[0])
    elif case == "wrong_query":
        exa["request"]["query"] += " elsewhere"
    elif case == "origin":
        exa["request"]["origin"] = "https://other.example.com"
    elif case == "request_version":
        exa["request"]["version"] = "local-business-search-v1"
    elif case == "report_version":
        exa["report"]["version"] = "local-business-search-run-v2"
    elif case == "profile":
        response["_bizdar_exa_profile"] = "other"
    elif case == "partial":
        exa["report"]["unresponsive_engines"] = [["exa", "timeout"]]
    elif case == "embedded_site":
        response["results"][0]["content"] += " Website: www.synthetic.example.com"
    else:
        response["results"] *= 10
        response["results"].append(
            {
                "url": "https://www.thepumpshop.ca/"
                if case == "pump_shop"
                else "https://grafsplumbinginc.jobbersites.com/",
                "title": "Working company website",
            }
        )
    exa["report"]["input_ref"] = (
        "urn:sha256:" + hashlib.sha256(canonical(exa["request"])).hexdigest()
    )
    exa["report"]["artifact"] = store.add(canonical(response))
    assert review_searches(row, searches, store, expected, policy_version=POLICY) is None
