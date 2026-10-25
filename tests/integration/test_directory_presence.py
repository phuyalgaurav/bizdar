"""Explicit directory gaps replay real SQL accounting and the offline Go parser."""

import io
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import psycopg
import pytest
from test_website_presence import absence_proof as absence_proof
from test_website_presence import acquisition_binary as acquisition_binary
from test_website_presence import cached_query as cached_query
from test_website_presence import identity_candidate as identity_candidate
from test_website_presence import ingest_snapshot as ingest_snapshot

from bizdar.api.data import WorkbenchData
from bizdar.contracts.acquisition import EvidenceArtifact
from bizdar.contracts.api import SuppressionCommand
from bizdar.discovery.directory_presence import current_reviews, review_records
from bizdar.discovery.preview import canonical
from bizdar.discovery.research import enqueue_research, publish_identity
from bizdar.discovery.search_cache import retain_search
from bizdar.platform.jobs import JobQueue
from bizdar.platform.suppressions import suppress

pytestmark = pytest.mark.integration

BODY = b"""<h1>Synthetic Cafe</h1><dl class="vcard">
<dt>Name:</dt><dd>Synthetic Cafe</dd>
<dt>Province:</dt><dd><abbr class="country-name" title="Canada">CA</abbr></dd>
<dt>Telephone:</dt><dd><abbr title="+15192172389">(519) 217-2389</abbr></dd>
<dt>Fax:</dt><dd>n/a</dd><dt>Website URL:</dt><dd><em>n/a</em></dd></dl>"""


@pytest.fixture
def directory_candidate(absence_proof):
    conn, store, claim, packet, row, original, context = absence_proof
    root, binary, artifact_root, folder = context
    item = original["presence_searches"][0]
    url = "https://www.ibegin.com/directory/ca/ontario/toronto/synthetic-cafe/"
    results = [
        {"url": url, "title": "Synthetic Cafe"},
        {"url": "https://www.canpages.ca/synthetic-519-217-2389", "title": "Synthetic Cafe"},
    ]
    raw = store.put(
        io.BytesIO(canonical({"results": results, "unresponsive_engines": []})), max_bytes=4096
    )
    report = dict(
        item["report"],
        candidates=results,
        artifact={"sha256": raw.sha256, "byte_count": raw.byte_count},
    )
    captured = store.put(io.BytesIO(BODY), max_bytes=4096)
    artifact = EvidenceArtifact(
        artifact_id=uuid4(),
        sha256=captured.sha256,
        path=captured.path,
        source_url=url,
        captured_at=datetime.now(UTC) - timedelta(seconds=1),
        mime_type="text/html",
        byte_count=captured.byte_count,
    )
    result = {
        "outcome": "unresolved",
        "identity": None,
        "search_input_ref": report["input_ref"],
        "search_ref": report["artifact"],
        "checks": [],
        "directory_artifact_id": str(artifact.artifact_id),
    }
    return conn, store, claim, packet, row, result, artifact, context, item["request"], report


def retain(candidate):
    conn, store, _, _, _, result, _, context, request, report = candidate
    root, binary, artifact_root, folder = context
    retain_search(conn, store, root, binary, artifact_root, folder, request, report)
    result["search_ref"] = report["artifact"]


def test_directory_gap_publishes_after_fenced_identity_and_api_replays_it(
    database, directory_candidate
):
    conn, store, claim, packet, row, result, artifact, context, *_ = directory_candidate
    retain(directory_candidate)
    publish_identity(conn, store, claim, packet, row, result, [artifact], presence_context=context)
    root, _, artifact_root, _ = context
    data = WorkbenchData(database.dsn, database.dsn, artifact_root, source_root=root).discovery()
    assert data["directory_website_gap_count"] == data["qualified_count"] == 1
    lead = data["prospects"][0]
    assert lead["label"] == "No website listed" and lead["quote"] == "Website URL: n/a"
    assert lead["source_artifact_id"] == str(artifact.artifact_id)
    assert lead["valid_until"] <= (artifact.captured_at + timedelta(days=1)).isoformat()
    assert data["corroborated_sites"] == 0
    assert conn.execute("SELECT count(*) AS n FROM predictions").fetchone()["n"] == 0
    from bizdar.recovery.snapshots import references

    # A restored active finding needs both its directory capture and the raw
    # search response, not only the structured report containing a bare hash.
    assert {artifact.sha256, directory_candidate[-1]["artifact"]["sha256"]} <= references(lead)


def test_retained_directory_backfill_does_not_refetch_recharge_or_renew_capture(
    directory_candidate,
):
    conn, store, claim, packet, row, result, artifact, context, *_ = directory_candidate
    retain(directory_candidate)
    publish_identity(conn, store, claim, packet, row, result, [artifact])
    before = conn.execute("SELECT * FROM resource_budgets ORDER BY id").fetchall()
    root, binary, artifact_root, _ = context
    assert review_records(conn, store, root, binary, artifact_root) == {
        "processed": 1,
        "new_findings": 1,
    }
    assert review_records(conn, store, root, binary, artifact_root) == {
        "processed": 0,
        "new_findings": 0,
    }
    assert conn.execute("SELECT * FROM resource_budgets ORDER BY id").fetchall() == before
    assert (
        current_reviews(conn, store, root, artifact_root)[0]["captured_at"]
        == artifact.captured_at.isoformat()
    )


@pytest.mark.parametrize(
    "case",
    [
        "website",
        "wrong_phone",
        "blank_field",
        "expired",
        "partial_search",
        "company_site_beyond_shortlist",
    ],
)
def test_contradictions_and_incomplete_evidence_do_not_publish_directory_leads(
    directory_candidate, case
):
    conn, store, claim, packet, row, result, artifact, context, _, report = directory_candidate
    body = BODY
    if case == "website":
        body = body.replace(b"<em>n/a</em>", b'<a href="https://example.com/">Website</a>')
    elif case == "wrong_phone":
        body = body.replace(b"519", b"416")
    elif case == "blank_field":
        body = body.replace(b"<em>n/a</em>", b"")
    elif case == "expired":
        artifact = artifact.model_copy(
            update={"captured_at": datetime.now(UTC) - timedelta(days=2)}
        )
    elif case == "partial_search":
        report["unresponsive_engines"] = [["brave", "timeout"]]
        raw = store.put(
            io.BytesIO(
                canonical(
                    {
                        "results": report["candidates"],
                        "unresponsive_engines": report["unresponsive_engines"],
                    }
                )
            ),
            max_bytes=4096,
        )
        report["artifact"] = {"sha256": raw.sha256, "byte_count": raw.byte_count}
    elif case == "company_site_beyond_shortlist":
        results = [report["candidates"][0]] + [
            dict(report["candidates"][1], url=f"https://www.canpages.ca/synthetic-{i}-519-217-2389")
            for i in range(9)
        ]
        report["candidates"] = results
        raw = store.put(
            io.BytesIO(
                canonical(
                    {
                        "results": results
                        + [
                            {
                                "url": "https://www.thepumpshop.ca/",
                                "title": "A working company site",
                            }
                        ],
                        "unresponsive_engines": [],
                    }
                )
            ),
            max_bytes=8192,
        )
        report["artifact"] = {"sha256": raw.sha256, "byte_count": raw.byte_count}
    if body != BODY:
        saved = store.put(io.BytesIO(body), max_bytes=4096)
        artifact = artifact.model_copy(
            update={"sha256": saved.sha256, "path": saved.path, "byte_count": saved.byte_count}
        )
    retain(directory_candidate)
    publish_identity(conn, store, claim, packet, row, result, [artifact], presence_context=context)
    assert current_reviews(conn, store, context[0], context[2]) == []


@pytest.mark.parametrize(
    "case", ["suppressed", "source_changed", "newer_directory_capture", "source_policy_denied"]
)
def test_current_lead_is_removed_when_its_source_or_permission_changes(directory_candidate, case):
    conn, store, claim, packet, row, result, artifact, context, *_ = directory_candidate
    retain(directory_candidate)
    publish_identity(conn, store, claim, packet, row, result, [artifact], presence_context=context)
    assert len(current_reviews(conn, store, context[0], context[2])) == 1
    if case == "suppressed":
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
    elif case == "source_changed":
        conn.execute(
            "UPDATE source_records SET fields=fields||'{\"changed\":true}'::jsonb WHERE id=%s",
            (packet.source_record_id,),
        )
    elif case == "source_policy_denied":
        conn.execute(
            "UPDATE source_registry SET policy_status='denied' WHERE id=%s", (row["source_id"],)
        )
    elif case == "newer_directory_capture":
        conn.execute(
            "INSERT INTO evidence_artifacts(id,sha256,path,source_url,mime_type,byte_count,"
            "captured_at,expires_at) VALUES (%s,%s,%s,%s,%s,%s,clock_timestamp(),"
            "clock_timestamp()+interval '1 day')",
            (
                uuid4(),
                artifact.sha256,
                artifact.path,
                str(artifact.source_url),
                artifact.mime_type,
                artifact.byte_count,
            ),
        )
    assert current_reviews(conn, store, context[0], context[2]) == []


def test_expired_source_job_cannot_publish_derived_directory_lead(directory_candidate):
    conn, store, claim, packet, row, result, artifact, context, *_ = directory_candidate
    retain(directory_candidate)
    conn.execute(
        "UPDATE jobs SET lease_until=clock_timestamp()-interval '1 second' WHERE id=%s",
        (claim.job_id,),
    )
    with pytest.raises(psycopg.DatabaseError):
        publish_identity(
            conn, store, claim, packet, row, result, [artifact], presence_context=context
        )
    assert (
        conn.execute(
            "SELECT count(*) AS n FROM audit_events "
            "WHERE action='discovery.directory_presence_checked'"
        ).fetchone()["n"]
        == 0
    )


def test_new_intake_waits_for_existing_recipe_backlog_to_drain(database, ingest_snapshot, tmp_path):
    from test_acquisition_ingest import queued

    from bizdar.ingest.worker import run_once

    run, policy, store = ingest_snapshot
    body = (
        b"business_name,business_id,country_code,business_phone\n"
        b"Synthetic One,001,CA,5192172389\nSynthetic Two,002,CA,5192172390\n"
        b"Synthetic Three,003,CA,5192172391\n"
    )
    saved = store.put(io.BytesIO(body), max_bytes=4096)
    run["results"][0]["capture"]["artifact"] = {
        "sha256": saved.sha256,
        "byte_count": saved.byte_count,
    }
    run["results"][0]["capture"]["hops"][0]["body_bytes"] = saved.byte_count
    queued(database, (run, policy, store))
    run_once(database.dsn, tmp_path / "artifacts", policy)
    with database.connect() as conn:
        assert len(enqueue_research(conn, store, "c" * 64, ["CA"], 2)) == 2
        assert enqueue_research(conn, store, "c" * 64, ["CA"], 2) == []
        claim = JobQueue(conn).claim("synthetic-intake", job_types=["identity_resolve"])
        completed = store.put(
            io.BytesIO(canonical({"outcome": "unresolved", "identity": None})), max_bytes=4096
        )
        conn.execute(
            "SELECT bizdar_finish_job(%s,%s,%s)", (claim.job_id, claim.lease_token, completed.ref)
        )
        assert len(enqueue_research(conn, store, "c" * 64, ["CA"], 2)) == 1
        assert (
            conn.execute(
                "SELECT count(*) AS n FROM jobs WHERE "
                "job_type='identity_resolve' AND status='pending'"
            ).fetchone()["n"]
            == 2
        )


def test_directory_capture_reuses_exact_fresh_bytes_without_network_or_new_charges(
    directory_candidate, monkeypatch
):
    from bizdar.discovery import research
    from bizdar.discovery.directory_presence import capture_listing

    conn, store, claim, packet, row, result, artifact, context, request, report = (
        directory_candidate
    )
    retain(directory_candidate)
    publish_identity(conn, store, claim, packet, row, result, [artifact], presence_context=context)
    before = conn.execute("SELECT * FROM resource_budgets ORDER BY id").fetchall()

    def forbidden(*args, **kwargs):
        pytest.fail("a current directory capture must not be fetched again")

    monkeypatch.setattr(research, "capture_site", forbidden)
    root, binary, artifact_root, folder = context
    captured, declared, capture = capture_listing(
        conn,
        store,
        root,
        binary,
        {"BIZDAR_RESEARCH_ARTIFACTS": str(artifact_root)},
        folder,
        uuid4(),
        row,
        request,
        report,
    )
    assert captured == artifact and declared["state"] == "missing" and capture["status"] == "reused"
    assert conn.execute("SELECT * FROM resource_budgets ORDER BY id").fetchall() == before


def test_unfunded_directory_capture_holds_before_any_transport(directory_candidate, monkeypatch):
    from bizdar.discovery import research
    from bizdar.discovery.budget_gate import AcquisitionBudgetHeld
    from bizdar.discovery.directory_presence import capture_listing

    conn, store, _, _, row, _, _, context, request, report = directory_candidate
    budget = conn.execute(
        "SELECT budget_id FROM budget_reservations WHERE id=%s", (report["reservation_id"],)
    ).fetchone()["budget_id"]
    conn.execute(
        "UPDATE resource_budgets SET kind_limits=kind_limits||'{\"html\":0}'::jsonb WHERE id=%s",
        (budget,),
    )

    def forbidden(*args, **kwargs):
        pytest.fail("unfunded directory transport was dispatched")

    monkeypatch.setattr(research, "capture_site", forbidden)
    root, binary, artifact_root, folder = context
    with pytest.raises(AcquisitionBudgetHeld):
        capture_listing(
            conn,
            store,
            root,
            binary,
            {"BIZDAR_RESEARCH_ARTIFACTS": str(artifact_root)},
            folder,
            budget,
            row,
            request,
            report,
        )
