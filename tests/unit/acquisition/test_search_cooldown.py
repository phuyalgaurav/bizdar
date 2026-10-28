"""Known host holds avoid redundant dispatch without becoming discovery evidence."""

from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta

import pytest

from bizdar.discovery import research, search_cache
from bizdar.discovery.search_cooldown import SearchCooldowns
from tests.unit.acquisition.test_identity_search import REQUEST

NOW = datetime(2026, 10, 29, tzinfo=UTC)
UNTIL = NOW + timedelta(minutes=5)


def hold(request=REQUEST, until=UNTIL):
    return {
        "version": "local-business-search-run-v1",
        "status": "deferred",
        "error_kind": "shared_egress_cooldown",
        "input_ref": search_cache.input_reference(request),
        "available_at": until.isoformat(),
    }


def test_cross_query_hint_is_only_a_deadline_and_never_renews(tmp_path):
    cache = SearchCooldowns()
    cache.remember(tmp_path, {}, REQUEST, hold(), now=NOW)
    other = dict(REQUEST, query="Different business", engines=list(reversed(REQUEST["engines"])))
    expected = {
        "status": "deferred",
        "error_kind": "shared_egress_cooldown",
        "available_at": UNTIL.isoformat(),
        "deferred_by": "retained_host_cooldown",
    }
    assert cache.deferred(tmp_path, {}, other, now=NOW) == expected
    assert cache.deferred(tmp_path, {}, other, now=UNTIL - timedelta(seconds=1)) == expected
    assert cache.deferred(tmp_path, {}, other, now=UNTIL) is None


@pytest.mark.parametrize(
    "changes",
    [
        {"version": "other"},
        {"status": "captured"},
        {"error_kind": "resource_budget"},
        {"input_ref": "urn:sha256:" + "0" * 64},
        {"available_at": None},
        {"available_at": 3},
        {"available_at": "garbage"},
        {"available_at": "2026-10-30T00:00:00"},
        {"available_at": NOW.isoformat()},
        {"available_at": (NOW - timedelta(seconds=1)).isoformat()},
    ],
)
def test_only_explicit_request_bound_future_go_host_holds_are_cached(tmp_path, changes):
    cache = SearchCooldowns()
    cache.remember(tmp_path, {}, REQUEST, dict(hold(), **changes), now=NOW)
    assert cache.deferred(tmp_path, {}, REQUEST, now=NOW) is None


def test_provider_origin_and_runtime_isolation(tmp_path):
    cache = SearchCooldowns()
    cache.remember(tmp_path, {}, REQUEST, hold(), now=NOW)
    assert cache.deferred(tmp_path, {}, dict(REQUEST, engines=["brave"]), now=NOW) is None
    assert cache.deferred(tmp_path, {}, dict(REQUEST, engines=["duckduckgo"]), now=NOW) is None
    assert (
        cache.deferred(tmp_path, {}, dict(REQUEST, origin="http://127.0.0.1:8889"), now=NOW) is None
    )
    assert cache.deferred(tmp_path / "other", {}, REQUEST, now=NOW) is None
    assert cache.deferred(tmp_path, {"BIZDAR_EGRESS_STATE_DIR": "other"}, REQUEST, now=NOW) is None
    absolute = {"BIZDAR_EGRESS_STATE_DIR": str(tmp_path / "data/acquisition/egress")}
    assert cache.deferred(tmp_path / "other", absolute, REQUEST, now=NOW) is not None


def test_bounded_thread_safe_cache_keeps_actual_later_deadline(tmp_path):
    cache = SearchCooldowns(limit=8)

    def remember(index):
        cache.remember(
            tmp_path / str(index % 12),
            {},
            REQUEST,
            hold(until=UNTIL + timedelta(seconds=index)),
            now=NOW,
        )
        cache.deferred(tmp_path / str(index % 12), {}, REQUEST, now=NOW)

    with ThreadPoolExecutor(max_workers=8) as pool:
        list(pool.map(remember, range(100)))
    assert len(cache._deadlines) == 8
    cache.remember(tmp_path, {}, REQUEST, hold(until=UNTIL + timedelta(seconds=1)), now=NOW)
    cache.remember(tmp_path, {}, REQUEST, hold(), now=NOW)
    assert (
        cache.deferred(tmp_path, {}, REQUEST, now=NOW)["available_at"]
        == (UNTIL + timedelta(seconds=1)).isoformat()
    )


def test_search_path_uses_retained_capture_first_then_skips_held_dispatch(tmp_path, monkeypatch):
    cache = SearchCooldowns()
    monkeypatch.setattr(research, "SEARCH_COOLDOWNS", cache)
    retained = [None]
    monkeypatch.setattr(search_cache, "retained_search", lambda *a: retained[0])
    monkeypatch.setattr(research, "store_path", lambda env: tmp_path)
    calls = []
    monkeypatch.setattr(
        research, "require_acquisition_budget", lambda *a, **k: calls.append("budget")
    )

    def stage(*args):
        calls.append("dispatch")
        return hold(until=datetime.now(UTC) + timedelta(minutes=5)), None, 1

    monkeypatch.setattr(research, "_stage", stage)

    def search(request):
        return research.search_query(
            None, None, tmp_path, None, {}, tmp_path, request, None, None, "search"
        )

    first, cached = search(REQUEST)
    assert first["status"] == "deferred" and not cached
    second, cached = search(dict(REQUEST, query="Second business"))
    assert second["deferred_by"] == "retained_host_cooldown" and not cached
    assert calls == ["budget", "dispatch"]
    retained[0] = {"status": "captured", "captured_at": "original", "artifact": "original"}
    assert search(REQUEST) == (retained[0], True)
    assert calls == ["budget", "dispatch"]
    retained[0] = None
    cache._deadlines.clear()
    search(REQUEST)
    assert calls == ["budget", "dispatch", "budget", "dispatch"]
