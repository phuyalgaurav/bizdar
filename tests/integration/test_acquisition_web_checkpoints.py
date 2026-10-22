"""Shared-queue web frontier publication and real worker process recovery."""

import hashlib
import io
import json
import os
import shutil
import subprocess
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import UUID, uuid4

import pytest

from bizdar.platform.artifacts import ArtifactStore
from bizdar.platform.fingerprints import job_fingerprint
from bizdar.platform.jobs import JobQueue, StaleLeaseError
from tests.support.paths import ROOT

pytestmark = pytest.mark.integration


@pytest.fixture(scope="session")
def web_checkpoint_binary(tmp_path_factory):
    binary = tmp_path_factory.mktemp("web-checkpoint-bin") / "bizdar-crawl"
    subprocess.run(
        ["go", "build", "-trimpath", "-o", str(binary), "./cmd/bizdar-crawl"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=True,
        timeout=60,
    )
    return binary


def environment(database, evidence):
    env = os.environ.copy()
    env["BIZDAR_DATABASE_URL"] = database.dsn
    env["BIZDAR_EGRESS_STATE_DIR"] = str(evidence / "egress")
    return env


def command(binary, evidence, *args):
    # Durable web mode consumes its frozen inputs, not the current catalog file.
    return [
        str(binary),
        "--bootstrap",
        str(evidence / "deliberately-absent-catalog-bootstrap.json"),
        "--artifacts",
        str(evidence / "artifacts"),
        *args,
    ]


def invoke(binary, database, evidence, *args):
    return subprocess.run(
        command(binary, evidence, *args),
        cwd=ROOT,
        env=environment(database, evidence),
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )


def seed(binary, database, evidence, *, url="https://source-web.invalid/", requests=20):
    evidence.mkdir(parents=True, exist_ok=True)
    from urllib.parse import urlsplit

    parsed = urlsplit(url)
    input_path = evidence / "input.json"
    input_path.write_text(
        json.dumps(
            {
                "version": "web-crawl-input-v1",
                "max_pages": 8,
                "refresh_utc": datetime.now(UTC).date().isoformat(),
                "url": url,
                "approval": {
                    "rule": "explicit-public-web-checkpoint-test-v1",
                    "evidence_url": f"{parsed.scheme}://{parsed.netloc}/",
                    "origins": [f"{parsed.scheme}://{parsed.netloc}"],
                    "valid_until": (datetime.now(UTC) + timedelta(hours=1)).isoformat(),
                },
            }
        )
    )
    with database.connect() as conn:
        budget = conn.execute(
            """INSERT INTO resource_budgets
               (scope_key,window_start,window_end,max_requests,max_bytes)
               VALUES (%s,clock_timestamp()-interval '1 second',
                       clock_timestamp()+interval '1 hour',%s,8388608) RETURNING id""",
            ("web-checkpoint-" + uuid4().hex, requests),
        ).fetchone()["id"]
    args = [
        "--enqueue-web-cycle",
        str(input_path),
        "--mission-id",
        str(uuid4()),
        "--budget-id",
        str(budget),
    ]
    first = invoke(binary, database, evidence, *args)
    again = invoke(binary, database, evidence, *args)
    assert first.returncode == 0, first.stderr
    assert again.returncode == 0, again.stderr
    assert json.loads(first.stdout) == json.loads(again.stdout)
    (evidence / "enqueue.json").write_text(first.stdout)
    return json.loads(first.stdout)["job_id"], budget


def read_ref(evidence, ref, limit=32 << 20):
    with ArtifactStore(evidence / "artifacts") as store:
        return json.loads(store.read(ref.removeprefix("urn:sha256:"), max_bytes=limit))


def wait_ready(database):
    with database.connect() as conn:
        row = conn.execute(
            "SELECT min(available_at) AS due FROM jobs WHERE status='pending'"
        ).fetchone()
    if row["due"]:
        delay = (row["due"] - datetime.now(UTC)).total_seconds()
        assert delay < 20, "unexpectedly long wait must be diagnosed rather than bypassed"
        if delay > 0:
            time.sleep(delay + 0.05)


def test_durable_web_budget_pause_keeps_original_checkpoint(
    database, web_checkpoint_binary, tmp_path
):
    seed_id, _ = seed(web_checkpoint_binary, database, tmp_path, requests=0)
    run = invoke(web_checkpoint_binary, database, tmp_path, "--work-web-jobs", "1")
    assert run.returncode == 1 and "web_budget_unavailable" in run.stderr
    with database.connect() as conn:
        row = conn.execute(
            "SELECT status,result_ref,last_error,payload_ref FROM jobs WHERE id=%s", (seed_id,)
        ).fetchone()
        assert row["status"] == "pending" and row["result_ref"] is None
        assert row["last_error"]["retryable"]
        assert conn.execute("SELECT count(*) AS n FROM jobs").fetchone()["n"] == 1
        assert conn.execute("SELECT count(*) AS n FROM budget_reservations").fetchone()["n"] == 0
    state = read_ref(tmp_path, row["payload_ref"])
    assert not state["event_refs"] and state["committed_attempts"] == 0
    assert state["frontier"]["pending"][0]["url"] == "https://source-web.invalid/"


def test_expired_web_claim_restarts_same_input_and_stops_on_real_transport_error(
    database, web_checkpoint_binary, tmp_path
):
    seed_id, _ = seed(web_checkpoint_binary, database, tmp_path)
    with database.connect() as conn:
        dead = conn.execute(
            "SELECT * FROM bizdar_claim_job('dead-web-worker',120,ARRAY['evidence_capture'])"
        ).fetchone()
        conn.execute(
            "UPDATE jobs SET lease_until=clock_timestamp()-interval '1 second' WHERE id=%s",
            (seed_id,),
        )
    run = invoke(web_checkpoint_binary, database, tmp_path, "--work-web-jobs", "2")
    assert run.returncode == 0, run.stderr
    output = json.loads(run.stdout)
    assert output["completed"] == 1 and output["expired_jobs_reaped"] == 1
    result = output["results"][0]
    assert result["checkpoint_ref"] == dead["payload_ref"] and not result.get("next_checkpoint_ref")
    report = read_ref(tmp_path, result["final_report_ref"])
    assert report["status"] == "failed" and report["stop_reason"] == "capture_error"
    assert len(report["events"]) == 1 and "metadata transport" in report["events"][0]["error"]
    with database.connect() as conn, pytest.raises(StaleLeaseError):
        JobQueue(conn).finish(
            UUID(seed_id), dead["lease_token"], result_ref=result["final_report_ref"]
        )
    with database.connect() as conn:
        assert (
            conn.execute("SELECT attempt_count FROM jobs WHERE id=%s", (seed_id,)).fetchone()[
                "attempt_count"
            ]
            == 2
        )
        assert conn.execute("SELECT count(*) AS n FROM budget_reservations").fetchone()["n"] == 1
        assert conn.execute("SELECT count(*) AS n FROM businesses").fetchone()["n"] == 0


@pytest.mark.parametrize("change", ["recipe", "fingerprint", "mission"])
def test_durable_web_scope_drift_cannot_reach_network(
    database, web_checkpoint_binary, tmp_path, change
):
    seed_id, _ = seed(web_checkpoint_binary, database, tmp_path)
    with database.connect() as conn:
        row = conn.execute("SELECT * FROM jobs WHERE id=%s", (seed_id,)).fetchone()
        if change == "recipe":
            state = read_ref(tmp_path, row["payload_ref"])
            state["recipe_sha256"] = "0" * 64
            with ArtifactStore(tmp_path / "artifacts") as store:
                a = store.put(io.BytesIO(json.dumps(state).encode()), max_bytes=8 << 20)
            fingerprint = job_fingerprint(
                "evidence_capture",
                a.ref,
                a.sha256,
                state["recipe_sha256"],
                mission_id=row["mission_id"],
            )
            conn.execute(
                "UPDATE jobs SET payload_ref=%s,input_fingerprint=%s WHERE id=%s",
                (a.ref, fingerprint, seed_id),
            )
        elif change == "fingerprint":
            conn.execute("UPDATE jobs SET input_fingerprint=%s WHERE id=%s", ("0" * 64, seed_id))
        else:
            conn.execute(
                "UPDATE discovery_missions SET config_hash=%s WHERE id=%s",
                ("0" * 64, row["mission_id"]),
            )
    run = invoke(web_checkpoint_binary, database, tmp_path, "--work-web-jobs", "1")
    assert run.returncode == 1
    with database.connect() as conn:
        rejected = conn.execute(
            "SELECT status,result_ref,last_error FROM jobs WHERE id=%s", (seed_id,)
        ).fetchone()
        assert rejected["status"] == "dead" and rejected["result_ref"] is None
        assert rejected["last_error"]["retryable"] is False
        assert conn.execute("SELECT count(*) AS n FROM budget_reservations").fetchone()["n"] == 0


@pytest.mark.skipif(
    os.environ.get("BIZDAR_ACQUISITION_LIVE_WEB_CHECKPOINT") != "1",
    reason="opt in for public web checkpoint/process restart and actual publication SIGKILL",
)
def test_live_web_killed_before_atomic_publication_resumes_committed_frontier(
    database, web_checkpoint_binary, tmp_path
):
    evidence = Path(os.environ.get("BIZDAR_ACQUISITION_WEB_CHECKPOINT_EVIDENCE_DIR", str(tmp_path)))
    seed_id, budget = seed(
        web_checkpoint_binary, database, evidence, url="https://httpbingo.org/links/6/0"
    )
    shutil.copy2(web_checkpoint_binary, evidence / "bizdar-crawl")
    first = invoke(web_checkpoint_binary, database, evidence, "--work-web-jobs", "1")
    assert first.returncode == 0, first.stderr
    (evidence / "first-worker.json").write_text(first.stdout)
    first_result = json.loads(first.stdout)["results"][0]
    assert first_result["pages"] == 1 and first_result["next_checkpoint_ref"]
    wait_ready(database)
    with database.connect() as gate:
        gate.execute("SELECT pg_advisory_lock(721036)")
        gate.execute("""CREATE FUNCTION gate_web_finish() RETURNS trigger LANGUAGE plpgsql AS $$
            BEGIN PERFORM pg_advisory_xact_lock(721036); RETURN NEW; END $$""")
        gate.execute("""CREATE TRIGGER gate_web_finish BEFORE UPDATE ON jobs
            FOR EACH ROW WHEN (NEW.status='succeeded') EXECUTE FUNCTION gate_web_finish()""")
        with (evidence / "killed-worker-progress.jsonl").open("w") as progress:
            process = subprocess.Popen(
                command(web_checkpoint_binary, evidence, "--work-web-jobs", "1"),
                cwd=ROOT,
                env=environment(database, evidence),
                stdout=subprocess.PIPE,
                stderr=progress,
                text=True,
            )
            try:
                blocked = False
                deadline = time.monotonic() + 20
                while time.monotonic() < deadline:
                    with database.connect() as conn:
                        blocked = conn.execute(
                            """SELECT EXISTS(SELECT 1 FROM pg_stat_activity
                               WHERE datname=current_database() AND wait_event='advisory'
                               AND query LIKE 'SELECT bizdar_finish_job%') AS blocked"""
                        ).fetchone()["blocked"]
                    if blocked:
                        assert process.poll() is None
                        process.kill()
                        break
                    assert process.poll() is None
                    time.sleep(0.05)
                assert blocked, "publication never reached the observed transaction gate"
                stdout, _ = process.communicate(timeout=10)
                assert process.returncode < 0 and not stdout
            finally:
                if process.poll() is None:
                    process.kill()
                    process.wait(timeout=10)
        gate.execute("SELECT pg_advisory_unlock(721036)")
        gate.execute("DROP TRIGGER gate_web_finish ON jobs")
    with database.connect() as conn:
        rows = conn.execute("SELECT * FROM jobs ORDER BY created_at,id").fetchall()
        assert len(rows) == 2
        running = next(row for row in rows if row["status"] == "running")
        assert running["payload_ref"] == first_result["next_checkpoint_ref"]
        assert running["result_ref"] is None
        assert (
            conn.execute("SELECT count(*) AS n FROM jobs WHERE status='succeeded'").fetchone()["n"]
            == 1
        )
        conn.execute(
            "UPDATE jobs SET lease_until=clock_timestamp()-interval '1 second' WHERE id=%s",
            (running["id"],),
        )
    # The killed request completed HTTP before its publication was blocked.
    # Its ordinary shared host spacing still applies to the replacement.
    host_key = hashlib.sha256(b"httpbingo.org").hexdigest()
    host = json.loads((evidence / "egress" / ("host-" + host_key + ".json")).read_text())
    delay = (datetime.fromisoformat(host["not_before"]) - datetime.now(UTC)).total_seconds()
    assert delay < 20
    if delay > 0:
        time.sleep(delay + 0.05)
    results = []
    reaped = 0
    for n in range(4):
        wait_ready(database)
        run = invoke(web_checkpoint_binary, database, evidence, "--work-web-jobs", "1")
        (evidence / f"replacement-{n}.json").write_text(run.stdout)
        (evidence / f"replacement-{n}-progress.jsonl").write_text(run.stderr)
        assert run.returncode == 0, run.stderr
        output = json.loads(run.stdout)
        reaped += output["expired_jobs_reaped"]
        results.extend(output["results"])
        if results and results[-1].get("final_report_ref"):
            break
    assert reaped == 1 and len(results) == 2
    final = results[-1]
    assert results[0]["checkpoint_ref"] == running["payload_ref"]
    report = read_ref(evidence, final["final_report_ref"])
    (evidence / "final-report.json").write_text(json.dumps(report, indent=2))
    assert report["status"] == "completed" and len(report["events"]) == 3
    assert [e["entry"]["url"] for e in report["events"]] == [
        f"https://httpbingo.org/links/6/{n}" for n in range(3)
    ]
    assert [e["capture"]["domain_attempts"][0]["ordinal"] for e in report["events"]] == [1, 3, 4]
    with database.connect() as conn, pytest.raises(StaleLeaseError):
        JobQueue(conn).finish(
            running["id"], running["lease_token"], result_ref=final["final_report_ref"]
        )
    with database.connect() as conn:
        ledger = conn.execute(
            """SELECT state,requests_used,bytes_used,extensions FROM budget_reservations
               WHERE budget_id=%s ORDER BY created_at,id""",
            (budget,),
        ).fetchall()
        assert [r["extensions"]["acquisition.url"] for r in ledger] == [
            "https://httpbingo.org/links/6/0",
            "https://httpbingo.org/links/6/1",
            "https://httpbingo.org/links/6/1",
            "https://httpbingo.org/links/6/2",
        ]
        assert all(row["state"] == "settled" and row["requests_used"] == 1 for row in ledger)
        usage = conn.execute(
            "SELECT requests_committed,bytes_committed FROM resource_budgets WHERE id=%s", (budget,)
        ).fetchone()
        jobs = conn.execute(
            "SELECT id,status,attempt_count,payload_ref,result_ref FROM jobs ORDER BY created_at,id"
        ).fetchall()
        assert len(jobs) == 3 and all(j["status"] == "succeeded" for j in jobs)
        assert conn.execute("SELECT count(*) AS n FROM businesses").fetchone()["n"] == 0
    (evidence / "ledger-summary.json").write_text(
        json.dumps({"rows": ledger, "usage": usage}, indent=2)
    )
    (evidence / "jobs.json").write_text(json.dumps(jobs, default=str, indent=2))
    idle = invoke(web_checkpoint_binary, database, evidence, "--work-web-jobs", "4")
    assert idle.returncode == 0 and json.loads(idle.stdout)["completed"] == 0
    assert seed_id == str(jobs[0]["id"])


@pytest.mark.skipif(
    os.environ.get("BIZDAR_ACQUISITION_LIVE_WEB_CHECKPOINT") != "1",
    reason="opt in for real public web streamed-transfer SIGKILL and held-domain recovery",
)
def test_live_web_killed_during_download_retains_allowance_and_resumes_same_input(
    database, web_checkpoint_binary, tmp_path
):
    evidence = Path(
        os.environ.get("BIZDAR_ACQUISITION_WEB_DOWNLOAD_KILL_EVIDENCE_DIR", str(tmp_path))
    )
    seed_id, budget = seed(
        web_checkpoint_binary,
        database,
        evidence,
        url="https://httpbingo.org/drip?duration=10&numbytes=100&delay=0&code=200",
    )
    shutil.copy2(web_checkpoint_binary, evidence / "bizdar-crawl")
    progress_path = evidence / "killed-worker-progress.jsonl"
    transfer = None
    with progress_path.open("w") as progress:
        process = subprocess.Popen(
            command(web_checkpoint_binary, evidence, "--work-web-jobs", "1"),
            cwd=ROOT,
            env=environment(database, evidence),
            stdout=subprocess.PIPE,
            stderr=progress,
            text=True,
        )
        try:
            deadline = time.monotonic() + 20
            while time.monotonic() < deadline:
                for line in progress_path.read_text().splitlines(keepends=True):
                    if line.endswith("\n"):
                        event = json.loads(line)
                        if (
                            event.get("stage") == "body_progress"
                            and event["observed_body_bytes"] > 0
                        ):
                            transfer = event
                            break
                if transfer:
                    assert process.poll() is None
                    assert transfer["status"] == 200 and 0 < transfer["observed_body_bytes"] < 100
                    process.kill()
                    break
                assert process.poll() is None, progress_path.read_text()
                time.sleep(0.05)
            assert transfer is not None, "no in-flight streamed body observed; no kill proof"
            stdout, _ = process.communicate(timeout=10)
            assert process.returncode < 0 and not stdout
        finally:
            if process.poll() is None:
                process.kill()
                process.wait(timeout=10)
    key = hashlib.sha256(b"httpbingo.org").hexdigest()
    domain_path = evidence / "egress/domain-pages" / ("domain-" + key + ".json")
    assert json.loads(domain_path.read_text())["reserved"] == 1
    with database.connect() as conn:
        original = conn.execute("SELECT * FROM jobs WHERE id=%s", (seed_id,)).fetchone()
        assert original["status"] == "running" and original["result_ref"] is None
        held = conn.execute(
            "SELECT state,request_allowance,byte_allowance FROM budget_reservations WHERE id=%s",
            (transfer["reservation_id"],),
        ).fetchone()
        assert held == {"state": "held", "request_allowance": 1, "byte_allowance": (2 << 20) + 1}
        conn.execute(
            "UPDATE jobs SET lease_until=clock_timestamp()-interval '1 second' WHERE id=%s",
            (seed_id,),
        )
    deferred = invoke(web_checkpoint_binary, database, evidence, "--work-web-jobs", "1")
    (evidence / "cooldown-worker-stderr.txt").write_text(deferred.stderr)
    assert deferred.returncode == 1 and "shared host cooldown until" in deferred.stderr
    with database.connect() as conn:
        pending = conn.execute("SELECT * FROM jobs WHERE id=%s", (seed_id,)).fetchone()
        assert pending["status"] == "pending" and pending["result_ref"] is None
        assert pending["payload_ref"] == original["payload_ref"]
        assert pending["attempt_count"] == 2
        assert conn.execute("SELECT count(*) AS n FROM budget_reservations").fetchone()["n"] == 1
    assert json.loads(domain_path.read_text())["reserved"] == 1
    wait_ready(database)
    recovered = invoke(web_checkpoint_binary, database, evidence, "--work-web-jobs", "2")
    (evidence / "replacement-worker.json").write_text(recovered.stdout)
    (evidence / "replacement-worker-progress.jsonl").write_text(recovered.stderr)
    assert recovered.returncode == 0, recovered.stderr
    result = json.loads(recovered.stdout)
    assert result["completed"] == 1
    final = result["results"][0]
    assert final["checkpoint_ref"] == original["payload_ref"]
    report = read_ref(evidence, final["final_report_ref"])
    (evidence / "final-report.json").write_text(json.dumps(report, indent=2))
    assert len(report["events"]) == 1
    assert len(report["events"][0]["capture"]["domain_attempts"]) == 1
    assert report["events"][0]["capture"]["domain_attempts"][0]["ordinal"] == 2
    assert json.loads(domain_path.read_text())["reserved"] == 2
    with database.connect() as conn, pytest.raises(StaleLeaseError):
        JobQueue(conn).finish(
            UUID(seed_id), original["lease_token"], result_ref=final["final_report_ref"]
        )
    with database.connect() as conn:
        rows = conn.execute(
            """SELECT state,request_allowance,byte_allowance,requests_used,bytes_used,extensions
               FROM budget_reservations WHERE budget_id=%s ORDER BY created_at,id""",
            (budget,),
        ).fetchall()
        assert [row["state"] for row in rows] == ["held", "settled"]
        assert rows[1]["requests_used"] == 1
        usage = conn.execute(
            "SELECT requests_committed,bytes_committed FROM resource_budgets WHERE id=%s", (budget,)
        ).fetchone()
        assert usage["requests_committed"] == 2
        assert usage["bytes_committed"] == (2 << 20) + 1 + rows[1]["bytes_used"]
        job = conn.execute(
            "SELECT status,attempt_count,payload_ref,result_ref FROM jobs WHERE id=%s", (seed_id,)
        ).fetchone()
        assert job["status"] == "succeeded" and job["attempt_count"] == 3
        assert conn.execute("SELECT count(*) AS n FROM jobs").fetchone()["n"] == 1
        assert conn.execute("SELECT count(*) AS n FROM businesses").fetchone()["n"] == 0
    (evidence / "ledger-summary.json").write_text(
        json.dumps({"rows": rows, "usage": usage}, indent=2)
    )
    (evidence / "job.json").write_text(json.dumps(job, default=str, indent=2))
