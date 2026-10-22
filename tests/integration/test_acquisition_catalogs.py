"""Person A's shared-ledger CLI integration and opt-in bounded live metadata probe."""

import hashlib
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path
from uuid import uuid4

import pytest

from bizdar.contracts.registry import validate_message
from tests.support.paths import ROOT

pytestmark = pytest.mark.integration


@pytest.fixture(scope="session")
def acquisition_binary(tmp_path_factory):
    binary = tmp_path_factory.mktemp("acquisition-bin") / "bizdar-crawl"
    subprocess.run(
        ["go", "build", "-o", str(binary), "./cmd/bizdar-crawl"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=True,
        timeout=60,
    )
    return binary


def budget(database, *, requests=20, byte_limit=128 << 20):
    with database.connect() as conn:
        return conn.execute(
            """INSERT INTO resource_budgets
               (scope_key, window_start, window_end, max_requests, max_bytes)
               VALUES (%s, clock_timestamp() - interval '1 second',
                       clock_timestamp() + interval '1 hour', %s, %s) RETURNING id""",
            ("acquisition-test-" + uuid4().hex, requests, byte_limit),
        ).fetchone()["id"]


def invoke(binary, database, budget_id, artifacts, *extra):
    env = os.environ.copy()
    env["BIZDAR_DATABASE_URL"] = database.dsn
    env["BIZDAR_EGRESS_STATE_DIR"] = str(artifacts.parent / "egress")
    return subprocess.run(
        [
            str(binary),
            "--budget-id",
            str(budget_id),
            "--mission-id",
            str(uuid4()),
            "--artifacts",
            str(artifacts),
            *extra,
        ],
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
        timeout=180,
        check=False,
    )


def test_exhausted_shared_budget_stops_network(database, acquisition_binary, tmp_path):
    bid = budget(database, requests=0)
    result = invoke(acquisition_binary, database, bid, tmp_path / "artifacts", "--pages", "2")
    assert result.returncode == 1
    report = json.loads(result.stdout)
    assert len(report["events"]) == 2
    assert all("budget admission" in event["error"] for event in report["events"])
    with database.connect() as conn:
        assert conn.execute("SELECT count(*) FROM budget_reservations").fetchone()["count"] == 0


def test_failed_dns_keeps_shared_reservation(database, acquisition_binary, tmp_path):
    bootstrap = {
        "version": "catalog-bootstrap-v1",
        "profiles": [
            {
                "origin": "https://not-a-host.invalid",
                "rule": "synthetic-metadata",
                "evidence_url": "https://not-a-host.invalid/policy",
            }
        ],
        "roots": [
            {
                "url": "https://not-a-host.invalid/catalog.json",
                "family": "stac",
                "publisher": "Synthetic unreachable source",
                "countries": [],
            }
        ],
    }
    path = tmp_path / "bootstrap.json"
    path.write_text(json.dumps(bootstrap))
    bid = budget(database)
    result = invoke(
        acquisition_binary, database, bid, tmp_path / "artifacts", "--bootstrap", str(path)
    )
    assert result.returncode == 1
    report = json.loads(result.stdout)
    assert "metadata transport" in report["events"][0]["error"]
    with database.connect() as conn:
        held = conn.execute(
            "SELECT state, request_allowance, byte_allowance FROM budget_reservations"
        ).fetchone()
        assert held == {"state": "held", "request_allowance": 1, "byte_allowance": (8 << 20) + 1}
        committed = conn.execute(
            "SELECT requests_committed, bytes_committed FROM resource_budgets WHERE id=%s", (bid,)
        ).fetchone()
        assert committed == {"requests_committed": 1, "bytes_committed": (8 << 20) + 1}


@pytest.mark.skipif(
    os.environ.get("BIZDAR_ACQUISITION_LIVE") != "1",
    reason="opt in with BIZDAR_ACQUISITION_LIVE=1; metadata-only public requests",
)
def test_live_metadata_capture_contracts_and_offline_replay(database, acquisition_binary, tmp_path):
    evidence = Path(os.environ.get("BIZDAR_ACQUISITION_EVIDENCE_DIR", str(tmp_path)))
    evidence.mkdir(parents=True, exist_ok=True)
    artifacts = evidence / "artifacts"
    shutil.copy2(acquisition_binary, evidence / "bizdar-crawl")
    pages = int(os.environ.get("BIZDAR_ACQUISITION_LIVE_PAGES", "8"))
    assert 1 <= pages <= 100
    bid = budget(database, requests=4 * pages + 8, byte_limit=256 << 20)
    result = invoke(acquisition_binary, database, bid, artifacts, "--pages", str(pages))
    (evidence / "catalog-run.json").write_text(result.stdout)
    assert result.returncode == 0, result.stderr
    report = json.loads(result.stdout)
    successes = [event for event in report["events"] if not event.get("error")]
    candidates = [candidate for event in successes for candidate in event["page"]["candidates"]]
    assert successes, report
    assert candidates, "metadata succeeded but returned no usable candidate messages"
    if os.environ.get("BIZDAR_ACQUISITION_REQUIRE_LINKED") == "1":
        seed_urls = {
            r["url"]
            for r in json.loads((ROOT / "config/catalog-bootstrap/roots.v1.json").read_text())[
                "roots"
            ]
        }
        linked = [e for e in successes if e["entry"]["relation"] == "publisher_catalog"]
        assert any(
            e["page"]["candidates"] and e["entry"]["root"]["url"] not in seed_urls for e in linked
        ), report
        assert any(
            link.get("evidence_pointer")
            for e in successes
            for link in e["page"]["links"]
            if link["relation"] == "publisher_portal"
        )
    for candidate in candidates:
        validate_message("acquisition/source-candidate", candidate)
        assert candidate["policy_status"] == "unknown"
        assert candidate["granularity"] == "unknown"
    for event in successes:
        artifact = event["capture"]["artifact"]
        digest = artifact["sha256"]
        raw = (artifacts / "sha256" / digest[:2] / digest).read_bytes()
        assert hashlib.sha256(raw).hexdigest() == digest
        assert len(raw) == artifact["byte_count"]
    with database.connect() as conn:
        reservations = conn.execute(
            """SELECT state, request_allowance, byte_allowance, requests_used, bytes_used
               FROM budget_reservations ORDER BY created_at, id"""
        ).fetchall()
        usage = conn.execute(
            "SELECT requests_committed, bytes_committed FROM resource_budgets WHERE id=%s", (bid,)
        ).fetchone()
    (evidence / "ledger-summary.json").write_text(
        json.dumps({"reservations": reservations, "committed": usage}, indent=2)
    )
    assert len(reservations) == sum(len(event["capture"]["hops"]) for event in report["events"])
    assert usage["requests_committed"] == sum(
        row["requests_used"] if row["state"] == "settled" else row["request_allowance"]
        for row in reservations
    )
    assert usage["bytes_committed"] == sum(
        row["bytes_used"] if row["state"] == "settled" else row["byte_allowance"]
        for row in reservations
    )
    # Replay runs without credentials and must not create new ledger reservations.
    env = os.environ.copy()
    env.pop("BIZDAR_DATABASE_URL", None)
    replay = subprocess.run(
        [
            str(acquisition_binary),
            "--replay",
            str(evidence / "catalog-run.json"),
            "--artifacts",
            str(artifacts),
        ],
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    assert replay.returncode == 0, replay.stderr
    assert json.loads(replay.stdout) == report
    with database.connect() as conn:
        assert conn.execute("SELECT count(*) FROM budget_reservations").fetchone()["count"] == len(
            reservations
        )
    # Reconstruct source candidates from captured metadata before policy
    # evaluation. No configured dataset rights means no download or DB access.
    empty_policy = evidence / "empty-source-policy.json"
    empty_policy.write_text(json.dumps({"version": "source-preview-policy-v1", "rules": []}))
    policy_probe = subprocess.run(
        [
            str(acquisition_binary),
            "--preview-catalog-run",
            str(evidence / "catalog-run.json"),
            "--artifacts",
            str(artifacts),
            "--source-policy",
            str(empty_policy),
        ],
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    assert policy_probe.returncode == 0, policy_probe.stderr
    previews = json.loads(policy_probe.stdout)
    (evidence / "preview-run.json").write_text(policy_probe.stdout)
    assert len(previews["results"]) == len({c["candidate_id"] for c in candidates})
    assert all(r["status"] in {"rejected", "deferred", "quarantined"} for r in previews["results"])
    assert all("capture" not in r for r in previews["results"])
    if os.environ.get("BIZDAR_ACQUISITION_LIVE_ROWS") == "1":
        real_preview = invoke(
            acquisition_binary,
            database,
            bid,
            artifacts,
            "--preview-catalog-run",
            str(evidence / "catalog-run.json"),
            "--preview-limit",
            "4",
        )
        (evidence / "permitted-preview-run.json").write_text(real_preview.stdout)
        previewed = json.loads(real_preview.stdout)
        failed = any(r["status"] == "fetch_failed" for r in previewed["results"])
        assert real_preview.returncode == int(failed), real_preview.stderr
        assert any(r["status"] == "captured" for r in previewed["results"]), (
            "no permitted live distributions were captured",
            previewed,
        )
        with database.connect() as conn:
            all_reservations = conn.execute(
                """SELECT state,request_allowance,byte_allowance,
                   requests_used,bytes_used,extensions FROM budget_reservations
                   ORDER BY created_at,id"""
            ).fetchall()
            total_usage = conn.execute(
                "SELECT requests_committed,bytes_committed FROM resource_budgets WHERE id=%s",
                (bid,),
            ).fetchone()
        assert len(all_reservations) == len(reservations) + sum(
            len(r.get("capture", {}).get("hops") or []) for r in previewed["results"]
        )
        assert total_usage["requests_committed"] == sum(
            r["requests_used"] if r["state"] == "settled" else r["request_allowance"]
            for r in all_reservations
        )
        assert total_usage["bytes_committed"] == sum(
            r["bytes_used"] if r["state"] == "settled" else r["byte_allowance"]
            for r in all_reservations
        )
        assert any(
            r["extensions"].get("acquisition.kind") == "distribution_preview"
            for r in all_reservations
        )
        (evidence / "combined-ledger-summary.json").write_text(
            json.dumps({"reservations": all_reservations, "committed": total_usage}, indent=2)
        )
        if os.environ.get("BIZDAR_ACQUISITION_LIVE_INGEST") == "1":
            worker_env = os.environ.copy()
            worker_env["BIZDAR_DATABASE_URL"] = database.dsn

            def ingestion(command, *extra):
                return subprocess.run(
                    [
                        sys.executable,
                        "-m",
                        "bizdar.ingest",
                        command,
                        "--artifacts",
                        str(artifacts),
                        *extra,
                    ],
                    cwd=ROOT,
                    env=worker_env,
                    capture_output=True,
                    text=True,
                    check=False,
                    timeout=120,
                )

            enqueued = ingestion(
                "enqueue", "--preview-run", str(evidence / "permitted-preview-run.json")
            )
            assert enqueued.returncode == 0, enqueued.stderr
            work = ingestion("work", "--jobs", "4")
            (evidence / "ingestion-run.json").write_text(work.stdout)
            assert work.returncode == 0, work.stderr
            completed = json.loads(work.stdout)
            assert sum(len(r["business_ids"]) for r in completed["results"]) > 0, completed
            with database.connect() as conn:
                domain_counts = {
                    table: conn.execute("SELECT count(*) AS n FROM " + table).fetchone()["n"]
                    for table in [
                        "businesses",
                        "locations",
                        "source_records",
                        "source_releases",
                        "evidence_artifacts",
                    ]
                }
                assert domain_counts["businesses"] > 0
                assert (
                    conn.execute(
                        "SELECT count(*) AS n FROM source_records WHERE business_id IS NOT NULL"
                    ).fetchone()["n"]
                    > 0
                )
                assert (
                    conn.execute(
                        """SELECT count(*) AS n FROM source_records
                           WHERE fields->>'identity_state'='verified'"""
                    ).fetchone()["n"]
                    == 0
                )
            from bizdar.discovery.inspect import PreviewResult
            from bizdar.ingest.prepare import source_identity

            publishers = {
                str(source_identity(entry)[0]): entry.admission.candidate.publisher
                for raw in previewed["results"]
                if raw["status"] == "captured"
                for entry in [PreviewResult.model_validate(raw)]
            }
            with database.connect() as conn:
                yields = conn.execute(
                    """SELECT rel.source_id::text AS source_id,
                              count(DISTINCT sr.business_id) AS businesses,
                              count(*) AS source_records
                       FROM source_records sr
                       JOIN source_releases rel ON rel.id=sr.source_release_id
                       WHERE sr.business_id IS NOT NULL
                       GROUP BY rel.source_id ORDER BY rel.source_id"""
                ).fetchall()
                assert (
                    conn.execute(
                        "SELECT count(*) AS n FROM businesses WHERE operating_state <> 'unknown'"
                    ).fetchone()["n"]
                    == 0
                )
            publisher_yield = [dict(row, publisher=publishers[row["source_id"]]) for row in yields]
            (evidence / "publisher-yield.json").write_text(json.dumps(publisher_yield, indent=2))
            minimum = int(os.environ.get("BIZDAR_ACQUISITION_REQUIRE_PUBLISHERS", "1"))
            assert len({r["publisher"] for r in publisher_yield if r["businesses"] > 0}) >= minimum
            (evidence / "ingestion-counts.json").write_text(json.dumps(domain_counts, indent=2))
            again = ingestion(
                "enqueue", "--preview-run", str(evidence / "permitted-preview-run.json")
            )
            assert again.returncode == 0, again.stderr
            assert json.loads(again.stdout) == json.loads(enqueued.stdout)
            idle = ingestion("work", "--jobs", "4")
            assert idle.returncode == 0, idle.stderr
            assert json.loads(idle.stdout)["completed"] == 0
            with database.connect() as conn:
                assert {
                    table: conn.execute("SELECT count(*) AS n FROM " + table).fetchone()["n"]
                    for table in domain_counts
                } == domain_counts


def test_rdf_go_capture_replay_matches_python_provenance_verifier(
    acquisition_binary, captured_rdf_preview, tmp_path
):
    from datetime import UTC, datetime
    from uuid import NAMESPACE_URL, uuid5

    from bizdar.discovery.inspect import inspect_run
    from bizdar.discovery.preview import canonical

    run, policy, store = captured_rdf_preview
    original = run["results"][0]["admission"]["candidate"]
    catalog_url = "https://catalog.example.com/catalog.rdf"
    metadata_hash = original["metadata_hash"]
    metadata = store.read(metadata_hash, max_bytes=8 << 20)
    root = {
        "url": catalog_url,
        "family": "dcat-rdf",
        "publisher": "Synthetic publisher",
        "countries": ["CA"],
    }
    bootstrap = {
        "version": "catalog-bootstrap-v1",
        "profiles": [
            {
                "origin": "https://catalog.example.com",
                "rule": "synthetic-metadata",
                "evidence_url": "https://catalog.example.com/terms",
            }
        ],
        "roots": [root],
    }
    bootstrap_bytes = canonical(bootstrap)
    bootstrap_path = tmp_path / "rdf-bootstrap.json"
    bootstrap_path.write_bytes(bootstrap_bytes)
    stamp = original["discovered_at"].replace("+00:00", "Z")
    identity_parts = [
        "source-candidate-v2",
        run["mission_id"],
        "dcat-rdf",
        catalog_url,
        "source-one",
        original["distribution_url"],
    ]
    candidate = {
        **original,
        "candidate_id": str(
            uuid5(NAMESPACE_URL, json.dumps(identity_parts, separators=(",", ":")))
        ),
        "catalog_url": catalog_url,
        "landing_url": catalog_url,
        "discovered_at": stamp,
        "policy_status": "unknown",
        "policy_rule": None,
        "license_evidence_ref": None,
        "extensions": {
            **original["extensions"],
            "acquisition.metadata_url": catalog_url,
            "acquisition.metadata_ref": "urn:sha256:" + metadata_hash,
            "acquisition.distribution_title": "",
            "acquisition.distribution_format": "",
        },
    }
    report = {
        "version": "catalog-run-v1",
        "parser_version": "catalog-parser-v3",
        "mission_id": run["mission_id"],
        "bootstrap_sha256": hashlib.sha256(bootstrap_bytes).hexdigest(),
        "started_at": stamp,
        "completed_at": stamp,
        "pending": 0,
        "stop_reason": "reachable_frontier_exhausted",
        "events": [
            {
                "entry": {
                    "root": root,
                    "url": catalog_url,
                    "parent": "",
                    "relation": "bootstrap",
                    "depth": 0,
                },
                "capture": {
                    "requested_url": catalog_url,
                    "source_url": catalog_url,
                    "captured_at": stamp,
                    "mime_type": "application/rdf+xml",
                    "artifact": {"sha256": metadata_hash, "byte_count": len(metadata)},
                    "hops": [],
                },
                "page": {"candidates": [candidate], "links": []},
                "deferred": [],
            }
        ],
    }
    manifest_path = tmp_path / "rdf-catalog-run.json"
    manifest_path.write_bytes(canonical(report))
    result = subprocess.run(
        [
            str(acquisition_binary),
            "--bootstrap",
            str(bootstrap_path),
            "--replay",
            str(manifest_path),
            "--artifacts",
            str(tmp_path / "artifacts"),
        ],
        cwd=ROOT,
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    replayed = json.loads(result.stdout)
    reconstructed = replayed["events"][0]["page"]["candidates"][0]
    validate_message("acquisition/source-candidate", reconstructed)
    # Feed the exact Go-verified candidate through the separately captured,
    # explicitly synthetic distribution and independent Python source verifier.
    entry = run["results"][0]
    approval = entry["admission"]["approval"]
    reconstructed.update(
        policy_status="allowed",
        policy_rule=approval["rule"],
        license_evidence_ref=approval["evidence_ref"],
    )
    entry["admission"]["candidate"] = reconstructed
    checked = inspect_run(canonical(run), policy, store, now=datetime(2026, 10, 20, 12, tzinfo=UTC))
    assert checked["results"][0]["status"] == "preview_validated", checked
    assert len(checked["results"][0]["records"]) == 2


@pytest.mark.skipif(
    os.environ.get("BIZDAR_ACQUISITION_LIVE_UK") != "1",
    reason="opt in for bounded UK bootstrap metadata acceptance",
)
def test_live_uk_catalog_uses_shipped_queries_and_produces_candidates(
    database, acquisition_binary, tmp_path
):
    evidence = Path(os.environ.get("BIZDAR_ACQUISITION_UK_EVIDENCE_DIR", str(tmp_path)))
    evidence.mkdir(parents=True, exist_ok=True)
    bootstrap = json.loads((ROOT / "config/catalog-bootstrap/roots.v1.json").read_text())
    uk_roots = [root for root in bootstrap["roots"] if root["countries"] == ["GB"]]
    assert uk_roots and all(root.get("query_terms") for root in uk_roots)
    # This connector health probe uses the shipped generic root/query families,
    # never a manually selected dataset. Full multi-publisher acceptance is separate.
    bootstrap["roots"] = uk_roots
    path = evidence / "uk-bootstrap.json"
    path.write_text(json.dumps(bootstrap))
    artifacts = evidence / "artifacts"
    shutil.copy2(acquisition_binary, evidence / "bizdar-crawl")
    bid = budget(database, requests=16)
    result = invoke(
        acquisition_binary, database, bid, artifacts, "--bootstrap", str(path), "--pages", "6"
    )
    (evidence / "catalog-run.json").write_text(result.stdout)
    report = json.loads(result.stdout)
    candidates = [c for e in report["events"] for c in e["page"]["candidates"]]
    assert result.returncode == 0, report
    assert candidates, report
    linked = [e for e in report["events"] if e["entry"]["relation"] == "publisher_catalog"]
    assert any(not e.get("error") and e["page"]["candidates"] for e in linked), report
    assert all(e["entry"]["root"]["url"] not in {r["url"] for r in uk_roots} for e in linked)
    replay = invoke(
        acquisition_binary,
        database,
        bid,
        artifacts,
        "--bootstrap",
        str(path),
        "--replay",
        str(evidence / "catalog-run.json"),
    )
    assert replay.returncode == 0, replay.stderr
    assert json.loads(replay.stdout) == report
    for candidate in candidates:
        validate_message("acquisition/source-candidate", candidate)
    with database.connect() as conn:
        reservations = conn.execute(
            "SELECT state,requests_used,bytes_used FROM budget_reservations"
        ).fetchall()
        usage = conn.execute(
            "SELECT requests_committed,bytes_committed FROM resource_budgets WHERE id=%s", (bid,)
        ).fetchone()
    assert all(r["state"] == "settled" for r in reservations)
    assert usage["requests_committed"] == len(reservations)
    assert usage["bytes_committed"] == sum(r["bytes_used"] for r in reservations)
    (evidence / "ledger-summary.json").write_text(
        json.dumps({"reservations": reservations, "usage": usage}, indent=2)
    )

    if os.environ.get("BIZDAR_ACQUISITION_LIVE_UK_ROWS") == "1":
        from datetime import UTC, datetime

        from bizdar.discovery.inspect import inspect_run
        from bizdar.platform.artifacts import ArtifactStore

        preview = invoke(
            acquisition_binary,
            database,
            bid,
            artifacts,
            "--bootstrap",
            str(path),
            "--preview-catalog-run",
            str(evidence / "catalog-run.json"),
            "--preview-limit",
            "4",
        )
        (evidence / "preview-run.json").write_text(preview.stdout)
        preview_run = json.loads(preview.stdout)
        failed = [r for r in preview_run["results"] if r["status"] == "fetch_failed"]
        captured = [r for r in preview_run["results"] if r["status"] == "captured"]
        assert preview.returncode == int(bool(failed)), preview.stderr
        assert captured or failed, "no policy-permitted source was actually attempted"
        with ArtifactStore(artifacts) as store:
            inspected = inspect_run(
                preview.stdout.encode(),
                (ROOT / "config/discovery/source-policy.v1.json").read_bytes(),
                store,
                now=datetime.now(UTC),
            )
        (evidence / "inspection-run.json").write_text(json.dumps(inspected, indent=2))

        if not captured:
            assert all(not r["records"] for r in inspected["results"])
        with database.connect() as conn:
            combined = conn.execute(
                "SELECT requests_committed,bytes_committed FROM resource_budgets WHERE id=%s",
                (bid,),
            ).fetchone()
        (evidence / "row-probe-summary.json").write_text(
            json.dumps(
                {
                    "captured": len(captured),
                    "failed": len(failed),
                    "staged_records": sum(
                        row["status"] == "staged"
                        for r in inspected["results"]
                        for row in r["records"]
                    ),
                    "mapped_preview_observed": any(
                        r["status"] == "preview_validated" and r["records"]
                        for r in inspected["results"]
                    ),
                    "independent_usefulness_audit": "not_performed",
                    "combined_usage": combined,
                },
                indent=2,
            )
        )


def web_input(path, url):
    from datetime import UTC, datetime, timedelta

    snapshot = {
        "version": "web-capture-input-v2",
        "max_pages": 8,
        "refresh_utc": datetime.now(UTC).date().isoformat(),
        "url": url,
        "approval": {
            "rule": "public-httpbingo-read-only-diagnostic-v1",
            "evidence_url": "https://httpbingo.org/",
            "origins": ["https://httpbingo.org"],
            "valid_until": (datetime.now(UTC) + timedelta(hours=1)).isoformat(),
        },
    }
    path.write_text(json.dumps(snapshot))
    return path


def test_web_capture_cannot_dispatch_without_shared_budget(database, acquisition_binary, tmp_path):
    request = web_input(tmp_path / "input.json", "https://httpbingo.org/html")
    bid = budget(database, requests=0)
    result = invoke(
        acquisition_binary, database, bid, tmp_path / "artifacts", "--web-capture", str(request)
    )
    assert result.returncode == 1
    report = json.loads(result.stdout)
    assert report["status"] == "failed"
    assert "budget admission" in report["error"]
    assert not report["capture"]["capture"]["hops"]
    assert report["capture"]["robots_policy"] == "not-enforced-user-instruction-v1"
    with database.connect() as conn:
        assert conn.execute("SELECT count(*) AS n FROM budget_reservations").fetchone()["n"] == 0


def test_web_crawl_cannot_dispatch_without_shared_budget(database, acquisition_binary, tmp_path):
    request = web_input(tmp_path / "input.json", "https://httpbingo.org/links/6/0")
    snapshot = json.loads(request.read_text())
    snapshot["version"] = "web-crawl-input-v1"
    request.write_text(json.dumps(snapshot))
    bid = budget(database, requests=0)
    result = invoke(
        acquisition_binary, database, bid, tmp_path / "artifacts", "--web-crawl", str(request)
    )
    assert result.returncode == 1
    report = json.loads(result.stdout)
    assert report["status"] == "failed" and report["stop_reason"] == "capture_error"
    assert len(report["events"]) == 1 and "budget admission" in report["events"][0]["error"]
    assert not report["events"][0]["capture"]["capture"]["hops"]
    with database.connect() as conn:
        assert conn.execute("SELECT count(*) AS n FROM budget_reservations").fetchone()["n"] == 0


@pytest.mark.parametrize("change", ["version", "limit", "refresh", "domain", "seed"])
def test_web_crawl_validation_precedes_budget_access(
    database, acquisition_binary, tmp_path, change
):
    request = web_input(tmp_path / "input.json", "https://httpbingo.org/links/6/0")
    snapshot = json.loads(request.read_text())
    snapshot["version"] = "web-crawl-input-v1"
    if change == "version":
        snapshot["version"] = "web-capture-input-v2"
    elif change == "limit":
        snapshot["max_pages"] = 50
    elif change == "refresh":
        snapshot["refresh_utc"] = ""
    elif change == "domain":
        snapshot["approval"]["origins"].append("https://example.org")
    else:
        snapshot["url"] = "http://169.254.169.254/latest"
    request.write_text(json.dumps(snapshot))
    result = invoke(
        acquisition_binary,
        database,
        budget(database),
        tmp_path / "artifacts",
        "--web-crawl",
        str(request),
    )
    assert result.returncode == 1 and not result.stdout
    with database.connect() as conn:
        assert conn.execute("SELECT count(*) AS n FROM budget_reservations").fetchone()["n"] == 0


@pytest.mark.skipif(
    os.environ.get("BIZDAR_ACQUISITION_LIVE_WEB") != "1",
    reason="opt in for bounded static navigation through the shared public HTTP controller",
)
def test_live_web_crawl_follows_captured_links_and_bounds_numeric_pagination(
    database, acquisition_binary, tmp_path
):
    evidence = Path(os.environ.get("BIZDAR_ACQUISITION_WEB_CRAWL_EVIDENCE_DIR", str(tmp_path)))
    evidence.mkdir(parents=True, exist_ok=True)
    shutil.copy2(acquisition_binary, evidence / "bizdar-crawl")
    artifacts = evidence / "artifacts"
    request = web_input(evidence / "input.json", "https://httpbingo.org/links/6/0")
    snapshot = json.loads(request.read_text())
    snapshot["version"] = "web-crawl-input-v1"
    request.write_text(json.dumps(snapshot))
    bid = budget(database, requests=20, byte_limit=8 << 20)
    result = invoke(acquisition_binary, database, bid, artifacts, "--web-crawl", str(request))
    (evidence / "run.json").write_text(result.stdout)
    (evidence / "progress.jsonl").write_text(result.stderr)
    assert result.returncode == 0, result.stderr
    report = json.loads(result.stdout)
    assert report["version"] == "web-crawl-run-v1"
    assert report["parser_version"] == "static-navigation-v1"
    assert report["status"] == "completed" and report["stop_reason"] == "frontier_empty"
    assert len(report["events"]) == 3 and not report["pending"]
    events = report["events"]
    assert [event["entry"]["url"] for event in events] == [
        f"https://httpbingo.org/links/6/{n}" for n in range(3)
    ]
    assert any(
        link["reason"] == "repeated_path_query_shape" for event in events for link in event["links"]
    )
    for n, event in enumerate(events):
        wrapper = event["capture"]
        capture = wrapper["capture"]
        assert wrapper["robots_policy"] == "not-enforced-user-instruction-v1"
        assert wrapper["domain_attempts"][0]["ordinal"] == n + 1
        a = capture["artifact"]
        body = (artifacts / "sha256" / a["sha256"][:2] / a["sha256"]).read_bytes()
        assert hashlib.sha256(body).hexdigest() == a["sha256"]
        if n:
            assert event["entry"]["parent"] == events[0]["entry"]["url"]
            assert (
                event["entry"]["artifact_ref"]
                == "urn:sha256:" + events[0]["capture"]["capture"]["artifact"]["sha256"]
            )
    with database.connect() as conn:
        reservations = conn.execute(
            """SELECT state,requests_used,bytes_used,extensions
               FROM budget_reservations ORDER BY created_at,id"""
        ).fetchall()
        usage = conn.execute(
            "SELECT requests_committed,bytes_committed FROM resource_budgets WHERE id=%s", (bid,)
        ).fetchone()
        assert conn.execute("SELECT count(*) AS n FROM businesses").fetchone()["n"] == 0
    assert len(reservations) == 3 and usage["requests_committed"] == 3
    assert all(row["state"] == "settled" and row["requests_used"] == 1 for row in reservations)
    assert usage["bytes_committed"] == sum(row["bytes_used"] for row in reservations)
    assert all(row["extensions"]["acquisition.kind"] == "business_html" for row in reservations)
    (evidence / "ledger-summary.json").write_text(
        json.dumps({"reservations": reservations, "committed": usage}, indent=2)
    )


def test_private_web_approval_is_rejected_before_budget_access(
    database, acquisition_binary, tmp_path
):
    request = web_input(tmp_path / "input.json", "https://httpbingo.org/html")
    snapshot = json.loads(request.read_text())
    snapshot["approval"]["origins"] = ["http://169.254.169.254"]
    request.write_text(json.dumps(snapshot))
    bid = budget(database)
    result = invoke(
        acquisition_binary, database, bid, tmp_path / "artifacts", "--web-capture", str(request)
    )
    assert result.returncode == 1 and not result.stdout
    with database.connect() as conn:
        assert conn.execute("SELECT count(*) AS n FROM budget_reservations").fetchone()["n"] == 0


@pytest.mark.skipif(
    os.environ.get("BIZDAR_ACQUISITION_LIVE_WEB") != "1",
    reason="opt in for bounded direct public web capture and actual HTTP block verification",
)
def test_live_direct_web_captures_disallowed_route_stops_on_http_error_and_enforces_domain_limit(
    database, acquisition_binary, tmp_path
):
    evidence = Path(os.environ.get("BIZDAR_ACQUISITION_WEB_EVIDENCE_DIR", str(tmp_path)))
    evidence.mkdir(parents=True, exist_ok=True)
    shutil.copy2(acquisition_binary, evidence / "bizdar-crawl")
    artifacts = evidence / "artifacts"
    bid = budget(database, requests=20, byte_limit=8 << 20)
    for label, route in [
        ("html", "/html"),
        ("directive_ignored", "/deny"),
        ("http_block", "/status/403"),
    ]:
        request = web_input(evidence / f"{label}-input.json", "https://httpbingo.org" + route)
        result = invoke(acquisition_binary, database, bid, artifacts, "--web-capture", str(request))
        (evidence / f"{label}-run.json").write_text(result.stdout)
        (evidence / f"{label}-progress.jsonl").write_text(result.stderr)
        assert result.stdout, result.stderr
        report = json.loads(result.stdout)
        assert result.returncode == int(label == "http_block"), report
        assert report["status"] == ("blocked" if label == "http_block" else "captured")
        assert report["capture"]["version"] == "public-web-capture-v2"
        assert report["capture"]["robots_policy"] == "not-enforced-user-instruction-v1"
        capture = report["capture"]["capture"]
        attempts = report["capture"]["domain_attempts"]
        assert len(attempts) == 1 and attempts[0]["domain"] == "httpbingo.org"
        assert attempts[0]["reservation_id"] == capture["hops"][0]["reservation_id"]
        assert attempts[0]["ordinal"] == {"html": 1, "directive_ignored": 2, "http_block": 3}[label]
        if label == "http_block":
            assert capture["hops"][-1]["status"] == 403
            assert "web HTTP status 403" in report["error"]
            assert not capture["artifact"]["sha256"]
            continue
        assert capture["mime_type"] == ("text/html" if label == "html" else "text/plain")
        assert capture["hops"][-1]["status"] == 200
        a = capture["artifact"]
        digest = a["sha256"]
        body = (artifacts / "sha256" / digest[:2] / digest).read_bytes()
        assert len(body) == a["byte_count"] and hashlib.sha256(body).hexdigest() == digest
    for ordinal in range(4, 9):
        request = web_input(evidence / f"fill-{ordinal}-input.json", "https://httpbingo.org/html")
        result = invoke(acquisition_binary, database, bid, artifacts, "--web-capture", str(request))
        (evidence / f"fill-{ordinal}-run.json").write_text(result.stdout)
        assert result.returncode == 0, result.stderr
        report = json.loads(result.stdout)
        assert report["status"] == "captured"
        assert report["capture"]["domain_attempts"][0]["ordinal"] == ordinal
    # More SQL budget is available, but a ninth page cannot create a new
    # allowance by changing the URL, policy expiry, or worker process.
    request = web_input(
        evidence / "exhausted-input.json", "https://httpbingo.org/html?branch=another"
    )
    result = invoke(acquisition_binary, database, bid, artifacts, "--web-capture", str(request))
    (evidence / "exhausted-run.json").write_text(result.stdout)
    assert result.returncode == 1
    exhausted = json.loads(result.stdout)
    assert exhausted["status"] == "exhausted" and exhausted["available_at"]
    assert exhausted["capture"]["domain_attempts"] == []
    assert not exhausted["capture"]["capture"]["artifact"]["sha256"]
    with database.connect() as conn:
        reservations = conn.execute(
            """SELECT state,request_allowance,byte_allowance,requests_used,bytes_used,extensions
               FROM budget_reservations ORDER BY created_at,id"""
        ).fetchall()
        usage = conn.execute(
            "SELECT requests_committed,bytes_committed FROM resource_budgets WHERE id=%s", (bid,)
        ).fetchone()
        assert conn.execute("SELECT count(*) AS n FROM businesses").fetchone()["n"] == 0
    assert len(reservations) == 9 and usage["requests_committed"] == 8
    assert all(r["state"] == "settled" for r in reservations)
    assert [r["requests_used"] for r in reservations] == [1] * 8 + [0]
    assert reservations[-1]["bytes_used"] == 0
    assert usage["bytes_committed"] == sum(r["bytes_used"] for r in reservations)
    assert all(r["extensions"]["acquisition.kind"] == "business_html" for r in reservations)
    assert all("/robots.txt" not in r["extensions"]["acquisition.url"] for r in reservations)
    assert {r["extensions"]["acquisition.url"] for r in reservations} == {
        "https://httpbingo.org/html",
        "https://httpbingo.org/deny",
        "https://httpbingo.org/status/403",
        "https://httpbingo.org/html?branch=another",
    }
    (evidence / "ledger-summary.json").write_text(
        json.dumps({"reservations": reservations, "committed": usage}, indent=2)
    )


@pytest.mark.parametrize(
    "change",
    [
        {"max_pages": 0},
        {"max_pages": 9},
        {"refresh_utc": ""},
        {"refresh_utc": "2999-01-01"},
        {"version": "web-capture-input-v1"},
    ],
)
def test_web_bound_and_refresh_input_validation_precedes_database_use(
    database, acquisition_binary, tmp_path, change
):
    request = web_input(tmp_path / "input.json", "https://httpbingo.org/html")
    snapshot = json.loads(request.read_text())
    snapshot.update(change)
    request.write_text(json.dumps(snapshot))
    bid = budget(database, requests=0)
    result = invoke(
        acquisition_binary, database, bid, tmp_path / "artifacts", "--web-capture", str(request)
    )
    assert result.returncode == 1 and not result.stdout
    with database.connect() as conn:
        assert conn.execute("SELECT count(*) AS n FROM budget_reservations").fetchone()["n"] == 0
