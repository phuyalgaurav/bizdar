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
    assert data["review_ranked_count"] == 1
    lead = data["prospects"][0]
    assert lead["label"] == "No website listed" and lead["quote"] == "Website URL: n/a"
    assert lead["source_artifact_id"] == str(artifact.artifact_id)
    priority = lead["review_priority"]
    assert priority["position"] == 1 and priority["problem"] == "no_website_listed"
    assert priority["proof_ref"] == lead["proof_ref"]
    assert datetime.fromisoformat(priority["valid_until"]) == datetime.fromisoformat(
        lead["valid_until"]
    )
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


@pytest.fixture
def english_directory(directory_candidate):
    candidate = list(directory_candidate)
    store, artifact = candidate[1], candidate[6]
    body = b'<html lang="en-CA"><body>' + BODY + b"</body></html>"
    saved = store.put(io.BytesIO(body), max_bytes=4096)
    candidate[6] = artifact.model_copy(
        update={
            "sha256": saved.sha256,
            "path": saved.path,
            "byte_count": saved.byte_count,
        }
    )
    conn, store, claim, packet, row, result, artifact, context, *_ = candidate
    retain(candidate)
    publish_identity(conn, store, claim, packet, row, result, [artifact], presence_context=context)
    return candidate


def test_directory_gap_reaches_restricted_score_and_rank_without_inventing_website(
    database,
    runtime_roles,
    english_directory,
):
    from psycopg.conninfo import make_conninfo
    from test_score_worker import BoundaryBackend

    from bizdar.discovery.intelligence import enqueue_directory_gaps, publish_sites
    from bizdar.features.assess import ServiceAssessment
    from bizdar.features.worker import run_once

    conn, store, _, packet, _, _, artifact, context, *_ = english_directory
    root, _, artifacts, _ = context
    signature = "e" * 64
    assert enqueue_directory_gaps(conn, store, root, artifacts, signature, limit=2) == {
        "enqueued": 1,
        "identity_held": 0,
    }
    assert enqueue_directory_gaps(conn, store, root, artifacts, signature, limit=2)["enqueued"] == 0
    backend = BoundaryBackend()
    worker_dsn = make_conninfo(
        database.dsn, user=runtime_roles.names["worker"], password=runtime_roles.passwords["worker"]
    )
    assert run_once(worker_dsn, artifacts, backend, source_root=root)
    assert backend.calls == 1
    job = conn.execute("SELECT * FROM jobs WHERE job_type='score'").fetchone()
    assert job["status"] == "succeeded", job["last_error"]
    assessed = ServiceAssessment.model_validate_json(
        store.read(job["result_ref"][11:], max_bytes=256 << 10)
    )
    assert assessed.packet.official_url is None
    assert assessed.packet.identity_state == "business_verified"
    assert all(not observation.first_party for observation in assessed.packet.observations)
    assert assessed.intent == "unknown"
    assert assessed.packet.captures == [artifact]
    with runtime_roles.connect("worker") as worker:
        report = publish_sites(
            conn, worker, store, signature, source_root=root, artifacts=artifacts
        )
    assert report["published"] and report["ranked_entries"] == 1, report
    stored_context = conn.execute("SELECT * FROM prediction_contexts").fetchone()
    assert stored_context["official_domain"] is None
    assert stored_context["identity_state"] == "business_verified"
    assert stored_context["evidence_expires_at"] == assessed.packet.identity_valid_until
    from bizdar.ranking.provisional import RankCandidate, rank_provisional

    candidate = RankCandidate(assessment=assessed, research_allowed=True, contact_eligible=True)
    for mode, cutoff in [
        ("sales", datetime.now(UTC)),
        ("need", assessed.packet.identity_valid_until),
    ]:
        held = rank_provisional(
            [candidate],
            run_id=uuid4(),
            campaign_id=uuid4(),
            cutoff_at=cutoff,
            mode=mode,
        )
        assert held.entries == []
    identity = conn.execute(
        "SELECT payload FROM audit_events WHERE entity_id=%s "
        "AND action='discovery.identity_checked' "
        "ORDER BY recorded_at DESC,id DESC LIMIT 1",
        (packet.business_id,),
    ).fetchone()
    assert identity["payload"]["outcome"] == "unresolved"
    # Losing current proof removes the live research rank; history stays immutable.
    conn.execute(
        "UPDATE source_records SET fields=fields||'{\"changed\":true}'::jsonb WHERE id=%s",
        (packet.source_record_id,),
    )
    with runtime_roles.connect("worker") as worker:
        report = publish_sites(
            conn, worker, store, signature, source_root=root, artifacts=artifacts
        )
    assert report["published"] and report["ranked_entries"] == 0


@pytest.mark.parametrize("when", ["before", "during"])
def test_directory_worker_replays_current_source_before_and_after_model(
    database,
    english_directory,
    when,
):
    from test_score_worker import BoundaryBackend

    from bizdar.discovery.intelligence import enqueue_directory_gaps
    from bizdar.features.worker import run_once

    conn, store, _, packet, _, _, _, context, *_ = english_directory
    root, _, artifacts, _ = context
    assert enqueue_directory_gaps(conn, store, root, artifacts, "e" * 64, limit=1)["enqueued"] == 1

    def change():
        conn.execute(
            "UPDATE source_records SET fields=fields||'{\"changed\":true}'::jsonb WHERE id=%s",
            (packet.source_record_id,),
        )

    if when == "before":
        change()
    backend = BoundaryBackend(action=change if when == "during" else None)
    assert run_once(database.dsn, artifacts, backend, source_root=root)
    assert backend.calls == (0 if when == "before" else 1)
    job = conn.execute("SELECT status,result_ref FROM jobs WHERE job_type='score'").fetchone()
    assert job == {"status": "dead", "result_ref": None}


@pytest.mark.parametrize("field", ["official_url", "language", "proof", "scope", "cutoff"])
def test_directory_score_cannot_claim_website_or_change_admission(english_directory, field):
    from bizdar.contracts.intelligence import ScoreJobInput
    from bizdar.discovery.gap_scoring import PROOF_KEY, validate_input
    from bizdar.discovery.intelligence import enqueue_directory_gaps

    conn, store, *_, context, request, report = english_directory
    root, _, artifacts, _ = context
    assert enqueue_directory_gaps(conn, store, root, artifacts, "e" * 64, limit=1)["enqueued"] == 1
    job = conn.execute("SELECT payload_ref FROM jobs WHERE job_type='score'").fetchone()
    payload = ScoreJobInput.model_validate_json(
        store.read(job["payload_ref"][11:], max_bytes=256 << 10)
    )
    validate_input(conn, store, root, artifacts, payload)
    if field == "official_url":
        payload.business.official_url = "https://www.thepumpshop.ca/"
    elif field == "language":
        payload.language = "fr"
    elif field == "proof":
        payload.extensions[PROOF_KEY] = "urn:sha256:" + "0" * 64
    elif field == "scope":
        payload.business.extensions.clear()
    else:
        payload.cutoff_at -= timedelta(seconds=1)
    with pytest.raises(ValueError):
        validate_input(conn, store, root, artifacts, payload)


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


@pytest.mark.parametrize("case", ["partial", "unknown_site", "beyond_shortlist", "website"])
def test_directory_research_collects_evidence_without_relaxing_lead_admission(
    directory_candidate, monkeypatch, case
):
    from bizdar.discovery import research
    from bizdar.discovery.directory_presence import capture_listing

    conn, store, claim, packet, row, result, artifact, context, request, report = (
        directory_candidate
    )
    root, binary, artifact_root, folder = context
    results = list(report["candidates"])
    unavailable = [["brave", "CAPTCHA"]] if case == "partial" else []
    if case in {"unknown_site", "beyond_shortlist"}:
        # A company site still blocks a missing-website lead even when an
        # explicit missing-field listing was fetched for further research.
        prefix = [{"url": "https://synthetic.example.com/", "title": "Synthetic Cafe"}]
        if case == "beyond_shortlist":
            prefix.extend(
                {"url": f"https://unknown{i}.example.com/", "title": "Other company"}
                for i in range(9)
            )
        results = [*prefix, *results]
    if case == "website":
        body = BODY.replace(
            b"<em>n/a</em>", b'<a href="https://synthetic.example.com/">Website</a>'
        )
        saved = store.put(io.BytesIO(body), max_bytes=4096)
        artifact = artifact.model_copy(
            update={"sha256": saved.sha256, "path": saved.path, "byte_count": saved.byte_count}
        )
    raw = store.put(
        io.BytesIO(canonical({"results": results, "unresponsive_engines": unavailable})),
        max_bytes=64 << 10,
    )
    report = dict(
        report,
        candidates=[{k: v for k, v in r.items() if k != "content"} for r in results[:10]],
        artifact={"sha256": raw.sha256, "byte_count": raw.byte_count},
        unresponsive_engines=unavailable,
    )
    result["search_ref"] = report["artifact"]
    retain_search(conn, store, root, binary, artifact_root, folder, request, report)
    calls = []

    def capture(*args):
        calls.append(args[4])
        return {"status": "captured", "input_ref": "test"}, artifact

    monkeypatch.setattr(research, "capture_site", capture)
    budget = conn.execute(
        "SELECT budget_id FROM budget_reservations WHERE id=%s", (report["reservation_id"],)
    ).fetchone()["budget_id"]
    captured, declared, receipt = capture_listing(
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
    assert calls == [str(artifact.source_url)]
    assert captured == artifact and receipt["purpose"] == "business_directory"
    assert declared["state"] == ("website" if case == "website" else "missing")
    if case == "website":
        assert declared["url"] == "https://synthetic.example.com/"
    published = publish_identity(
        conn, store, claim, packet, row, result, [artifact], presence_context=context
    )
    assert not published.get("directory_website_gap")


@pytest.mark.parametrize("case", ["request", "unfunded", "corrupt_body", "stale"])
def test_directory_research_rejects_unreplayable_search_before_transport(
    directory_candidate, monkeypatch, case
):
    from bizdar.discovery import research
    from bizdar.discovery.directory_presence import capture_listing

    conn, store, _, _, row, _, _, context, request, report = directory_candidate
    root, binary, artifact_root, folder = context
    report = dict(report)
    if case == "request":
        report["input_ref"] = "urn:sha256:" + "0" * 64
    elif case == "unfunded":
        report["reservation_id"] = str(uuid4())
    elif case == "corrupt_body":
        report["artifact"] = dict(report["artifact"], byte_count=1)
    elif case == "stale":
        report["captured_at"] = (datetime.now(UTC) - timedelta(days=2)).isoformat()

    def forbidden(*args, **kwargs):
        pytest.fail("unreplayable query must not dispatch a directory capture")

    monkeypatch.setattr(research, "capture_site", forbidden)
    with pytest.raises(ValueError):
        capture_listing(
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


@pytest.mark.parametrize("case", ["valid", "wrong_url", "wrong_phone", "unfunded", "expired"])
def test_queued_directory_hint_replays_original_search_and_accounting(directory_candidate, case):
    from bizdar.discovery.gap_candidates import DirectoryHint, report_hints, resolve_hint

    conn, store, _, _, row, _, artifact, context, request, report = directory_candidate
    root, binary, artifact_root, folder = context
    request = dict(request, query='site:ibegin.com/directory/ca/ "Website URL" "n/a"')
    original_input = store.put(io.BytesIO(canonical(request)), max_bytes=4096)
    report = dict(report, input_ref=original_input.ref)
    hits = [dict(report["candidates"][0], content="Telephone: 519-217-2389 Website URL: n/a")]
    if case == "wrong_phone":
        hits[0]["content"] = "Telephone: 416-217-2389 Website URL: n/a"
    raw = store.put(
        io.BytesIO(canonical({"results": hits, "unresponsive_engines": []})), max_bytes=4096
    )
    report.update(
        artifact={"sha256": raw.sha256, "byte_count": raw.byte_count},
        candidates=report["candidates"][:1],
    )
    if case == "expired":
        report["captured_at"] = (datetime.now(UTC) - timedelta(days=2)).isoformat()
    if case == "unfunded":
        report["reservation_id"] = str(uuid4())
    saved = store.put(io.BytesIO(canonical(report)), max_bytes=64 << 10)
    hint = DirectoryHint(
        report_ref=saved.ref,
        url=str(artifact.source_url) if case != "wrong_url" else "https://example.com/",
    )
    before = conn.execute("SELECT * FROM resource_budgets ORDER BY id").fetchall()
    actual = resolve_hint(conn, store, root, binary, artifact_root, folder, row, hint)
    assert actual == (str(artifact.source_url) if case == "valid" else None)
    if case == "valid":
        assert report_hints(store, [dict(row, record_id=row["source_record_id"])], report) == {
            row["source_record_id"]: hint
        }
    assert conn.execute("SELECT * FROM resource_budgets ORDER BY id").fetchall() == before


@pytest.mark.parametrize("counterevidence", [False, True])
def test_discovery_listing_outside_business_query_is_captured_but_never_overrides_a_site(
    directory_candidate, monkeypatch, counterevidence
):
    from bizdar.discovery import research
    from bizdar.discovery.directory_presence import capture_listing

    conn, store, claim, packet, row, result, artifact, context, request, report = (
        directory_candidate
    )
    root, binary, artifact_root, folder = context
    candidates = [
        {"url": "https://www.canpages.ca/synthetic-519-217-2389", "title": "Synthetic Cafe"},
        {"url": "https://www.yellowpages.ca/synthetic", "title": "Synthetic Cafe"},
    ]
    if counterevidence:
        candidates.append({"url": "https://synthetic.example.com/", "title": "Synthetic Cafe"})
    raw = store.put(
        io.BytesIO(canonical({"results": candidates, "unresponsive_engines": []})), max_bytes=4096
    )
    report = dict(
        report,
        candidates=candidates,
        artifact={
            "sha256": raw.sha256,
            "byte_count": raw.byte_count,
        },
    )
    result["search_ref"] = report["artifact"]
    retain_search(conn, store, root, binary, artifact_root, folder, request, report)
    calls = []

    def capture(*args):
        calls.append(args[4])
        return {"status": "captured", "input_ref": "test"}, artifact

    monkeypatch.setattr(research, "capture_site", capture)
    budget = conn.execute(
        "SELECT budget_id FROM budget_reservations WHERE id=%s", (report["reservation_id"],)
    ).fetchone()["budget_id"]
    captured, declared, capture = capture_listing(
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
        listing_hint=str(artifact.source_url),
    )
    assert calls == [str(artifact.source_url)]
    assert captured == artifact and declared["state"] == "missing"
    assert capture["url"] == str(artifact.source_url)
    published = publish_identity(
        conn, store, claim, packet, row, result, [artifact], presence_context=context
    )
    assert bool(published.get("directory_website_gap")) is (not counterevidence)


@pytest.mark.parametrize("counterevidence", [False, True])
def test_scoped_profile_admission_replays_sql_and_keeps_old_policy_membership(
    directory_candidate, counterevidence
):
    from bizdar.discovery.directory_presence import derive, head

    conn, store, claim, packet, row, result, artifact, context, request, report = (
        directory_candidate
    )
    root, binary, artifact_root, folder = context
    results = [
        {
            "url": "https://phonepages.ca/ON/Toronto/Synthetic-Cafe-b123",
            "title": "Synthetic Cafe",
            "content": "519-217-2389",
        },
        {"url": "https://canpages.ca/synthetic", "title": "Synthetic Cafe"},
    ]
    if counterevidence:
        results[0]["content"] += " Website: www.synthetic.example.com"
    raw = store.put(
        io.BytesIO(canonical({"results": results, "unresponsive_engines": []})), max_bytes=4096
    )
    report = dict(
        report,
        candidates=[{k: v for k, v in r.items() if k != "content"} for r in results],
        artifact={"sha256": raw.sha256, "byte_count": raw.byte_count},
    )
    result["search_ref"] = report["artifact"]
    retain_search(conn, store, root, binary, artifact_root, folder, request, report)
    before = conn.execute("SELECT * FROM resource_budgets ORDER BY id").fetchall()
    published = publish_identity(
        conn, store, claim, packet, row, result, [artifact], presence_context=context
    )
    assert bool(published.get("directory_website_gap")) is (not counterevidence)
    current = head(conn, row["business_id"])
    # v2 did not recognize this profile. It must stay ineligible when replayed
    # after v3 adds the publisher; no historical proof silently gains coverage.
    assert (
        derive(
            conn,
            store,
            root,
            binary,
            artifact_root,
            folder,
            current,
            policy_version="explicit-directory-website-gap-v2",
        )
        is None
    )
    if not counterevidence:
        assert (
            current_reviews(conn, store, root, artifact_root)[0]["version"]
            == "explicit-directory-website-gap-v7"
        )
        assert (
            derive(
                conn,
                store,
                root,
                binary,
                artifact_root,
                folder,
                current,
                policy_version="explicit-directory-website-gap-v3",
            )
            is not None
        )
    assert conn.execute("SELECT * FROM resource_budgets ORDER BY id").fetchall() == before


def independent_search(candidate, engine, *, seconds_old=0, query=None, counterevidence=False):
    from bizdar.contracts.jobs import BudgetReservation
    from bizdar.platform.budgets import BudgetLedger

    conn, store, _, _, _, _, _, context, request, template = candidate
    root, binary, artifact_root, folder = context
    budget = conn.execute(
        "SELECT budget_id FROM budget_reservations WHERE id=%s", (template["reservation_id"],)
    ).fetchone()["budget_id"]
    conn.execute("UPDATE resource_budgets SET max_bytes=134217728 WHERE id=%s", (budget,))
    request = dict(request, engines=[engine], query=query or request["query"])
    original = store.put(io.BytesIO(canonical(request)), max_bytes=4096)
    results = [dict(hit, content="519-217-2389") for hit in template["candidates"]]
    if counterevidence:
        results.append({"url": "https://synthetic.example.com/", "title": "Synthetic Cafe"})
    raw = store.put(
        io.BytesIO(canonical({"results": results, "unresponsive_engines": []})), max_bytes=4096
    )
    reservation = BudgetReservation(
        schema_version="1.0",
        reservation_id=uuid4(),
        budget_id=budget,
        request_allowance=1,
        byte_allowance=10 << 20,
        accounting="conservative",
        extensions={
            "acquisition.kind": "metasearch",
            "acquisition.engines": [engine],
            "acquisition.upstream_wire_bytes_known": False,
        },
    )
    ledger = BudgetLedger(conn)
    ledger.reserve(reservation)
    ledger.settle(reservation.reservation_id, requests_used=1, bytes_used=10 << 20)
    report = dict(
        template,
        input_ref=original.ref,
        reservation_id=str(reservation.reservation_id),
        artifact={"sha256": raw.sha256, "byte_count": raw.byte_count},
        captured_at=(datetime.now(UTC).replace(microsecond=123456) - timedelta(seconds=seconds_old))
        .isoformat()
        .replace("+00:00", "Z"),
        candidates=[{"url": hit["url"], "title": hit["title"]} for hit in results],
        conservative_requests=1,
        conservative_bytes=10 << 20,
    )
    retain_search(conn, store, root, binary, artifact_root, folder, request, report)
    return {"request": request, "report": report}


@pytest.mark.parametrize(
    "case", ["valid", "missing", "duplicate", "counterevidence", "unfunded", "wrong_query"]
)
def test_directory_gap_replays_independent_provider_lineage_and_original_expiry(
    database, directory_candidate, monkeypatch, case
):
    from bizdar.discovery.directory_presence import derive, head
    from bizdar.recovery.snapshots import references

    conn, store, claim, packet, row, result, artifact, context, *_ = directory_candidate
    root, binary, artifact_root, folder = context
    first = independent_search(directory_candidate, "brave", seconds_old=30)
    second = independent_search(
        directory_candidate,
        "duckduckgo",
        query=first["request"]["query"] + " elsewhere" if case == "wrong_query" else None,
        counterevidence=case == "counterevidence",
    )
    items = [first, second]
    if case == "valid":
        from bizdar.discovery import research

        def cached_second(*args):
            assert args[6] == second["request"]
            return second["report"], True

        monkeypatch.setattr(research, "search_query", cached_second)
        items = research.complete_directory_search(
            conn,
            store,
            root,
            binary,
            {"BIZDAR_RESEARCH_ARTIFACTS": str(artifact_root)},
            folder,
            uuid4(),
            row["business_id"],
            claim,
            artifact,
            first["request"],
            first["report"],
        )
        assert items == [first, second]
    if case == "missing":
        items = [first]
    elif case == "duplicate":
        items = [first, first]
    elif case == "unfunded":
        second["report"]["reservation_id"] = str(uuid4())
    result.update(
        search_ref=first["report"]["artifact"],
        search_input_ref=first["report"]["input_ref"],
        directory_searches=items,
    )
    before = conn.execute("SELECT * FROM resource_budgets ORDER BY id").fetchall()
    published = publish_identity(
        conn, store, claim, packet, row, result, [artifact], presence_context=context
    )
    assert bool(published.get("directory_website_gap")) is (case == "valid")
    current = head(conn, row["business_id"])
    if case == "valid":
        proof = current_reviews(conn, store, root, artifact_root)[0]
        assert proof["version"] == "explicit-directory-website-gap-v7"
        legacy = derive(
            conn,
            store,
            root,
            binary,
            artifact_root,
            folder,
            current,
            policy_version="explicit-directory-website-gap-v4",
        )
        assert legacy is not None and legacy["version"] == "explicit-directory-website-gap-v4"
        assert legacy["valid_until"] == proof["valid_until"]
        assert datetime.fromisoformat(proof["valid_until"]) == datetime.fromisoformat(
            first["report"]["captured_at"]
        ) + timedelta(days=1)
        assert {item["report"]["artifact"]["sha256"] for item in items} <= references(proof)
        assert (
            derive(
                conn,
                store,
                root,
                binary,
                artifact_root,
                folder,
                current,
                policy_version="explicit-directory-website-gap-v3",
            )
            is None
        )
        data = WorkbenchData(
            database.dsn, database.dsn, artifact_root, source_root=root
        ).discovery()
        assert data["directory_website_gap_count"] == data["qualified_count"] == 1
        assert data["prospects"][0]["business_id"] == str(row["business_id"])
    else:
        assert current_reviews(conn, store, root, artifact_root) == []
    assert conn.execute("SELECT * FROM resource_budgets ORDER BY id").fetchall() == before


def test_held_directory_countersearch_retains_capture_and_fenced_retry_deadline(
    directory_candidate, monkeypatch
):
    from bizdar.discovery import research
    from bizdar.discovery.directory_presence import artifact_row

    conn, store, claim, _, row, _, artifact, context, *_ = directory_candidate
    root, binary, artifact_root, folder = context
    first = independent_search(directory_candidate, "brave")
    deadline = datetime.now(UTC) + timedelta(minutes=17)
    calls = []

    def held(*args):
        calls.append(args[6])
        return {"status": "deferred", "available_at": deadline.isoformat()}, False

    monkeypatch.setattr(research, "search_query", held)
    before = conn.execute("SELECT * FROM resource_budgets ORDER BY id").fetchall()
    outcome = research.complete_directory_search(
        conn,
        store,
        root,
        binary,
        {"BIZDAR_RESEARCH_ARTIFACTS": str(artifact_root)},
        folder,
        uuid4(),
        row["business_id"],
        claim,
        artifact,
        first["request"],
        first["report"],
    )
    assert outcome == {"outcome": "deferred", "available_at": deadline.isoformat()}
    job = conn.execute(
        "SELECT status,available_at FROM jobs WHERE id=%s", (claim.job_id,)
    ).fetchone()
    assert job["status"] == "pending" and job["available_at"] == deadline
    assert artifact_row(conn, artifact.artifact_id) == artifact
    assert calls == [
        dict(first["request"], engines=["duckduckgo"]),
        dict(
            first["request"],
            version="anonymous-exa-search-v1",
            origin="https://mcp.exa.ai",
            engines=["exa"],
        ),
    ]
    assert conn.execute("SELECT * FROM resource_budgets ORDER BY id").fetchall() == before
    assert (
        conn.execute(
            "SELECT count(*) n FROM audit_events WHERE entity_id=%s "
            "AND action='discovery.identity_checked'",
            (row["business_id"],),
        ).fetchone()["n"]
        == 0
    )
    with pytest.raises(psycopg.DatabaseError, match="lease is no longer current"):
        research.complete_directory_search(
            conn,
            store,
            root,
            binary,
            {"BIZDAR_RESEARCH_ARTIFACTS": str(artifact_root)},
            folder,
            uuid4(),
            row["business_id"],
            claim,
            artifact,
            first["request"],
            first["report"],
        )
    assert len(calls) == 2
