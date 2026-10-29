"""Synthetic MCP response with real SQL funding and offline native Go replay; no network."""

import io
import json
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from psycopg.types.json import Jsonb
from test_directory_presence import absence_proof as absence_proof
from test_directory_presence import directory_candidate as directory_candidate
from test_search_cache import acquisition_binary as acquisition_binary
from test_search_cache import cached_query as cached_query
from test_search_cache import identity_candidate as identity_candidate
from test_search_cache import ingest_snapshot as ingest_snapshot

from bizdar.contracts.jobs import BudgetReservation
from bizdar.discovery.capture_selection import search_results
from bizdar.discovery.presence import review_searches
from bizdar.discovery.preview import canonical
from bizdar.discovery.search_cache import retain_search, retained_search, validate_report
from bizdar.discovery.site_hints import website_hints
from bizdar.platform.budgets import BudgetLedger
from bizdar.platform.search_limits import EXA_PROFILE, EXA_VERSION, allowance

pytestmark = pytest.mark.integration


@pytest.fixture
def exa_query(cached_query, request):
    variant = getattr(request, "param", True)
    include_website = variant not in {
        False,
        "reviewed",
        "discovery",
        "discovery_omitted_field",
        "embedded_rule",
    }
    args, _, budget = cached_query
    conn, store, root, binary, artifacts, folder, _ = args
    query_input = {
        "version": "anonymous-exa-search-v1",
        "origin": "https://mcp.exa.ai",
        "query": 'synthetic cafe "519-217-2389" Canada',
        "engines": ["exa"],
    }
    objective = (
        "Find the official website and directory profiles for this exact business. "
        "Include possible company websites, hosted company sites "
        "and public business contact facts. "
        "Do not assume a website is absent. Exclude unrelated businesses."
    )
    rpc = json.loads(
        canonical(
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "tools/call",
                "params": {
                    "name": "web_search_exa",
                    "arguments": {
                        "query": query_input["query"],
                        "objective": objective,
                        "numResults": 10,
                    },
                },
            }
        )
    )
    content = (
        "Published: N/A\nAuthor: N/A\nHighlights:\n"
        + ("Website: www.synthetic.example.com " if include_website else "")
        + "Phone 519-217-2389"
    )
    if variant == "embedded_rule":
        content += "\n---\nSecondary information\nWebsite: www.synthetic.example.com"
    title, url = (
        (
            "Synthetic Cafe • Canadian business list of companies 2026",
            "https://openbiz.ca/industry/12345-synthetic-cafe/",
        )
        if isinstance(variant, str) and variant.startswith("reviewed")
        else ("Synthetic Cafe", "https://www.canpages.ca/synthetic")
    )
    if variant in {"discovery", "discovery_omitted_field"}:
        url = "https://www.ibegin.com/directory/ca/ontario/city/synthetic-cafe/"
        if variant == "discovery":
            content += " · Website URL: n/a"
    raw = (
        "event: message\ndata: "
        + canonical(
            {
                "jsonrpc": "2.0",
                "id": 1,
                "result": {
                    "content": [{"type": "text", "text": f"Title: {title}\nURL: {url}\n{content}"}]
                },
            }
        ).decode()
        + "\n\n"
    )
    # Struct field order matches the documented native replay envelope. This is
    # synthetic transport material, not a mocked successful live provider.
    envelope = {
        "_bizdar_exa_profile": EXA_PROFILE,
        "provider_mime": "text/event-stream",
        "provider_status": 200,
        "provider_request": rpc,
        "provider_response": raw,
        "results": [{"url": url, "title": title, "content": content}],
        "unresponsive_engines": [],
    }
    body = store.put(
        io.BytesIO(json.dumps(envelope, ensure_ascii=False, separators=(",", ":")).encode()),
        max_bytes=8192,
    )
    original = store.put(io.BytesIO(canonical(query_input)), max_bytes=4096)
    at = datetime.now(UTC).replace(microsecond=123456)
    reservation = BudgetReservation(
        schema_version="1.0",
        reservation_id=uuid4(),
        budget_id=budget,
        request_allowance=1,
        byte_allowance=allowance(1, version=EXA_VERSION),
        accounting="conservative",
        extensions={
            "acquisition.kind": "metasearch",
            "acquisition.engines": ["exa"],
            "acquisition.search_profile": EXA_PROFILE,
            "acquisition.upstream_wire_bytes_known": False,
            "acquisition.exa_quota_start": at.isoformat(),
            "acquisition.exa_quota_ordinal": 1,
            "acquisition.exa_quota_limit": 40,
        },
    )
    ledger = BudgetLedger(conn)
    ledger.reserve(reservation)
    ledger.settle(
        reservation.reservation_id, requests_used=1, bytes_used=reservation.byte_allowance
    )
    report = {
        "status": "captured",
        "version": EXA_VERSION,
        "input_ref": original.ref,
        "reservation_id": str(reservation.reservation_id),
        "artifact": {"sha256": body.sha256, "byte_count": body.byte_count},
        "captured_at": at.isoformat().replace("+00:00", "Z"),
        "candidates": [{"url": url, "title": title}],
        "unresponsive_engines": [],
        "conservative_requests": 1,
        "conservative_bytes": reservation.byte_allowance,
        "upstream_wire_bytes_known": False,
    }
    return (conn, store, root, binary, artifacts, folder, query_input), report, budget, envelope


@pytest.mark.parametrize("exa_query", ["discovery", "discovery_omitted_field"], indirect=True)
@pytest.mark.parametrize("available", [True, False])
def test_discovery_can_use_funded_exa_when_original_providers_are_held_without_qualifying(
    exa_query, identity_candidate, monkeypatch, available
):
    from bizdar.discovery import gap_candidates, research

    args, report, budget, _ = exa_query
    conn, store, root, binary, artifact_root, folder, request = args
    _, _, packet, row, _, _ = identity_candidate
    retain_search(*args, report)
    before = conn.execute("SELECT * FROM resource_budgets ORDER BY id").fetchall()
    until = datetime.now(UTC) + timedelta(hours=1)
    calls = []

    def search(*search_args):
        selected = search_args[6]
        calls.append(selected["engines"])
        if selected["engines"] == ["exa"] and available:
            assert selected == request
            return report, True
        return {"status": "deferred", "available_at": until.isoformat()}, False

    monkeypatch.setattr(research, "search_query", search)
    monkeypatch.setattr(gap_candidates, "query_pool", lambda records: [request["query"]])
    hints = gap_candidates.discover(
        conn,
        store,
        root,
        binary,
        {"BIZDAR_SEARCH_ORIGIN": "http://127.0.0.1:8888"},
        folder,
        budget,
        ["CA"],
        query_limit=1,
    )
    assert calls == [["brave", "duckduckgo"], ["duckduckgo"], ["brave"], ["exa"]]
    assert bool(hints) is available
    event = conn.execute(
        "SELECT payload FROM audit_events WHERE action='discovery.gap_query_checked' "
        "ORDER BY recorded_at DESC,id DESC LIMIT 1"
    ).fetchone()["payload"]
    assert event["scope"] == "research_priority_only"
    if available:
        assert list(hints) == [packet.source_record_id]
        assert event["engines"] == ["exa"]
        hint = hints[packet.source_record_id]
        assert (
            gap_candidates.resolve_hint(conn, store, root, binary, artifact_root, folder, row, hint)
            == hint.url
        )
    else:
        assert event["outcome"] == "held"
    assert (
        conn.execute(
            "SELECT count(*) n FROM audit_events "
            "WHERE action='discovery.directory_presence_checked'"
        ).fetchone()["n"]
        == 0
    )
    assert conn.execute("SELECT * FROM resource_budgets ORDER BY id").fetchall() == before


def test_exa_cache_retains_real_charges_raw_provider_bytes_and_positive_company_hints(exa_query):
    args, report, budget, envelope = exa_query
    conn, store, *_ = args
    before = conn.execute("SELECT * FROM resource_budgets WHERE id=%s", (budget,)).fetchone()
    retain_search(*args, report)
    assert retained_search(*args, uuid4()) == report
    assert (
        conn.execute("SELECT * FROM resource_budgets WHERE id=%s", (budget,)).fetchone() == before
    )
    assert conn.execute("SELECT count(*) n FROM budget_reservations").fetchone()["n"] == 2
    assert (
        json.loads(store.read(report["artifact"]["sha256"], max_bytes=8192))["provider_response"]
        == envelope["provider_response"]
    )
    row = {
        "canonical_name": "Synthetic Cafe",
        "country": "CA",
        "fields": {"normalized": {"business_phone": "5192172389"}},
    }
    assert (
        website_hints(row, search_results(store, report))[0]["url"]
        == "https://www.synthetic.example.com/"
    )
    # Even a funded, complete response is not the missing original provider.
    assert (
        review_searches(
            row,
            [{"request": args[-1], "report": report}],
            store,
            [args[-1]["query"]],
            policy_version="bounded-website-presence-v8",
        )
        is None
    )


@pytest.mark.parametrize(
    "case", ["quota", "old_window", "wrong_profile", "unfunded", "edited_response", "edited_result"]
)
def test_exa_cache_rejects_forged_quota_or_normalization_and_unfunded_capture(exa_query, case):
    args, report, _, envelope = exa_query
    conn, store, *_ = args
    if case in {"quota", "old_window", "wrong_profile"}:
        changes = {
            "quota": {"acquisition.exa_quota_ordinal": 41},
            "old_window": {
                "acquisition.exa_quota_start": (datetime.now(UTC) - timedelta(days=2)).isoformat()
            },
            "wrong_profile": {"acquisition.search_profile": "other"},
        }[case]
        conn.execute(
            "UPDATE budget_reservations SET extensions=extensions||%s WHERE id=%s",
            (Jsonb(changes), report["reservation_id"]),
        )
    elif case == "unfunded":
        report["reservation_id"] = str(uuid4())
    else:
        if case == "edited_response":
            envelope["provider_response"] = envelope["provider_response"].replace(
                "Synthetic Cafe", "Another Company"
            )
        else:
            envelope["results"][0]["url"] = "https://other.example.com/"
        saved = store.put(
            io.BytesIO(json.dumps(envelope, separators=(",", ":")).encode()), max_bytes=8192
        )
        report["artifact"] = {"sha256": saved.sha256, "byte_count": saved.byte_count}
    with pytest.raises(ValueError):
        validate_report(*args, report)


@pytest.mark.parametrize("hint_state", ["valid", "invalid", "absent"])
def test_research_worker_can_find_a_site_for_a_registered_business_without_a_directory_hint(
    exa_query, identity_candidate, database, monkeypatch, hint_state
):
    from bizdar.discovery import research
    from bizdar.discovery.gap_candidates import DirectoryHint
    from bizdar.discovery.research import enqueue_research, publish_identity, research_once

    args, report, budget, _ = exa_query
    conn, store, root, binary, artifact_root, folder, _ = args
    identity_store, old, packet, row, _, artifacts = identity_candidate
    publish_identity(
        conn, identity_store, old, packet, row, {"outcome": "unresolved", "identity": None}, []
    )
    original = conn.execute(
        "SELECT extensions FROM budget_reservations WHERE id<>%s ORDER BY created_at LIMIT 1",
        (report["reservation_id"],),
    ).fetchone()
    assert original is not None
    # A real settled legacy reservation backs this synthetic explicit-gap hint.
    from bizdar.discovery.search_cache import input_reference

    legacy_request = dict(
        args[-1],
        version="local-business-search-v1",
        origin="http://127.0.0.1:1",
        engines=["brave", "duckduckgo"],
    )
    saved_input = store.put(io.BytesIO(canonical(legacy_request)), max_bytes=4096)
    result = {
        "url": "https://www.ibegin.com/directory/ca/ontario/town/synthetic-cafe/",
        "title": "Synthetic Cafe",
        "content": "Telephone: 519-217-2389 · Website URL: n/a",
    }
    raw = store.put(
        io.BytesIO(canonical({"results": [result], "unresponsive_engines": []})), max_bytes=4096
    )
    reservation = conn.execute(
        "SELECT id,created_at FROM budget_reservations WHERE id<>%s ORDER BY created_at LIMIT 1",
        (report["reservation_id"],),
    ).fetchone()
    hint_report = dict(
        report,
        version="local-business-search-run-v1",
        input_ref=saved_input.ref,
        reservation_id=str(reservation["id"]),
        artifact={"sha256": raw.sha256, "byte_count": raw.byte_count},
        candidates=[{"url": result["url"], "title": result["title"]}],
        conservative_requests=2,
        conservative_bytes=18 << 20,
    )
    assert input_reference(legacy_request) == saved_input.ref
    validate_report(conn, store, root, binary, artifact_root, folder, legacy_request, hint_report)
    saved = store.put(io.BytesIO(canonical(hint_report)), max_bytes=64 << 10)
    hint = DirectoryHint(
        report_ref=saved.ref if hint_state == "valid" else "urn:sha256:" + "0" * 64,
        url=result["url"],
    )
    assert enqueue_research(
        conn,
        store,
        "b" * 64,
        ["CA"],
        1,
        directory_hints={row["source_record_id"]: hint} if hint_state != "absent" else {},
    )
    calls, captures = [], []
    until = datetime.now(UTC) + timedelta(minutes=5)

    def search(*call):
        selected = call[6]
        calls.append(selected["engines"])
        if selected["engines"] == ["exa"]:
            assert selected == args[-1]
            validate_report(conn, store, root, binary, artifact_root, folder, selected, report)
            return report, True
        return {"status": "deferred", "available_at": until.isoformat()}, False

    def capture(*call):
        captures.append(call[4])
        return {"status": "captured"}, artifacts[0]

    monkeypatch.setattr(research, "search_query", search)
    monkeypatch.setattr(research, "capture_site", capture)
    outcome = research_once(
        database.dsn,
        root,
        binary,
        {
            "BIZDAR_RESEARCH_ARTIFACTS": str(artifact_root),
            "BIZDAR_SEARCH_ORIGIN": "http://127.0.0.1:1",
        },
        store,
        budget,
        "b" * 64,
    )
    assert ["exa"] in calls
    assert outcome["outcome"] == "verified"
    assert captures == ["https://www.synthetic.example.com/"]
    job = conn.execute(
        "SELECT result_ref FROM jobs WHERE job_type='identity_resolve' "
        "AND extensions->>'identity.recipe_sha256'=%s",
        ("b" * 64,),
    ).fetchone()
    persisted = json.loads(store.read(job["result_ref"][11:], max_bytes=256 << 10))
    assert persisted["search_input_ref"] == report["input_ref"]
    assert persisted["search_engines"] == ["exa"] and persisted.get("presence") is None


@pytest.mark.parametrize("exa_query", [False], indirect=True)
@pytest.mark.parametrize("case", ["valid", "wrong_query", "unfunded", "exa_first", "exa_held"])
def test_directory_v6_replays_independent_brave_exa_and_keeps_older_provider_rules(
    directory_candidate, exa_query, database, monkeypatch, case
):
    from test_directory_presence import independent_search

    from bizdar.api.data import WorkbenchData
    from bizdar.discovery import research
    from bizdar.discovery.directory_presence import current_reviews, derive, head
    from bizdar.recovery.snapshots import references

    conn, store, claim, packet, row, result, artifact, context, *_ = directory_candidate
    root, binary, artifact_root, folder = context
    exa_args, exa_report, _, _ = exa_query
    retain_search(*exa_args, exa_report)
    first = independent_search(directory_candidate, "brave", seconds_old=30)
    second = {"request": exa_args[-1], "report": exa_report}
    assert first["request"]["query"] == second["request"]["query"]
    origin = first["request"]["origin"]
    if case in {"exa_first", "exa_held"}:
        first, second = second, first
    until = datetime.now(UTC) + timedelta(minutes=10)
    calls = []

    def secondary(*args):
        calls.append(args[6]["engines"])
        if args[6]["engines"] == ["duckduckgo"] or case == "exa_held":
            return {"status": "deferred", "available_at": until.isoformat()}, False
        assert args[6] == second["request"]
        return second["report"], True

    monkeypatch.setattr(research, "search_query", secondary)
    before = conn.execute("SELECT * FROM resource_budgets ORDER BY id").fetchall()
    items = research.complete_directory_search(
        conn,
        store,
        root,
        binary,
        {"BIZDAR_RESEARCH_ARTIFACTS": str(artifact_root), "BIZDAR_SEARCH_ORIGIN": origin},
        folder,
        uuid4(),
        row["business_id"],
        claim,
        artifact,
        first["request"],
        first["report"],
    )
    if case == "exa_held":
        assert calls == [["brave"]]
        assert items == {"outcome": "deferred", "available_at": until.isoformat()}
        job = conn.execute(
            "SELECT status,available_at FROM jobs WHERE id=%s", (claim.job_id,)
        ).fetchone()
        assert job["status"] == "pending" and job["available_at"] == until
        assert current_reviews(conn, store, root, artifact_root) == []
        assert conn.execute("SELECT * FROM resource_budgets ORDER BY id").fetchall() == before
        return
    assert calls == ([["brave"]] if case == "exa_first" else [["duckduckgo"], ["exa"]])
    assert items == [first, second]
    if case == "wrong_query":
        second["request"] = dict(second["request"], query=second["request"]["query"] + " elsewhere")
    elif case == "unfunded":
        second["report"] = dict(second["report"], reservation_id=str(uuid4()))
    result.update(
        search_ref=first["report"]["artifact"],
        search_input_ref=first["report"]["input_ref"],
        directory_searches=[first, second],
    )
    published = research.publish_identity(
        conn, store, claim, packet, row, result, [artifact], presence_context=context
    )
    assert bool(published.get("directory_website_gap")) is (case in {"valid", "exa_first"})
    if case in {"valid", "exa_first"}:
        proof = current_reviews(conn, store, root, artifact_root)[0]
        assert proof["version"] == "explicit-directory-website-gap-v7"
        assert datetime.fromisoformat(proof["valid_until"]) == min(
            datetime.fromisoformat(item["report"]["captured_at"]) for item in [first, second]
        ) + timedelta(days=1)
        assert exa_report["artifact"]["sha256"] in references(proof)
        assert (
            derive(
                conn,
                store,
                root,
                binary,
                artifact_root,
                folder,
                head(conn, row["business_id"]),
                policy_version="explicit-directory-website-gap-v5",
            )
            is None
        )
        data = WorkbenchData(
            database.dsn, database.dsn, artifact_root, source_root=root
        ).discovery()
        assert data["directory_website_gap_count"] == data["qualified_count"] == 1
        assert data["corroborated_sites"] == 0
    else:
        assert current_reviews(conn, store, root, artifact_root) == []
    assert conn.execute("SELECT * FROM resource_budgets ORDER BY id").fetchall() == before


@pytest.mark.parametrize("exa_query", [True, "embedded_rule"], indirect=True)
def test_directory_v6_exa_embedded_company_website_still_blocks_a_gap(
    directory_candidate, exa_query
):
    from test_directory_presence import independent_search

    from bizdar.discovery import research
    from bizdar.discovery.directory_presence import current_reviews

    conn, store, claim, packet, row, result, artifact, context, *_ = directory_candidate
    root, binary, artifact_root, _ = context
    args, report, _, _ = exa_query
    retain_search(*args, report)
    first = independent_search(directory_candidate, "brave")
    result.update(
        search_ref=first["report"]["artifact"],
        search_input_ref=first["report"]["input_ref"],
        directory_searches=[first, {"request": args[-1], "report": report}],
    )
    published = research.publish_identity(
        conn, store, claim, packet, row, result, [artifact], presence_context=context
    )
    assert (
        not published.get("directory_website_gap")
        and current_reviews(conn, store, root, artifact_root) == []
    )


@pytest.mark.parametrize("exa_query", ["reviewed", "reviewed_with_website"], indirect=True)
def test_directory_v7_recognizes_reviewed_publisher_but_keeps_old_proof_and_embedded_sites(
    directory_candidate, exa_query, database
):
    from test_directory_presence import independent_search

    from bizdar.api.data import WorkbenchData
    from bizdar.discovery import research
    from bizdar.discovery.directory_presence import current_reviews, derive, head

    conn, store, claim, packet, row, result, artifact, context, *_ = directory_candidate
    root, binary, artifact_root, folder = context
    args, report, _, envelope = exa_query
    has_website = "www.synthetic.example.com" in envelope["provider_response"]
    retain_search(*args, report)
    first = independent_search(directory_candidate, "brave")
    result.update(
        search_ref=first["report"]["artifact"],
        search_input_ref=first["report"]["input_ref"],
        directory_searches=[first, {"request": args[-1], "report": report}],
    )
    before = conn.execute("SELECT * FROM resource_budgets ORDER BY id").fetchall()
    published = research.publish_identity(
        conn, store, claim, packet, row, result, [artifact], presence_context=context
    )
    assert bool(published.get("directory_website_gap")) is (not has_website)
    assert (
        derive(
            conn,
            store,
            root,
            binary,
            artifact_root,
            folder,
            head(conn, row["business_id"]),
            policy_version="explicit-directory-website-gap-v6",
        )
        is None
    )
    if has_website:
        assert current_reviews(conn, store, root, artifact_root) == []
    else:
        proof = current_reviews(conn, store, root, artifact_root)[0]
        assert proof["version"] == "explicit-directory-website-gap-v7"
        assert proof["captured_at"] == artifact.captured_at.isoformat()
        data = WorkbenchData(
            database.dsn, database.dsn, artifact_root, source_root=root
        ).discovery()
        assert data["directory_website_gap_count"] == 1 and data["qualified_count"] == 1
    assert conn.execute("SELECT * FROM resource_budgets ORDER BY id").fetchall() == before
