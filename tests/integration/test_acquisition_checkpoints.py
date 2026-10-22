"""Real PostgreSQL and process-boundary checks for durable catalog discovery."""

import hashlib
import json
import os
import shutil
import subprocess
import sys
import time
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

import pytest

from bizdar.platform.artifacts import ArtifactStore
from tests.support.paths import ROOT

pytestmark = pytest.mark.integration


@pytest.fixture(scope="session")
def checkpoint_binary(tmp_path_factory):
    binary = tmp_path_factory.mktemp("checkpoint-bin") / "bizdar-crawl"
    subprocess.run(
        ["go", "build", "-trimpath", "-o", str(binary), "./cmd/bizdar-crawl"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=True,
        timeout=60,
    )
    return binary


@pytest.fixture
def checkpoint_source(tmp_path):
    cfg = {
        "version": "catalog-bootstrap-v1",
        "profiles": [
            {
                "origin": "https://source-a.invalid",
                "rule": "synthetic-metadata",
                "evidence_url": "https://source-a.invalid/terms",
            },
            {
                "origin": "https://source-b.invalid",
                "rule": "synthetic-metadata",
                "evidence_url": "https://source-b.invalid/terms",
            },
        ],
        "roots": [
            {
                "url": "https://" + host + "/catalog.json",
                "family": "stac",
                "publisher": "Synthetic " + host,
                "countries": [],
            }
            for host in ["source-a.invalid", "source-b.invalid"]
        ],
    }
    path = tmp_path / "bootstrap.json"
    path.write_text(json.dumps(cfg))
    return path


def invoke(binary, database, root, bootstrap, *args):
    env = os.environ.copy()
    env["BIZDAR_DATABASE_URL"] = database.dsn
    env["BIZDAR_EGRESS_STATE_DIR"] = str(root.parent / "egress")
    return subprocess.run(
        [str(binary), "--bootstrap", str(bootstrap), "--artifacts", str(root), *args],
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )


def seed(binary, database, tmp_path, bootstrap, *, requests=10):
    with database.connect() as conn:
        budget = conn.execute(
            """INSERT INTO resource_budgets
           (scope_key,window_start,window_end,max_requests,max_bytes)
           VALUES (%s,clock_timestamp()-interval '1 second',
                   clock_timestamp()+interval '1 hour',%s,67108864)
           RETURNING id""",
            ("checkpoint-test-" + uuid4().hex, requests),
        ).fetchone()["id"]
    args = [
        "--enqueue-catalog-cycle",
        "--catalog-cycle",
        "synthetic-cycle",
        "--mission-id",
        str(uuid4()),
        "--budget-id",
        str(budget),
        "--pages",
        "2",
    ]
    first = invoke(binary, database, tmp_path / "artifacts", bootstrap, *args)
    assert first.returncode == 0, first.stderr
    again = invoke(binary, database, tmp_path / "artifacts", bootstrap, *args)
    assert again.returncode == 0, again.stderr
    assert json.loads(first.stdout) == json.loads(again.stdout)
    return json.loads(first.stdout)["job_id"]


def test_new_worker_process_resumes_frontier_without_reissuing_completed_probe(
    database, checkpoint_binary, checkpoint_source, tmp_path
):
    seed_id = seed(checkpoint_binary, database, tmp_path, checkpoint_source)
    with database.connect() as conn:
        assert conn.execute("SELECT count(*) AS n FROM jobs").fetchone()["n"] == 1
    first = invoke(
        checkpoint_binary,
        database,
        tmp_path / "artifacts",
        checkpoint_source,
        "--work-catalog-jobs",
        "1",
    )
    assert first.returncode == 0, first.stderr
    first_result = json.loads(first.stdout)
    assert first_result["completed"] == 1
    assert first_result["results"][0]["probes"] == 1
    assert first_result["results"][0]["next_checkpoint_ref"]
    with database.connect() as conn:
        assert (
            conn.execute("SELECT status FROM jobs WHERE id=%s", (seed_id,)).fetchone()["status"]
            == "succeeded"
        )
        assert (
            conn.execute("SELECT count(*) AS n FROM jobs WHERE status='pending'").fetchone()["n"]
            == 1
        )
    second = invoke(
        checkpoint_binary,
        database,
        tmp_path / "artifacts",
        checkpoint_source,
        "--work-catalog-jobs",
        "1",
    )
    assert second.returncode == 0, second.stderr
    final = json.loads(second.stdout)["results"][0]
    assert final["probes"] == 2
    assert final["stop_reason"] == "reachable_frontier_exhausted"
    with ArtifactStore(tmp_path / "artifacts") as store:
        manifest = json.loads(
            store.read(final["final_report_ref"].removeprefix("urn:sha256:"), max_bytes=32 << 20)
        )
    assert len(manifest["events"]) == 2
    assert [e["entry"]["url"] for e in manifest["events"]] == [
        "https://source-a.invalid/catalog.json",
        "https://source-b.invalid/catalog.json",
    ]
    assert all("metadata transport" in e["error"] for e in manifest["events"])
    idle = invoke(
        checkpoint_binary,
        database,
        tmp_path / "artifacts",
        checkpoint_source,
        "--work-catalog-jobs",
        "2",
    )
    assert idle.returncode == 0, idle.stderr
    assert json.loads(idle.stdout)["completed"] == 0
    with database.connect() as conn:
        assert conn.execute("SELECT count(*) AS n FROM budget_reservations").fetchone()["n"] == 2
        assert (
            conn.execute("SELECT count(*) AS n FROM jobs WHERE status='succeeded'").fetchone()["n"]
            == 2
        )


def test_budget_pause_retains_original_checkpoint_without_fake_source_completion(
    database, checkpoint_binary, checkpoint_source, tmp_path
):
    seed_id = seed(checkpoint_binary, database, tmp_path, checkpoint_source, requests=0)
    result = invoke(
        checkpoint_binary,
        database,
        tmp_path / "artifacts",
        checkpoint_source,
        "--work-catalog-jobs",
        "1",
    )
    assert result.returncode == 1
    assert "catalog_budget_unavailable" in result.stderr
    with database.connect() as conn:
        job = conn.execute(
            "SELECT status,result_ref,last_error FROM jobs WHERE id=%s", (seed_id,)
        ).fetchone()
        assert job["status"] == "pending"
        assert job["result_ref"] is None
        assert job["last_error"]["retryable"]
        assert conn.execute("SELECT count(*) AS n FROM jobs").fetchone()["n"] == 1
        assert conn.execute("SELECT count(*) AS n FROM budget_reservations").fetchone()["n"] == 0


def test_expired_catalog_claim_is_reaped_and_replaced_without_losing_input(
    database, checkpoint_binary, checkpoint_source, tmp_path
):
    seed_id = seed(checkpoint_binary, database, tmp_path, checkpoint_source)
    with database.connect() as conn:
        claimed = conn.execute(
            "SELECT * FROM bizdar_claim_job('synthetic-dead-worker',1,ARRAY['catalog_search'])"
        ).fetchone()
        original_payload = claimed["payload_ref"]
        conn.execute(
            "UPDATE jobs SET lease_until=clock_timestamp()-interval '1 second' WHERE id=%s",
            (seed_id,),
        )
    recovered = invoke(
        checkpoint_binary,
        database,
        tmp_path / "artifacts",
        checkpoint_source,
        "--work-catalog-jobs",
        "1",
    )
    assert recovered.returncode == 0, recovered.stderr
    r = json.loads(recovered.stdout)
    assert r["expired_jobs_reaped"] == 1 and r["completed"] == 1
    assert r["results"][0]["checkpoint_ref"] == original_payload
    with database.connect() as conn:
        job = conn.execute(
            "SELECT attempt_count,status FROM jobs WHERE id=%s", (seed_id,)
        ).fetchone()
        assert job == {"attempt_count": 2, "status": "succeeded"}


def test_catalog_followup_failure_rolls_back_completion_and_retries_original_frontier(
    database, checkpoint_binary, checkpoint_source, tmp_path
):
    seed_id = seed(checkpoint_binary, database, tmp_path, checkpoint_source)
    with database.connect() as conn:
        conn.execute("""CREATE FUNCTION fail_catalog_followup() RETURNS trigger
            LANGUAGE plpgsql AS $$
            BEGIN RAISE EXCEPTION 'synthetic catalog storage contention' USING ERRCODE='40001';
            END $$""")
        conn.execute("""CREATE TRIGGER fail_catalog_followup BEFORE INSERT ON jobs
                        FOR EACH ROW EXECUTE FUNCTION fail_catalog_followup()""")
    failed = invoke(
        checkpoint_binary,
        database,
        tmp_path / "artifacts",
        checkpoint_source,
        "--work-catalog-jobs",
        "1",
    )
    assert failed.returncode == 1
    assert "synthetic catalog storage contention" in failed.stderr
    with database.connect() as conn:
        job = conn.execute(
            "SELECT status,result_ref,last_error FROM jobs WHERE id=%s", (seed_id,)
        ).fetchone()
        assert job["status"] == "pending" and job["result_ref"] is None
        assert job["last_error"]["retryable"]
        assert conn.execute("SELECT count(*) AS n FROM jobs").fetchone()["n"] == 1
        conn.execute("DROP TRIGGER fail_catalog_followup ON jobs")
        conn.execute("UPDATE jobs SET available_at=clock_timestamp() WHERE id=%s", (seed_id,))
    # The failed DNS attempt remains uncertain in the ledger and shared host
    # state even when SQL publication rolls back. Respect its actual deadline
    # before retrying; queue rollback must not reset egress admission.
    host_key = hashlib.sha256(b"source-a.invalid").hexdigest()
    host_state = json.loads((tmp_path / "egress" / ("host-" + host_key + ".json")).read_text())
    delay = (datetime.fromisoformat(host_state["not_before"]) - datetime.now(UTC)).total_seconds()
    assert 0 < delay < 35
    time.sleep(delay + 0.05)
    recovered = invoke(
        checkpoint_binary,
        database,
        tmp_path / "artifacts",
        checkpoint_source,
        "--work-catalog-jobs",
        "1",
    )
    assert recovered.returncode == 0, recovered.stderr
    assert json.loads(recovered.stdout)["completed"] == 1
    with database.connect() as conn:
        assert conn.execute("SELECT count(*) AS n FROM jobs").fetchone()["n"] == 2
        assert (
            conn.execute("SELECT count(*) AS n FROM jobs WHERE status='succeeded'").fetchone()["n"]
            == 1
        )
        assert (
            conn.execute("SELECT attempt_count FROM jobs WHERE id=%s", (seed_id,)).fetchone()[
                "attempt_count"
            ]
            == 2
        )


@pytest.mark.skipif(
    os.environ.get("BIZDAR_ACQUISITION_LIVE_CHECKPOINT") != "1",
    reason="opt in for live catalog checkpoint/restart verification",
)
def test_live_catalog_cycle_survives_one_process_per_probe_and_replays(
    database, checkpoint_binary, tmp_path
):
    evidence = Path(os.environ.get("BIZDAR_ACQUISITION_CHECKPOINT_EVIDENCE_DIR", str(tmp_path)))
    evidence.mkdir(parents=True, exist_ok=True)
    shutil.copy2(checkpoint_binary, evidence / "bizdar-crawl")
    artifacts = evidence / "artifacts"
    bootstrap = ROOT / "config/catalog-bootstrap/roots.v1.json"
    with database.connect() as conn:
        budget = conn.execute(
            """INSERT INTO resource_budgets
           (scope_key,window_start,window_end,max_requests,max_bytes)
           VALUES (%s,clock_timestamp()-interval '1 second',
                   clock_timestamp()+interval '1 hour',20,134217728) RETURNING id""",
            ("live-checkpoint-" + uuid4().hex,),
        ).fetchone()["id"]
    args = [
        "--enqueue-catalog-cycle",
        "--catalog-cycle",
        "live-checkpoint-restart",
        "--mission-id",
        str(uuid4()),
        "--budget-id",
        str(budget),
        "--pages",
        "8",
    ]
    seeded = invoke(checkpoint_binary, database, artifacts, bootstrap, *args)
    assert seeded.returncode == 0, seeded.stderr
    seed_result = json.loads(seeded.stdout)
    results = []
    final = None
    deadline = time.monotonic() + 180
    while time.monotonic() < deadline and final is None:
        work = invoke(checkpoint_binary, database, artifacts, bootstrap, "--work-catalog-jobs", "1")
        assert work.returncode == 0, work.stderr
        worker = json.loads(work.stdout)
        assert worker["completed"] <= 1
        results.extend(worker["results"])
        (evidence / "checkpoint-events.json").write_text(json.dumps(results, indent=2))
        for result in worker["results"]:
            if result.get("final_report_ref"):
                final = result
        if worker["completed"] == 0:
            # Wait only for an authoritative ready-time of an actual pending
            # checkpoint. A transient empty observation is not completion.
            with database.connect() as conn:
                next_job = conn.execute("""SELECT greatest(0,extract(epoch FROM
                    (min(available_at)-clock_timestamp()))) AS delay FROM jobs
                    WHERE job_type='catalog_search' AND status='pending'""").fetchone()
            assert next_job["delay"] is not None, "cycle lost its pending checkpoint"
            time.sleep(min(2, max(0.05, float(next_job["delay"]))))
    assert final is not None, "catalog cycle did not finish before its declared test deadline"
    assert len(results) == 8
    assert [r["probes"] for r in results] == list(range(1, 9))
    with ArtifactStore(artifacts) as store:
        manifest_bytes = store.read(
            final["final_report_ref"].removeprefix("urn:sha256:"), max_bytes=32 << 20
        )
        committed_frontier = json.loads(
            store.read(
                final["committed_frontier_ref"].removeprefix("urn:sha256:"), max_bytes=8 << 20
            )
        )
        assert len(committed_frontier["event_refs"]) == 8
        assert len(committed_frontier["frontier"]["pending"]) == final["pending"]
    manifest = json.loads(manifest_bytes)
    assert len(manifest["events"]) == 8
    assert any(e["page"]["candidates"] for e in manifest["events"])
    (evidence / "catalog-run.json").write_bytes(manifest_bytes)
    (evidence / "checkpoint-events.json").write_text(json.dumps(results, indent=2))
    replay = invoke(
        checkpoint_binary,
        database,
        artifacts,
        bootstrap,
        "--replay",
        str(evidence / "catalog-run.json"),
    )
    assert replay.returncode == 0, replay.stderr
    assert json.loads(replay.stdout) == manifest
    repeated = invoke(checkpoint_binary, database, artifacts, bootstrap, *args)
    assert repeated.returncode == 0, repeated.stderr
    assert json.loads(repeated.stdout) == seed_result
    idle = invoke(checkpoint_binary, database, artifacts, bootstrap, "--work-catalog-jobs", "1")
    assert idle.returncode == 0, idle.stderr
    assert json.loads(idle.stdout)["completed"] == 0
    with database.connect() as conn:
        reservations = conn.execute("""SELECT state,request_allowance,byte_allowance,
            requests_used,bytes_used FROM budget_reservations ORDER BY created_at,id""").fetchall()
        usage = conn.execute(
            "SELECT requests_committed,bytes_committed FROM resource_budgets WHERE id=%s", (budget,)
        ).fetchone()
        jobs = conn.execute(
            "SELECT status,attempt_count FROM jobs WHERE job_type='catalog_search'"
        ).fetchall()
    assert len(jobs) == 8 and all(j["status"] == "succeeded" for j in jobs)
    assert len(reservations) == sum(len(e["capture"].get("hops") or []) for e in manifest["events"])
    assert usage["requests_committed"] == sum(
        r["requests_used"] if r["state"] == "settled" else r["request_allowance"]
        for r in reservations
    )
    assert usage["bytes_committed"] == sum(
        r["bytes_used"] if r["state"] == "settled" else r["byte_allowance"] for r in reservations
    )
    (evidence / "ledger-summary.json").write_text(
        json.dumps({"reservations": reservations, "committed": usage, "jobs": jobs}, indent=2)
    )
    if os.environ.get("BIZDAR_ACQUISITION_LIVE_CHECKPOINT_INGEST") == "1":
        env = os.environ.copy()
        env["BIZDAR_DATABASE_URL"] = database.dsn
        preview = invoke(
            checkpoint_binary,
            database,
            artifacts,
            bootstrap,
            "--preview-catalog-run",
            str(evidence / "catalog-run.json"),
            "--budget-id",
            str(budget),
        )
        (evidence / "preview-run.json").write_text(preview.stdout)
        previewed = json.loads(preview.stdout)
        failed = any(r["status"] == "fetch_failed" for r in previewed["results"])
        assert preview.returncode == int(failed), preview.stderr
        assert any(r["status"] == "captured" for r in previewed["results"])
        commands = [
            ("enqueue", ["--preview-run", str(evidence / "preview-run.json")]),
            ("work", ["--jobs", "4"]),
        ]
        for command, extra in commands:
            process = subprocess.run(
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
                env=env,
                capture_output=True,
                text=True,
                check=False,
                timeout=120,
            )
            assert process.returncode == 0, process.stderr
            (evidence / ("ingestion-" + command + ".json")).write_text(process.stdout)
        worked = json.loads((evidence / "ingestion-work.json").read_bytes())
        assert sum(len(r["business_ids"]) for r in worked["results"]) > 0
        with database.connect() as conn:
            counts = {
                table: conn.execute("SELECT count(*) AS n FROM " + table).fetchone()["n"]
                for table in [
                    "businesses",
                    "locations",
                    "source_records",
                    "source_releases",
                    "evidence_artifacts",
                ]
            }
            final_usage = conn.execute(
                "SELECT requests_committed,bytes_committed FROM resource_budgets WHERE id=%s",
                (budget,),
            ).fetchone()
        (evidence / "ingestion-counts.json").write_text(json.dumps(counts, indent=2))
        (evidence / "combined-usage.json").write_text(json.dumps(final_usage, indent=2))
        assert counts["businesses"] > 0 and counts["source_records"] > 0
        enqueue_again = subprocess.run(
            [
                sys.executable,
                "-m",
                "bizdar.ingest",
                "enqueue",
                "--artifacts",
                str(artifacts),
                "--preview-run",
                str(evidence / "preview-run.json"),
            ],
            cwd=ROOT,
            env=env,
            capture_output=True,
            text=True,
            check=False,
            timeout=120,
        )
        assert enqueue_again.returncode == 0, enqueue_again.stderr
        assert json.loads(enqueue_again.stdout) == json.loads(
            (evidence / "ingestion-enqueue.json").read_bytes()
        )
        idle_ingestion = subprocess.run(
            [
                sys.executable,
                "-m",
                "bizdar.ingest",
                "work",
                "--artifacts",
                str(artifacts),
                "--jobs",
                "4",
            ],
            cwd=ROOT,
            env=env,
            capture_output=True,
            text=True,
            check=False,
            timeout=120,
        )
        assert idle_ingestion.returncode == 0, idle_ingestion.stderr
        assert json.loads(idle_ingestion.stdout)["completed"] == 0
        with database.connect() as conn:
            assert {
                table: conn.execute("SELECT count(*) AS n FROM " + table).fetchone()["n"]
                for table in counts
            } == counts


@pytest.mark.skipif(
    os.environ.get("BIZDAR_ACQUISITION_LIVE_KILL_DOWNLOAD") != "1",
    reason="opt in for real public streamed-transfer worker kill/recovery",
)
def test_killed_catalog_downloader_retains_uncertain_budget_and_recovers(
    database, checkpoint_binary, tmp_path
):
    """Actual CLI/HTTP/SIGKILL; the slow diagnostic response is not useful data."""
    from uuid import UUID

    from bizdar.platform.jobs import JobQueue, StaleLeaseError

    evidence = Path(os.environ.get("BIZDAR_ACQUISITION_KILL_EVIDENCE_DIR", str(tmp_path)))
    evidence.mkdir(parents=True, exist_ok=True)
    artifacts = tmp_path / "artifacts"
    bootstrap = json.loads((ROOT / "config/catalog-bootstrap/roots.v1.json").read_text())
    # Explicit diagnostic HTTP fixture profile, confined to this opt-in test.
    # The production bootstrap and public destination controls are unchanged.
    bootstrap["profiles"] = [
        {
            "origin": "https://httpbingo.org",
            "rule": "synthetic-public-stream-test",
            "evidence_url": "https://httpbingo.org/",
        },
        bootstrap["profiles"][0],
    ]
    bootstrap["roots"] = [
        {
            "url": "https://httpbingo.org/drip?duration=10&numbytes=100&delay=0&code=200",
            "family": "stac",
            "publisher": "Diagnostic slow response, not a dataset",
            "countries": [],
        },
        bootstrap["roots"][0],
    ]
    path = tmp_path / "kill-bootstrap.json"
    path.write_text(json.dumps(bootstrap))
    seed_id = seed(checkpoint_binary, database, tmp_path, path)
    env = os.environ.copy()
    env["BIZDAR_DATABASE_URL"] = database.dsn
    env["BIZDAR_EGRESS_STATE_DIR"] = str(artifacts.parent / "egress")
    telemetry_path = evidence / "killed-worker-transfer-events.jsonl"
    transfer = None
    started = time.monotonic()
    with telemetry_path.open("w") as stderr:
        process = subprocess.Popen(
            [
                str(checkpoint_binary),
                "--bootstrap",
                str(path),
                "--artifacts",
                str(artifacts),
                "--work-catalog-jobs",
                "1",
            ],
            cwd=ROOT,
            env=env,
            stdout=subprocess.PIPE,
            stderr=stderr,
            text=True,
        )
        try:
            deadline = time.monotonic() + 25
            while time.monotonic() < deadline:
                for line in telemetry_path.read_text().splitlines(keepends=True):
                    if not line.endswith("\n"):
                        continue
                    event = json.loads(line)
                    if event.get("stage") == "body_progress" and event["observed_body_bytes"] > 0:
                        transfer = event
                        break
                if transfer is not None:
                    assert process.poll() is None, "body was already fully consumed before kill"
                    assert transfer["status"] == 200
                    assert 0 < transfer["observed_body_bytes"] < 100
                    process.kill()
                    break
                assert process.poll() is None, telemetry_path.read_text()
                time.sleep(0.05)
            assert transfer is not None, "never observed an in-flight body; no kill claim is valid"
            stdout, _ = process.communicate(timeout=10)
            assert process.returncode < 0
            assert not stdout
        finally:
            if process.poll() is None:
                process.kill()
                process.wait(timeout=10)
    with database.connect() as conn:
        original = conn.execute(
            "SELECT status,result_ref,payload_ref,lease_token,attempt_count FROM jobs WHERE id=%s",
            (seed_id,),
        ).fetchone()
        assert original["status"] == "running" and original["result_ref"] is None
        assert original["attempt_count"] == 1
        held = conn.execute(
            "SELECT state,request_allowance,byte_allowance FROM budget_reservations WHERE id=%s",
            (transfer["reservation_id"],),
        ).fetchone()
        assert held == {"state": "held", "request_allowance": 1, "byte_allowance": (8 << 20) + 1}
        assert conn.execute("SELECT count(*) AS n FROM jobs").fetchone()["n"] == 1
        # Accelerate the 120-second lease after confirmed process death. This
        # tests real reaping/fencing without pretending elapsed wall time.
        conn.execute(
            "UPDATE jobs SET lease_until=clock_timestamp()-interval '1 second' WHERE id=%s",
            (seed_id,),
        )
    paused = invoke(checkpoint_binary, database, artifacts, path, "--work-catalog-jobs", "1")
    (evidence / "cooldown-worker-stderr.txt").write_text(paused.stderr)
    assert paused.returncode == 1 and "shared host cooldown until" in paused.stderr
    with database.connect() as conn:
        pending = conn.execute(
            "SELECT status,result_ref,payload_ref,available_at,attempt_count FROM jobs WHERE id=%s",
            (seed_id,),
        ).fetchone()
        assert pending["status"] == "pending" and pending["result_ref"] is None
        assert pending["payload_ref"] == original["payload_ref"] and pending["attempt_count"] == 2
        assert conn.execute("SELECT count(*) AS n FROM budget_reservations").fetchone()["n"] == 1
    remaining = (pending["available_at"] - datetime.now(UTC)).total_seconds()
    assert 0 < remaining < 35
    # This is the actual persisted request deadline plus host spacing. Waiting
    # it out proves a crash cannot turn a host into an immediately fresh slot.
    time.sleep(remaining + 0.05)
    recovered = invoke(checkpoint_binary, database, artifacts, path, "--work-catalog-jobs", "2")
    (evidence / "replacement-worker.json").write_text(recovered.stdout)
    (evidence / "replacement-worker-transfer-events.jsonl").write_text(recovered.stderr)
    assert recovered.returncode == 0, recovered.stderr
    result = json.loads(recovered.stdout)
    assert result["expired_jobs_reaped"] == 0
    assert result["completed"] == 2
    assert result["results"][0]["checkpoint_ref"] == original["payload_ref"]
    final = result["results"][-1]
    assert final["probes"] == 2
    with ArtifactStore(artifacts) as store:
        report = json.loads(
            store.read(final["final_report_ref"].removeprefix("urn:sha256:"), max_bytes=32 << 20)
        )
    assert len(report["events"]) == 2
    assert "MIME" in report["events"][0]["error"]
    assert not report["events"][1].get("error")
    assert report["events"][1]["entry"]["root"]["publisher"] == "Overture Maps Foundation"
    with database.connect() as conn:
        assert (
            conn.execute("SELECT count(*) AS n FROM jobs WHERE status='succeeded'").fetchone()["n"]
            == 2
        )
        assert (
            conn.execute("SELECT attempt_count FROM jobs WHERE id=%s", (seed_id,)).fetchone()[
                "attempt_count"
            ]
            == 3
        )
        assert (
            conn.execute(
                "SELECT state FROM budget_reservations WHERE id=%s", (transfer["reservation_id"],)
            ).fetchone()["state"]
            == "held"
        )
        reservations = conn.execute(
            """SELECT state,request_allowance,byte_allowance,requests_used,bytes_used
               FROM budget_reservations ORDER BY created_at,id"""
        ).fetchall()
        assert len(reservations) == 3
        assert sum(r["state"] == "settled" for r in reservations) == 2
        usage = conn.execute(
            "SELECT requests_committed,bytes_committed FROM resource_budgets"
        ).fetchone()
        assert usage["requests_committed"] == 3
        assert usage["bytes_committed"] == (8 << 20) + 1 + sum(
            r["bytes_used"] for r in reservations if r["state"] == "settled"
        )
    with database.connect() as conn, pytest.raises(StaleLeaseError):
        JobQueue(conn).finish(
            UUID(seed_id), original["lease_token"], result_ref=final["final_report_ref"]
        )
    before = usage.copy()
    idle = invoke(checkpoint_binary, database, artifacts, path, "--work-catalog-jobs", "2")
    assert idle.returncode == 0 and json.loads(idle.stdout)["completed"] == 0
    with database.connect() as conn:
        assert (
            conn.execute(
                "SELECT requests_committed,bytes_committed FROM resource_budgets"
            ).fetchone()
            == before
        )
        assert conn.execute("SELECT count(*) AS n FROM businesses").fetchone()["n"] == 0
    evidence_report = {
        "version": "catalog-killed-download-verification-v1",
        "diagnostic_source_is_not_business_data": True,
        "observed_before_kill": transfer,
        "process_returncode": process.returncode,
        "lease_expiry_accelerated_after_death": True,
        "expired_claim_recovered": True,
        "cooldown_deferred_without_dispatch": True,
        "host_deadline_wait_seconds": round(remaining, 3),
        "recovered_attempt_count": 3,
        "replacement_completed": result["completed"],
        "original_checkpoint_preserved": True,
        "stale_token_rejected": True,
        "uncertain_reservation_refunded": False,
        "reservations": reservations,
        "usage": usage,
        "idle_worker_spent_nothing": True,
        "duration_seconds": round(time.monotonic() - started, 3),
        "business_rows": 0,
    }
    (evidence / "recovery-summary.json").write_text(json.dumps(evidence_report, indent=2) + "\n")
    shutil.copyfile(checkpoint_binary, evidence / "bizdar-crawl")
    shutil.copytree(artifacts, evidence / "artifacts", dirs_exist_ok=True)
