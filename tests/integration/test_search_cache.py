"""Real SQL ledger plus the actual offline Go parser; no HTTP search is mocked as success."""

import copy
import hashlib
import io
import json
import os
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from psycopg.types.json import Jsonb
from test_acquisition_catalogs import acquisition_binary as acquisition_binary
from test_identity_research import identity_candidate as identity_candidate
from test_identity_research import ingest_snapshot as ingest_snapshot

from bizdar.contracts.jobs import BudgetReservation
from bizdar.discovery.preview import canonical
from bizdar.discovery.research import enqueue_research, publish_identity, research_once
from bizdar.discovery.search_cache import (
    input_reference,
    retain_search,
    retained_search,
    validate_report,
)
from bizdar.platform.artifacts import ArtifactStore
from bizdar.platform.budgets import BudgetLedger
from bizdar.platform.search_limits import PROFILE, VERSION, allowance
from tests.support.paths import ROOT

pytestmark = pytest.mark.integration


@pytest.fixture
def cached_query(database, tmp_path, acquisition_binary):
    artifact_root = tmp_path / "artifacts"
    folder = tmp_path / "current-job"
    folder.mkdir(mode=0o700)
    request = {
        "version": "local-business-search-v1",
        "origin": "http://127.0.0.1:1",
        "query": 'synthetic cafe "519-217-2389" Canada',
        "engines": ["brave", "duckduckgo"],
    }
    with ArtifactStore(artifact_root) as store, database.connect() as conn:
        original_input = store.put(io.BytesIO(canonical(request)), max_bytes=4096)
        raw = store.put(
            io.BytesIO(
                canonical(
                    {
                        "results": [{"url": "https://example.com/", "title": "Original"}],
                        "unresponsive_engines": [],
                    }
                )
            ),
            max_bytes=4096,
        )
        budget = conn.execute(
            "INSERT INTO resource_budgets(scope_key,window_start,window_end,"
            "max_requests,max_bytes) VALUES ('synthetic-cache',"
            "clock_timestamp()-interval '1 hour',clock_timestamp()+interval '1 day',"
            "100,67108864) RETURNING id"
        ).fetchone()["id"]
        conn.execute(
            "UPDATE resource_budgets SET kind_limits=%s WHERE id=%s",
            (Jsonb({"search": 100, "html": 100, "catalog": 100}), budget),
        )
        reservation = BudgetReservation(
            schema_version="1.0",
            reservation_id=uuid4(),
            budget_id=budget,
            request_allowance=2,
            byte_allowance=18 << 20,
            accounting="conservative",
            extensions={
                "acquisition.kind": "metasearch",
                "acquisition.engines": request["engines"],
                "acquisition.upstream_wire_bytes_known": False,
            },
        )
        ledger = BudgetLedger(conn)
        ledger.reserve(reservation)
        ledger.settle(reservation.reservation_id, requests_used=2, bytes_used=18 << 20)
        at = datetime.now(UTC).replace(microsecond=123456)
        report = {
            "version": "local-business-search-run-v1",
            "status": "captured",
            "input_ref": original_input.ref,
            "reservation_id": str(reservation.reservation_id),
            "artifact": {"sha256": raw.sha256, "byte_count": raw.byte_count},
            "captured_at": at.isoformat().replace("+00:00", "Z"),
            "candidates": [{"url": "https://example.com/", "title": "Original"}],
            "unresponsive_engines": [],
            "conservative_requests": 2,
            "conservative_bytes": 18 << 20,
            "upstream_wire_bytes_known": False,
        }
        args = (conn, store, ROOT, acquisition_binary, artifact_root, folder, request)
        yield args, report, budget


def test_repeated_cache_hits_keep_original_time_and_all_shared_charges(cached_query):
    args, report, budget = cached_query
    conn, store, *_ = args
    before = conn.execute("SELECT * FROM resource_budgets WHERE id=%s", (budget,)).fetchone()
    retain_search(*args, report)
    for _ in range(2):
        assert retained_search(*args, uuid4()) == report
    assert (
        conn.execute("SELECT * FROM resource_budgets WHERE id=%s", (budget,)).fetchone() == before
    )
    assert conn.execute("SELECT count(*) AS n FROM budget_reservations").fetchone()["n"] == 1
    assert (
        conn.execute(
            "SELECT count(*) AS n FROM audit_events WHERE action='discovery.search_retained'"
        ).fetchone()["n"]
        == 1
    )
    changed_request = {**args[-1], "query": "different query"}
    assert retained_search(*args[:-1], changed_request, uuid4()) is None


def test_real_go_host_hold_skips_other_queries_without_charges_and_keeps_cached_evidence(
    cached_query, tmp_path, database, monkeypatch
):
    from bizdar.discovery import research
    from bizdar.discovery.search_cooldown import SearchCooldowns

    args, captured, budget = cached_query
    conn, store, root, binary, artifact_root, folder, request = args
    state = tmp_path / "held-egress"
    state.mkdir(mode=0o700)
    until = (datetime.now(UTC) + timedelta(minutes=5)).replace(microsecond=123456)
    # Canonical Go state belongs only to this disposable test runtime. No live
    # provider is contacted; the real binary must reject at host admission.
    path = state / ("host-" + hashlib.sha256(b"search.brave.com").hexdigest() + ".json")
    path.write_text(
        json.dumps(
            {
                "version": "host-egress-deadline-v1",
                "host": "search.brave.com",
                "not_before": until.isoformat().replace("+00:00", "Z"),
            },
            separators=(",", ":"),
        )
        + "\n"
    )
    path.chmod(0o600)
    environment = dict(
        os.environ,
        BIZDAR_DATABASE_URL=database.dsn,
        BIZDAR_EGRESS_STATE_DIR=str(state),
        BIZDAR_RESEARCH_ARTIFACTS=str(artifact_root),
    )
    monkeypatch.setattr(research, "SEARCH_COOLDOWNS", SearchCooldowns())
    before = conn.execute("SELECT * FROM resource_budgets WHERE id=%s", (budget,)).fetchone()
    stage, launches = research._stage, []

    def observed_stage(*args):
        launches.append(args[4])
        return stage(*args)

    monkeypatch.setattr(research, "_stage", observed_stage)

    def query(selected):
        return research.search_query(
            conn, store, root, binary, environment, folder, selected, uuid4(), budget, "held-query"
        )

    first, cached = query(request)
    assert first["status"] == "deferred" and not cached
    assert datetime.fromisoformat(first["available_at"].replace("Z", "+00:00")) == until
    for index in range(30):
        deferred, cached = query(dict(request, query=f"Other synthetic business {index}"))
        assert deferred["deferred_by"] == "retained_host_cooldown" and not cached
        assert datetime.fromisoformat(deferred["available_at"]) == until
        assert set(deferred) == {"status", "error_kind", "available_at", "deferred_by"}
    assert launches == ["held-query"]
    assert json.loads(path.read_text())["not_before"] == until.isoformat().replace("+00:00", "Z")
    retain_search(*args, captured)
    assert query(request) == (captured, True)
    assert launches == ["held-query"]
    assert (
        conn.execute("SELECT * FROM resource_budgets WHERE id=%s", (budget,)).fetchone() == before
    )
    assert conn.execute("SELECT count(*) n FROM budget_reservations").fetchone()["n"] == 1


@pytest.mark.parametrize("matching_phone", [True, False])
def test_directory_snippet_website_is_captured_but_never_becomes_identity_or_absence_by_itself(
    database, cached_query, identity_candidate, monkeypatch, matching_phone
):
    from bizdar.discovery import directory_presence
    from bizdar.discovery import research as module

    args, template, budget = cached_query
    conn, store, root, binary, artifact_root, *_ = args
    identity_store, old, packet, row, _, artifacts = identity_candidate
    publish_identity(
        conn, identity_store, old, packet, row, {"outcome": "unresolved", "identity": None}, []
    )
    candidates = [
        {"url": "https://www.canpages.ca/synthetic-519-217-2389", "title": "Synthetic Cafe"},
        {"url": "https://www.yellowpages.ca/synthetic", "title": "Synthetic Cafe"},
    ]
    raw = store.put(
        io.BytesIO(
            canonical(
                {
                    "results": [
                        dict(candidates[0], content="Website · example.com"),
                        candidates[1],
                    ],
                    "unresponsive_engines": [],
                }
            )
        ),
        max_bytes=4096,
    )
    report = dict(
        template,
        candidates=candidates,
        artifact={"sha256": raw.sha256, "byte_count": raw.byte_count},
    )
    retain_search(*args, report)
    conn.execute(
        "UPDATE resource_budgets SET kind_limits=kind_limits||'{\"search\":0}'::jsonb WHERE id=%s",
        (budget,),
    )
    enqueue_research(conn, store, "b" * 64, ["CA"], 1)
    artifact = artifacts[0]
    if not matching_phone:
        body = store.read(artifact.sha256, max_bytes=4096).replace(b"519-217-2389", b"519-217-2388")
        saved = store.put(io.BytesIO(body), max_bytes=4096)
        artifact = artifact.model_copy(
            update={
                "artifact_id": uuid4(),
                "sha256": saved.sha256,
                "path": saved.path,
                "byte_count": saved.byte_count,
            }
        )
    calls = []

    def captured_site(*call, **kwargs):
        calls.append(call[4])
        return {"status": "captured"}, artifact

    def no_extra_search_or_directory(*args, **kwargs):
        pytest.fail("positive snippet website caused an extra search or a negative directory probe")

    monkeypatch.setattr(module, "capture_site", captured_site)
    monkeypatch.setattr(module, "_stage", no_extra_search_or_directory)
    monkeypatch.setattr(directory_presence, "capture_listing", no_extra_search_or_directory)
    result = research_once(
        database.dsn,
        root,
        binary,
        {
            "BIZDAR_SEARCH_ORIGIN": args[-1]["origin"],
            "BIZDAR_RESEARCH_ARTIFACTS": str(artifact_root),
        },
        store,
        budget,
        "b" * 64,
    )
    assert calls == ["https://example.com/"]
    assert result["outcome"] == ("verified" if matching_phone else "unresolved")
    assert result["website_link_hints"][0]["source_url"] == candidates[0]["url"]
    assert "presence" not in result
    assert not result.get("directory_website_gap")
    assert conn.execute("SELECT count(*) AS n FROM budget_reservations").fetchone()["n"] == 1


@pytest.fixture
def bounded_query(cached_query):
    args, legacy, budget = cached_query
    conn, store, *_, request = args
    raw = store.put(
        io.BytesIO(
            canonical(
                {
                    "results": legacy["candidates"],
                    "unresponsive_engines": [],
                    "_bizdar_search_profile": PROFILE,
                }
            )
        ),
        max_bytes=4096,
    )
    reservation = BudgetReservation(
        schema_version="1.0",
        reservation_id=uuid4(),
        budget_id=budget,
        request_allowance=2,
        byte_allowance=allowance(2),
        accounting="conservative",
        extensions={
            "acquisition.kind": "metasearch",
            "acquisition.engines": request["engines"],
            "acquisition.upstream_wire_bytes_known": False,
            "acquisition.search_profile": PROFILE,
        },
    )
    ledger = BudgetLedger(conn)
    ledger.reserve(reservation)
    ledger.settle(reservation.reservation_id, requests_used=2, bytes_used=allowance(2))
    return (
        args,
        dict(
            legacy,
            version=VERSION,
            reservation_id=str(reservation.reservation_id),
            conservative_bytes=allowance(2),
            artifact={"sha256": raw.sha256, "byte_count": raw.byte_count},
        ),
        budget,
    )


def test_bounded_and_legacy_cache_replay_share_logical_request_without_refunds(
    cached_query, bounded_query
):
    args, legacy, budget = cached_query
    conn, *_ = args
    _, bounded, _ = bounded_query
    before = conn.execute("SELECT * FROM resource_budgets WHERE id=%s", (budget,)).fetchone()
    retain_search(*args, legacy)
    retain_search(*args, bounded)
    assert retained_search(*args, uuid4()) == bounded
    assert (
        conn.execute("SELECT * FROM resource_budgets WHERE id=%s", (budget,)).fetchone() == before
    )
    assert before["bytes_committed"] == (18 << 20) + allowance(2)


@pytest.mark.parametrize("failure", ["capture_version", "profile_tag", "profile_body", "allowance"])
def test_bounded_cache_cannot_downgrade_or_omit_its_enforced_profile(bounded_query, failure):
    args, original, _ = bounded_query
    conn, store, *_ = args
    report = copy.deepcopy(original)
    if failure == "capture_version":
        report["version"] = "local-business-search-run-v1"
    elif failure == "profile_tag":
        conn.execute(
            "UPDATE budget_reservations SET "
            "extensions=extensions-'acquisition.search_profile' WHERE id=%s",
            (report["reservation_id"],),
        )
    elif failure == "profile_body":
        raw = store.put(
            io.BytesIO(canonical({"results": report["candidates"], "unresponsive_engines": []})),
            max_bytes=4096,
        )
        report["artifact"] = {"sha256": raw.sha256, "byte_count": raw.byte_count}
    else:
        report["conservative_bytes"] = 18 << 20
    with pytest.raises(ValueError):
        retain_search(*args, report)


@pytest.mark.parametrize(
    "failure", ["held", "wrong_engines", "wrong_bytes", "candidate", "timestamp"]
)
def test_uncertain_mismatched_or_forged_reports_cannot_enter_cache(cached_query, failure):
    args, original, _ = cached_query
    conn, *_ = args
    report = copy.deepcopy(original)
    if failure == "held":
        conn.execute(
            "UPDATE budget_reservations SET state='held',requests_used=NULL,"
            "bytes_used=NULL,settled_at=NULL WHERE id=%s",
            (report["reservation_id"],),
        )
    elif failure == "wrong_engines":
        conn.execute(
            "UPDATE budget_reservations SET extensions=%s WHERE id=%s",
            (
                Jsonb({"acquisition.kind": "metasearch", "acquisition.engines": ["brave"]}),
                report["reservation_id"],
            ),
        )
    elif failure == "wrong_bytes":
        conn.execute(
            "UPDATE budget_reservations SET bytes_used=1 WHERE id=%s", (report["reservation_id"],)
        )
    elif failure == "candidate":
        report["candidates"][0]["url"] = "https://invented.example.com/"
    else:
        report["captured_at"] = (datetime.now(UTC) + timedelta(hours=2)).isoformat()
    with pytest.raises(ValueError):
        retain_search(*args, report)
    assert (
        conn.execute(
            "SELECT count(*) AS n FROM audit_events WHERE action='discovery.search_retained'"
        ).fetchone()["n"]
        == 0
    )


def test_cache_age_uses_original_reservation_time_not_new_event_time(cached_query):
    args, report, _ = cached_query
    retain_search(*args, report)
    at = datetime.fromisoformat(report["captured_at"].replace("Z", "+00:00"))
    with pytest.raises(ValueError, match="stale"):
        validate_report(*args, report, now=at + timedelta(days=1, minutes=1))


def test_partial_engine_results_have_a_shorter_cache_lifetime(cached_query):
    args, original, _ = cached_query
    _, store, *_ = args
    report = copy.deepcopy(original)
    report["unresponsive_engines"] = [["duckduckgo", "timeout"]]
    raw = store.put(
        io.BytesIO(
            canonical(
                {
                    "results": original["candidates"],
                    "unresponsive_engines": report["unresponsive_engines"],
                }
            )
        ),
        max_bytes=4096,
    )
    report["artifact"] = {"sha256": raw.sha256, "byte_count": raw.byte_count}
    retain_search(*args, report)
    at = datetime.fromisoformat(report["captured_at"].replace("Z", "+00:00"))
    with pytest.raises(ValueError, match="stale"):
        validate_report(*args, report, now=at + timedelta(minutes=16))


@pytest.mark.parametrize("cache_hit", [False, True])
def test_worker_holds_before_unfunded_search_or_capture_and_reschedules_to_window_end(
    database, cached_query, identity_candidate, monkeypatch, cache_hit
):
    from bizdar.discovery import research as module

    args, report, budget = cached_query
    conn, store, root, binary, artifact_root, *_ = args
    identity_store, old, packet, row, _, _ = identity_candidate
    publish_identity(
        conn, identity_store, old, packet, row, {"outcome": "unresolved", "identity": None}, []
    )
    if cache_hit:
        retain_search(*args, report)
    conn.execute(
        "UPDATE resource_budgets SET max_bytes=bytes_committed+%s WHERE id=%s",
        (0 if cache_hit else 1 << 20, budget),
    )
    new = enqueue_research(conn, store, "b" * 64, ["CA"], 1)[0]

    def forbidden(*args, **kwargs):
        pytest.fail("unfunded public transport was dispatched")

    monkeypatch.setattr(module, "_stage", forbidden)
    monkeypatch.setattr(module, "capture_site", forbidden)
    outcome = research_once(
        database.dsn,
        root,
        binary,
        {
            "BIZDAR_SEARCH_ORIGIN": args[-1]["origin"],
            "BIZDAR_RESEARCH_ARTIFACTS": str(artifact_root),
        },
        store,
        budget,
        "b" * 64,
    )
    assert outcome["outcome"] == "budget_held"
    state = conn.execute(
        "SELECT status,available_at,last_error->>'kind' AS kind FROM jobs WHERE id=%s", (new,)
    ).fetchone()
    assert state["status"] == "pending" and state["kind"] == "acquisition_budget_held"
    assert (
        state["available_at"]
        >= conn.execute(
            "SELECT window_end FROM resource_budgets WHERE id=%s", (budget,)
        ).fetchone()["window_end"]
    )
    assert conn.execute("SELECT count(*) AS n FROM budget_reservations").fetchone()["n"] == 1


def test_cached_query_can_advance_identity_with_zero_new_search_quota(
    database, cached_query, identity_candidate, monkeypatch
):
    from bizdar.discovery import research as module

    args, report, budget = cached_query
    conn, store, root, binary, artifact_root, *_ = args
    identity_store, old, packet, row, _, artifacts = identity_candidate
    publish_identity(
        conn, identity_store, old, packet, row, {"outcome": "unresolved", "identity": None}, []
    )
    retain_search(*args, report)
    conn.execute(
        "UPDATE resource_budgets SET kind_limits=kind_limits||'{\"search\":0}'::jsonb WHERE id=%s",
        (budget,),
    )
    enqueue_research(conn, store, "b" * 64, ["CA"], 1)

    def no_search(*args, **kwargs):
        pytest.fail("cache hit sent a new search query")

    monkeypatch.setattr(module, "_stage", no_search)
    calls = []

    def captured_site(*args, **kwargs):
        calls.append(args[4])
        charge = BudgetReservation(
            schema_version="1.0",
            reservation_id=uuid4(),
            budget_id=budget,
            request_allowance=1,
            byte_allowance=(2 << 20) + 1,
            accounting="conservative",
            extensions={"acquisition.kind": "business_html"},
        )
        ledger = BudgetLedger(conn)
        ledger.reserve(charge)
        ledger.settle(charge.reservation_id, requests_used=1, bytes_used=artifacts[0].byte_count)
        return {"status": "captured", "input_ref": "urn:sha256:" + "d" * 64}, artifacts[0]

    monkeypatch.setattr(module, "capture_site", captured_site)
    outcome = research_once(
        database.dsn,
        root,
        binary,
        {
            "BIZDAR_SEARCH_ORIGIN": args[-1]["origin"],
            "BIZDAR_RESEARCH_ARTIFACTS": str(artifact_root),
        },
        store,
        budget,
        "b" * 64,
    )
    assert outcome["outcome"] == "verified" and outcome["search_cache_hit"] is True
    assert calls == ["https://example.com/"]
    counts = conn.execute(
        "SELECT requests_committed,kind_committed FROM resource_budgets WHERE id=%s", (budget,)
    ).fetchone()
    assert counts["requests_committed"] == 3
    assert counts["kind_committed"] == {"search": 1, "html": 1}


@pytest.mark.parametrize("forged_body", [False, True])
def test_legacy_recovery_requires_body_bound_by_immutable_identity_result(
    database, cached_query, identity_candidate, forged_body
):
    args, report, _ = cached_query
    conn, store, _, _, artifact_root, *_ = args
    identity_store, claim, packet, row, result, artifacts = identity_candidate
    result.update(
        recipe_sha256=packet.recipe_sha256,
        search_input_ref=input_reference(args[-1]),
        search_ref=report["artifact"],
    )
    with database.connect() as writer:
        publish_identity(writer, identity_store, claim, packet, row, result, artifacts)
    legacy = copy.deepcopy(report)
    if forged_body:
        raw = store.put(
            io.BytesIO(
                canonical(
                    {
                        "results": [{"url": "https://invented.example.com/", "title": "Forged"}],
                        "unresponsive_engines": [],
                    }
                )
            ),
            max_bytes=4096,
        )
        legacy["artifact"] = {"sha256": raw.sha256, "byte_count": raw.byte_count}
        legacy["candidates"] = [{"url": "https://invented.example.com/", "title": "Forged"}]
    path = artifact_root.parent / "research" / str(claim.job_id) / "search.json"
    path.parent.mkdir(parents=True, mode=0o700)
    path.write_bytes(canonical(legacy))
    path.chmod(0o600)
    reused = retained_search(*args, packet.business_id)
    assert reused == (None if forged_body else report)
    assert conn.execute(
        "SELECT count(*) AS n FROM audit_events WHERE action='discovery.search_retained'"
    ).fetchone()["n"] == (0 if forged_body else 1)
