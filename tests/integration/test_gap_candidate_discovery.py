"""Priority hints over the real source registry; synthetic search inputs only."""

import hashlib
import io
from datetime import UTC, datetime, timedelta

import pytest
from psycopg.types.json import Jsonb
from test_daily_delivery import repair_prospects as repair_prospects
from test_identity_research import identity_candidate as identity_candidate
from test_identity_research import ingest_snapshot as ingest_snapshot

from bizdar.discovery import gap_candidates, research
from bizdar.discovery.budget_gate import AcquisitionBudgetHeld
from bizdar.discovery.preview import canonical, strict_json
from bizdar.platform.jobs import JobQueue
from tests.support.paths import ROOT

pytestmark = pytest.mark.integration
PROFILE_QUERY = 'site:ibegin.com/directory/ca/ synthetic cafe "519-217-2389" Canada'


def test_unfunded_hint_search_does_not_block_normal_registry_research(
    database, identity_candidate, tmp_path, monkeypatch
):
    store, _, _, _, _, _ = identity_candidate

    def held(*args):
        raise AcquisitionBudgetHeld(datetime.now(UTC) + timedelta(days=1))

    monkeypatch.setattr(research, "search_query", held)
    with database.connect() as conn:
        assert (
            gap_candidates.discover(
                conn,
                store,
                ROOT,
                None,
                {"BIZDAR_SEARCH_ORIGIN": "http://127.0.0.1:8888"},
                tmp_path,
                None,
                ["CA"],
            )
            == {}
        )
        assert len(research.enqueue_research(conn, store, "d" * 64, ["CA"], 1)) == 1


def test_discovered_gap_hint_matches_registry_and_never_publishes_a_lead(
    database, identity_candidate, tmp_path, monkeypatch
):
    store, _, packet, _, _, _ = identity_candidate
    calls = []
    body = canonical(
        {
            "results": [
                {
                    "title": "Synthetic Cafe in Ontario",
                    "url": "https://www.ibegin.com/directory/ca/ontario/city/synthetic-cafe/",
                    "content": "Telephone: 519-217-2389 · Website URL: n/a",
                }
            ]
        }
    )
    artifact = store.put(io.BytesIO(body), max_bytes=4096)

    def search(*args):
        request = args[6]
        calls.append(request["query"])
        return {
            "status": "captured",
            "artifact": {"sha256": artifact.sha256, "byte_count": artifact.byte_count},
            "input_ref": "urn:sha256:" + hashlib.sha256(canonical(request)).hexdigest(),
            "captured_at": (datetime.now(UTC) - timedelta(minutes=1)).isoformat(),
            "unresponsive_engines": [],
        }, False

    monkeypatch.setattr(research, "search_query", search)
    with database.connect() as conn:
        args = (
            conn,
            store,
            ROOT,
            None,
            {"BIZDAR_SEARCH_ORIGIN": "http://127.0.0.1:8888"},
            tmp_path,
            None,
            ["CA"],
        )
        hints = gap_candidates.discover(*args)
        assert list(hints) == [packet.source_record_id]
        assert hints[packet.source_record_id].url.endswith("/synthetic-cafe/")
        hints = gap_candidates.discover(*args)
        assert list(hints) == [packet.source_record_id]
        from bizdar.discovery.pipeline import _audit

        # Legacy checks retained business IDs only. Recover their URL from the
        # original report, keeping both its original capture time and query.
        checks = conn.execute(
            "SELECT entity_id,payload FROM audit_events WHERE action='discovery.gap_query_checked'"
        ).fetchall()
        for checked in checks:
            legacy = dict(checked["payload"])
            reference = legacy.pop("report_ref")
            _audit(
                conn,
                checked["entity_id"],
                "discovery.search_retained",
                {
                    "input_ref": legacy["input_ref"],
                    "report_ref": reference,
                },
            )
            newer = strict_json(store.read(reference[11:], max_bytes=64 << 10).decode())
            newer["captured_at"] = datetime.now(UTC).isoformat()
            newer_ref = store.put(io.BytesIO(canonical(newer)), max_bytes=64 << 10).ref
            _audit(
                conn,
                checked["entity_id"],
                "discovery.search_retained",
                {
                    "input_ref": legacy["input_ref"],
                    "report_ref": newer_ref,
                },
            )
            _audit(conn, checked["entity_id"], "discovery.gap_query_checked", legacy)
        assert gap_candidates.discover(*args, query_limit=0) == hints
        # Newly admitted source rows change the cohort hash, not the age of an
        # already captured query. Even old zero-match checks can now find a row.
        fields = dict(
            conn.execute(
                "SELECT fields FROM source_records WHERE id=%s", (packet.source_record_id,)
            ).fetchone()["fields"]
        )
        fields["normalized"] = dict(fields["normalized"], city="New Town", region="ON")
        conn.execute(
            "UPDATE source_records SET fields=%s WHERE id=%s",
            (Jsonb(fields), packet.source_record_id),
        )
        for checked in checks:
            legacy = dict(checked["payload"], business_ids=[])
            _audit(conn, checked["entity_id"], "discovery.gap_query_checked", legacy)
        assert gap_candidates.discover(*args, query_limit=0) == hints
        assert calls == [PROFILE_QUERY, *gap_candidates.QUERIES]
        assert (
            conn.execute(
                "SELECT count(*) AS n FROM audit_events "
                "WHERE action='discovery.gap_candidates_found'"
            ).fetchone()["n"]
            == 3
        )
        assert (
            conn.execute(
                "SELECT count(*) AS n FROM audit_events WHERE action IN "
                "('discovery.identity_checked','discovery.directory_presence_checked')"
            ).fetchone()["n"]
            == 0
        )


def test_gap_candidates_move_to_front_without_duplicating_jobs(database, repair_prospects):
    store, _ = repair_prospects
    with database.connect() as conn:
        selected = conn.execute(
            "SELECT b.id,r.id AS record_id FROM businesses b JOIN source_records r "
            "ON r.business_id=b.id ORDER BY b.canonical_name DESC LIMIT 1"
        ).fetchone()
        hint = gap_candidates.DirectoryHint(
            url="https://www.ibegin.com/directory/ca/ontario/town/synthetic/",
            report_ref="urn:sha256:" + "a" * 64,
        )
        ids = research.enqueue_research(
            conn,
            store,
            "c" * 64,
            ["CA"],
            1,
            preferred_records=[selected["record_id"]],
            directory_hints={selected["record_id"]: hint},
        )
        assert len(ids) == 1
        job = JobQueue(conn).claim("priority-test", job_types=["identity_resolve"])
        assert job.entity_id == selected["id"]
        payload = research.IdentityInput.model_validate_json(
            store.read(job.payload_ref[11:], max_bytes=64 << 10)
        )
        assert payload.directory_hint == hint
        assert (
            research.enqueue_research(
                conn, store, "c" * 64, ["CA"], 1, preferred_records=[selected["record_id"]]
            )
            == []
        )


def test_query_rotation_reaches_city_then_reuses_hint_without_renewing_search(
    database,
    identity_candidate,
    tmp_path,
    monkeypatch,
):
    store, _, packet, row, *_ = identity_candidate
    fields = dict(row["fields"])
    fields["normalized"] = dict(fields["normalized"], city="Ottawa", region="Ontario")
    at = datetime.now(UTC) - timedelta(hours=2)
    body = canonical(
        {
            "results": [
                {
                    "title": "Synthetic Cafe",
                    "content": "Telephone: 519-217-2389 Website URL: n/a",
                    "url": "https://www.ibegin.com/directory/ca/ontario/ottawa/synthetic-cafe/",
                }
            ]
        }
    )
    artifact = store.put(io.BytesIO(body), max_bytes=4096)
    calls = []

    def search(*args):
        request = args[6]
        calls.append(request["query"])
        return {
            "status": "captured",
            "artifact": {
                "sha256": artifact.sha256,
                "byte_count": artifact.byte_count,
            },
            "input_ref": "urn:sha256:" + hashlib.sha256(canonical(request)).hexdigest(),
            "captured_at": at.isoformat(),
            "unresponsive_engines": [],
        }, True

    monkeypatch.setattr(research, "search_query", search)
    with database.connect() as conn:
        conn.execute(
            "UPDATE source_records SET fields=%s WHERE id=%s",
            (Jsonb(fields), packet.source_record_id),
        )
        args = (
            conn,
            store,
            ROOT,
            None,
            {"BIZDAR_SEARCH_ORIGIN": "http://127.0.0.1:8888"},
            tmp_path,
            None,
            ["CA"],
        )
        assert list(gap_candidates.discover(*args)) == [packet.source_record_id]
        assert list(gap_candidates.discover(*args, query_limit=0)) == [packet.source_record_id]
        assert calls == [PROFILE_QUERY, gap_candidates.QUERIES[0]]
        for _ in range(2):
            assert list(gap_candidates.discover(*args)) == [packet.source_record_id]
        assert calls[:3] == [PROFILE_QUERY, *gap_candidates.QUERIES]
        assert len(calls) == 4 and '"ottawa"' in calls[3]
        checks = conn.execute(
            "SELECT payload FROM audit_events WHERE action='discovery.gap_query_checked'"
        ).fetchall()
        assert len(checks) == 4
        assert all(
            datetime.fromisoformat(r["payload"]["valid_until"]) == at + timedelta(days=1)
            for r in checks
        )
        assert conn.execute("SELECT count(*) n FROM predictions").fetchone()["n"] == 0


def test_single_ready_provider_can_discover_priority_hints_without_claiming_absence(
    database, identity_candidate, tmp_path, monkeypatch
):
    store, _, packet, _, _, _ = identity_candidate
    body = canonical(
        {
            "results": [
                {
                    "title": "Synthetic Cafe in Ontario",
                    "url": "https://www.ibegin.com/directory/ca/ontario/town/synthetic-cafe/",
                    "content": "Telephone: 519-217-2389 · Website URL: n/a",
                }
            ]
        }
    )
    raw = store.put(io.BytesIO(body), max_bytes=4096)
    until = datetime.now(UTC) + timedelta(hours=1)
    calls = []

    def search(*args):
        request = args[6]
        calls.append(request["engines"])
        if request["engines"] != ["brave"]:
            return {"status": "deferred", "available_at": until.isoformat()}, False
        return {
            "status": "captured",
            "artifact": {"sha256": raw.sha256, "byte_count": raw.byte_count},
            "input_ref": "urn:sha256:" + hashlib.sha256(canonical(request)).hexdigest(),
            "captured_at": (datetime.now(UTC) - timedelta(minutes=1)).isoformat(),
            "unresponsive_engines": [],
        }, False

    monkeypatch.setattr(research, "search_query", search)
    with database.connect() as conn:
        hints = gap_candidates.discover(
            conn,
            store,
            ROOT,
            None,
            {"BIZDAR_SEARCH_ORIGIN": "http://127.0.0.1:8888"},
            tmp_path,
            None,
            ["CA"],
            query_limit=1,
        )
        assert list(hints) == [packet.source_record_id]
        assert calls == [["brave", "duckduckgo"], ["duckduckgo"], ["brave"]]
        event = conn.execute(
            "SELECT payload FROM audit_events WHERE action='discovery.gap_query_checked' "
            "ORDER BY recorded_at DESC LIMIT 1"
        ).fetchone()["payload"]
        assert event["engines"] == ["brave"] and event["scope"] == "research_priority_only"
        assert (
            conn.execute(
                "SELECT count(*) n FROM audit_events "
                "WHERE action='discovery.directory_presence_checked'"
            ).fetchone()["n"]
            == 0
        )


@pytest.mark.parametrize("kind", ["directory", "presence", "readiness"])
def test_fresh_discovery_does_not_spend_queries_on_previous_qualified_businesses(
    database, identity_candidate, tmp_path, monkeypatch, kind
):
    from bizdar.discovery.pipeline import _audit

    store, _, packet, _, _, _ = identity_candidate
    action, payload = {
        "directory": ("discovery.directory_presence_checked", {"outcome": "no_website_listed"}),
        "presence": (
            "discovery.identity_checked",
            {"presence": {"problem": "no_official_website_found"}},
        ),
        "readiness": ("discovery.website_readiness_checked", {"outcome": "pre_launch"}),
    }[kind]

    def forbidden(*args, **kwargs):
        pytest.fail("fresh discovery spent a query on an already qualified business")

    monkeypatch.setattr(research, "identity_search", forbidden)
    with database.connect() as conn:
        # Synthetic scheduling history only, not publishable business proof.
        _audit(conn, packet.business_id, action, payload)
        assert (
            gap_candidates.discover(
                conn,
                store,
                ROOT,
                None,
                {"BIZDAR_SEARCH_ORIGIN": "http://127.0.0.1:8888"},
                tmp_path,
                None,
                ["CA"],
            )
            == {}
        )
        # Ordinary identity refresh remains eligible through its existing queue.
        assert len(research.enqueue_research(conn, store, "e" * 64, ["CA"], 1)) == 1
