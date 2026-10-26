"""Real SQL leases/accounting, immutable bytes and Go replay for absence findings."""

import copy
import io
from datetime import UTC, datetime
from uuid import uuid4

import psycopg
import pytest
from test_identity_research import identity_candidate as identity_candidate
from test_identity_research import ingest_snapshot as ingest_snapshot
from test_search_cache import acquisition_binary as acquisition_binary
from test_search_cache import cached_query as cached_query

from bizdar.api.data import WorkbenchData
from bizdar.contracts.api import SuppressionCommand
from bizdar.contracts.jobs import BudgetReservation
from bizdar.discovery.presence import current_reviews, evaluate, queries
from bizdar.discovery.preview import canonical
from bizdar.discovery.research import publish_identity
from bizdar.platform.budgets import BudgetLedger
from bizdar.platform.suppressions import suppress

pytestmark = pytest.mark.integration


@pytest.fixture
def absence_proof(database, identity_candidate, cached_query):
    store, claim, packet, row, _, _ = identity_candidate
    args, template, budget = cached_query
    conn, _, root, binary, artifact_root, folder, original_request = args
    searches = []
    candidates = [
        {"url": "https://www.canpages.ca/synthetic-519-217-2389", "title": "Synthetic Cafe"},
        {"url": "https://www.yellowpages.ca/synthetic", "title": "Synthetic Cafe"},
    ]
    for query in queries(row):
        request = dict(original_request, query=query)
        saved = store.put(io.BytesIO(canonical(request)), max_bytes=4096)
        raw = store.put(
            io.BytesIO(canonical({"results": candidates, "unresponsive_engines": []})),
            max_bytes=4096,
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
        report = dict(
            template,
            input_ref=saved.ref,
            reservation_id=str(reservation.reservation_id),
            captured_at=datetime.now(UTC)
            .replace(microsecond=123456)
            .isoformat()
            .replace("+00:00", "Z"),
            artifact={"sha256": raw.sha256, "byte_count": raw.byte_count},
            candidates=candidates,
        )
        searches.append({"request": request, "report": report})
    proof = evaluate(row, searches, store)
    assert proof is not None
    result = {
        "outcome": "unresolved",
        "identity": None,
        "presence": proof,
        "presence_searches": searches,
    }
    return conn, store, claim, packet, row, result, (root, binary, artifact_root, folder)


def test_presence_is_visible_from_exact_replayed_queries_and_removed_on_opt_out(
    database, absence_proof
):
    conn, store, claim, packet, row, result, context = absence_proof
    publish_identity(conn, store, claim, packet, row, result, [], presence_context=context)
    root, _, artifact_root, _ = context
    leads = current_reviews(conn, store, root, artifact_root)
    assert len(leads) == 1 and leads[0]["problem"] == "no_official_website_found"
    data = WorkbenchData(database.dsn, database.dsn, artifact_root, source_root=root).discovery()
    assert data["no_website_review_count"] == data["qualified_count"] == 1
    assert data["corroborated_sites"] == 0
    assert conn.execute("SELECT count(*) AS n FROM predictions").fetchone()["n"] == 0
    suppress(
        conn,
        SuppressionCommand(
            schema_version="1.0",
            suppression_id=uuid4(),
            scope="business",
            target_key=str(packet.business_id),
            reason="Synthetic opt-out",
            effective_at=datetime.now(UTC),
        ),
    )
    assert current_reviews(conn, store, root, artifact_root) == []


def test_saved_absence_cannot_omit_a_company_website_in_a_directory_snippet(absence_proof):
    conn, store, claim, packet, row, original, context = absence_proof
    result = copy.deepcopy(original)
    report = result["presence_searches"][0]["report"]
    body = {
        "results": [
            dict(report["candidates"][0], content="Website: www.synthetic.example.com"),
            *report["candidates"][1:],
        ],
        "unresponsive_engines": [],
    }
    saved = store.put(io.BytesIO(canonical(body)), max_bytes=4096)
    report["artifact"] = {"sha256": saved.sha256, "byte_count": saved.byte_count}
    with pytest.raises(ValueError, match="presence proof does not replay"):
        publish_identity(conn, store, claim, packet, row, result, [], presence_context=context)
    assert (
        conn.execute(
            "SELECT count(*) AS n FROM audit_events WHERE payload->'presence' IS NOT NULL"
        ).fetchone()["n"]
        == 0
    )


@pytest.mark.parametrize(
    "case", ["forged_candidates", "unsettled", "stale_lease", "missing_context"]
)
def test_presence_cannot_bypass_search_replay_accounting_or_lease_fencing(absence_proof, case):
    conn, store, claim, packet, row, original, context = absence_proof
    result = copy.deepcopy(original)
    if case == "forged_candidates":
        result["presence_searches"][0]["report"]["candidates"] = []
    elif case == "unsettled":
        conn.execute(
            "UPDATE budget_reservations SET state='held',requests_used=NULL,"
            "bytes_used=NULL,settled_at=NULL WHERE id=%s",
            (result["presence_searches"][0]["report"]["reservation_id"],),
        )
    elif case == "stale_lease":
        conn.execute(
            "UPDATE jobs SET lease_until=clock_timestamp()-interval '1 second' WHERE id=%s",
            (claim.job_id,),
        )
    with pytest.raises((ValueError, psycopg.DatabaseError)):
        publish_identity(
            conn,
            store,
            claim,
            packet,
            row,
            result,
            [],
            presence_context=None if case == "missing_context" else context,
        )
    assert (
        conn.execute(
            "SELECT count(*) AS n FROM audit_events WHERE "
            "payload->'presence'->>'problem'='no_official_website_found'"
        ).fetchone()["n"]
        == 0
    )


def test_presence_disappears_if_registry_source_changes(absence_proof):
    conn, store, claim, packet, row, result, context = absence_proof
    publish_identity(conn, store, claim, packet, row, result, [], presence_context=context)
    conn.execute(
        "UPDATE source_records SET fields=fields||'{\"changed\":true}'::jsonb WHERE id=%s",
        (packet.source_record_id,),
    )
    assert current_reviews(conn, store, context[0], context[2]) == []


def test_missing_site_research_revisits_unresolved_after_fresh_businesses(
    database, ingest_snapshot, tmp_path
):
    from test_acquisition_ingest import queued

    from bizdar.discovery.pipeline import _audit
    from bizdar.discovery.research import enqueue_research
    from bizdar.ingest.worker import run_once

    run, policy, store = ingest_snapshot
    raw = (
        b"business_name,business_id,country_code,business_phone\n"
        b"Synthetic Fresh Cafe,001,CA,5192172389\n"
        b"Synthetic Unresolved Cafe,002,CA,5192172390\n"
        b"Synthetic Ambiguous Cafe,003,CA,5192172391\n"
    )
    source = store.put(io.BytesIO(raw), max_bytes=4096)
    run["results"][0]["capture"]["artifact"] = {
        "sha256": source.sha256,
        "byte_count": source.byte_count,
    }
    run["results"][0]["capture"]["hops"][0]["body_bytes"] = source.byte_count
    queued(database, (run, policy, store))
    run_once(database.dsn, tmp_path / "artifacts", policy)
    with database.connect() as conn:
        ambiguous = conn.execute(
            "SELECT id FROM businesses WHERE canonical_name='Synthetic Ambiguous Cafe'"
        ).fetchone()["id"]
        _audit(
            conn,
            ambiguous,
            "discovery.identity_checked",
            {
                "outcome": "unresolved",
                "captured_site_count": 2,
                "reasons": ["no_first_party_registry_phone_and_owned_name_match"],
            },
            reason="Synthetic earlier ambiguous-site research",
        )
        _audit(
            conn,
            ambiguous,
            "discovery.website_readiness_checked",
            {"outcome": "no_supported_gap"},
            reason="Synthetic prior website check",
        )
        business = conn.execute(
            "SELECT id FROM businesses WHERE canonical_name='Synthetic Unresolved Cafe'"
        ).fetchone()["id"]
        _audit(
            conn,
            business,
            "discovery.identity_checked",
            {
                "outcome": "unresolved",
                "captured_site_count": 0,
                "reasons": ["no_first_party_registry_phone_and_owned_name_match"],
            },
            reason="Synthetic previous research",
        )
        fresh = conn.execute(
            "SELECT id FROM businesses WHERE canonical_name='Synthetic Fresh Cafe'"
        ).fetchone()["id"]
        for capacity, expected in [(1, fresh), (2, business), (3, ambiguous)]:
            jobs = enqueue_research(conn, store, "c" * 64, ["CA"], capacity)
            assert len(jobs) == 1
            assert (
                conn.execute("SELECT entity_id FROM jobs WHERE id=%s", (jobs[0],)).fetchone()[
                    "entity_id"
                ]
                == expected
            )


def test_phone_search_cooldown_preserves_pending_job_and_first_query(
    absence_proof, database, monkeypatch
):
    from datetime import timedelta

    from bizdar.discovery import research as module
    from bizdar.platform.jobs import JobQueue

    conn, store, claim, packet, row, result, context = absence_proof
    root, binary, artifact_root, _ = context
    JobQueue(conn).fail(
        claim.job_id,
        claim.lease_token,
        kind="synthetic_retry",
        retryable=True,
        available_at=datetime.now(UTC),
    )
    until = datetime.now(UTC) + timedelta(seconds=30)
    calls = []

    def query(*args):
        request = args[6]
        calls.append(request["query"])
        if len(calls) == 1:
            return result["presence_searches"][0]["report"], True
        return {"status": "deferred", "available_at": until.isoformat()}, False

    monkeypatch.setattr(module, "search_query", query)
    outcome = module.research_once(
        database.dsn,
        root,
        binary,
        {
            "BIZDAR_SEARCH_ORIGIN": "http://127.0.0.1:1",
            "BIZDAR_RESEARCH_ARTIFACTS": str(artifact_root),
        },
        store,
        uuid4(),
        packet.recipe_sha256,
    )
    assert outcome["outcome"] == "deferred" and calls == queries(row)
    state = conn.execute(
        "SELECT status,available_at FROM jobs WHERE id=%s", (claim.job_id,)
    ).fetchone()
    assert state["status"] == "pending" and state["available_at"] == until
    assert (
        conn.execute(
            "SELECT count(*) AS n FROM audit_events WHERE action='discovery.identity_checked'"
        ).fetchone()["n"]
        == 0
    )
