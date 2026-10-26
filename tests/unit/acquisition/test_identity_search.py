"""Provider holds cannot prevent positive discovery or become negative evidence."""

from datetime import UTC, datetime, timedelta

import pytest

from bizdar.discovery import research
from bizdar.discovery.budget_gate import AcquisitionBudgetHeld

REQUEST = {
    "version": "local-business-search-v1",
    "origin": "http://127.0.0.1:8888",
    "query": '"Synthetic Company" 5192172389',
    "engines": ["brave", "duckduckgo"],
}


@pytest.mark.parametrize("ready", ["pair", "duckduckgo", "brave", None])
def test_discovery_uses_a_ready_provider_and_preserves_each_actual_request(monkeypatch, ready):
    now = datetime.now(UTC)
    deadlines = {
        "pair": now + timedelta(minutes=15),
        "duckduckgo": now + timedelta(minutes=2),
        "brave": now + timedelta(minutes=10),
    }
    calls = []
    original = dict(REQUEST, engines=list(REQUEST["engines"]))

    def dispatch(*args):
        selected, label = args[6], args[9]
        key = selected["engines"][0] if len(selected["engines"]) == 1 else "pair"
        calls.append((selected, label))
        if key == ready:
            return {"status": "captured", "selected": key}, True
        return {"status": "deferred", "available_at": deadlines[key].isoformat()}, False

    monkeypatch.setattr(research, "search_query", dispatch)
    report, cached, actual = research.identity_search(
        None, None, None, None, None, None, REQUEST, None, None
    )
    assert REQUEST == original
    if ready:
        assert report["selected"] == ready and cached
        assert actual == calls[-1][0]
        assert len(calls) == {"pair": 1, "duckduckgo": 2, "brave": 3}[ready]
    else:
        assert report["status"] == "deferred" and not cached
        assert datetime.fromisoformat(report["available_at"]) == deadlines["duckduckgo"]
        assert actual == REQUEST and len(calls) == 3


def test_resource_hold_is_not_hidden_by_fallback(monkeypatch):
    calls = []

    def dispatch(*args):
        calls.append(args[6])
        if len(calls) == 1:
            return {
                "status": "deferred",
                "available_at": (datetime.now(UTC) + timedelta(minutes=15)).isoformat(),
            }, False
        raise AcquisitionBudgetHeld(datetime.now(UTC) + timedelta(days=1))

    monkeypatch.setattr(research, "search_query", dispatch)
    with pytest.raises(AcquisitionBudgetHeld):
        research.identity_search(None, None, None, None, None, None, REQUEST, None, None)
    assert len(calls) == 2
