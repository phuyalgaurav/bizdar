"""Opt-in HTTP scale acceptance; synthetic SQL cohort, never discovery/model evidence."""

import hashlib
import json
import math
import os
import platform
import resource
import secrets
import socket
import subprocess
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

import httpx
import pytest
import uvicorn
from psycopg.conninfo import make_conninfo
from test_rank_publication import cohort as cohort
from test_workflow import workflow as workflow

from bizdar.api.data import WorkbenchData
from bizdar.api.server import WorkbenchSettings, create_app
from bizdar.contracts.jobs import JobEnvelope
from bizdar.platform.jobs import JobQueue
from tests.support.paths import ROOT

pytestmark = pytest.mark.integration


def seed_ten_thousand(wf):
    """Admin-only performance fixture; constraints/triggers remain enabled."""
    conn = wf["cohort"][0]
    run_id, job_id = uuid4(), uuid4()
    queue = JobQueue(conn)
    queue.enqueue(
        JobEnvelope(
            schema_version="1.0",
            job_id=job_id,
            job_type="rank_refresh",
            input_fingerprint=hashlib.sha256(str(job_id).encode()).hexdigest(),
            payload_ref="record:" + str(run_id),
            available_at=datetime.now(UTC),
        )
    )
    claim = queue.claim("performance-fixture", job_types=["rank_refresh"])
    assert claim is not None and claim.job_id == job_id
    with conn.transaction():
        conn.execute(
            "CREATE TEMP TABLE perf_candidates ON COMMIT DROP AS SELECT n,"
            "gen_random_uuid() AS business,gen_random_uuid() AS opportunity,"
            "gen_random_uuid() AS prediction,sha256(('synthetic-api-'||n)::bytea) AS digest,"
            "(ARRAY['website_repair','website_creation','local_search','digital_marketing'])"
            "[1+(n-1)%4] AS service,CASE WHEN n%2=1 THEN 'US' WHEN n%1000=0 THEN 'NP' "
            "ELSE 'GB' END AS country FROM generate_series(1,10000) n"
        )
        conn.execute(
            "INSERT INTO businesses(id,canonical_name,country) SELECT business,"
            "'Synthetic API candidate '||n,country FROM perf_candidates"
        )
        conn.execute(
            "INSERT INTO opportunities(id,business_id,service) SELECT opportunity,business,"
            "service FROM perf_candidates"
        )
        conn.execute(
            "INSERT INTO feature_snapshots(feature_hash,business_id,service,cutoff_at,payload_ref) "
            "SELECT encode(digest,'hex'),business,service,%s,'urn:sha256:'||encode(digest,'hex') "
            "FROM perf_candidates",
            (wf["snapshot"].cutoff_at,),
        )
        template = wf["cohort"][4][0].prediction.model_dump(mode="json")
        conn.execute(
            "INSERT INTO predictions(payload) SELECT %s::jsonb || jsonb_build_object("
            "'prediction_id',prediction,'business_id',business,'opportunity_id',opportunity,"
            "'service',service,'feature_hash',encode(digest,'hex')) FROM perf_candidates",
            (json.dumps(template),),
        )
        conn.execute(
            "INSERT INTO prediction_contexts SELECT prediction,1,'example.org','en','verified',"
            "clock_timestamp()+interval '7 days' FROM perf_candidates"
        )
        snapshot = wf["snapshot"].model_dump(mode="json")
        snapshot["run_id"] = str(run_id)
        conn.execute(
            "INSERT INTO ranking_runs(id,campaign_id,mode,maturity,cutoff_at,input_hash,"
            "model_revision,snapshot,job_id) SELECT %s,%s,'need','provisional',%s,%s,%s,"
            "%s::jsonb || jsonb_build_object('entries',(SELECT jsonb_agg(jsonb_build_object("
            "'business_id',business,'opportunity_id',opportunity,'prediction_id',prediction,"
            "'rank_position',n,'sort_reasons',jsonb_build_array('synthetic_storage_workload')) "
            "ORDER BY n) FROM perf_candidates)),%s",
            (
                run_id,
                wf["review"].campaign_id,
                wf["snapshot"].cutoff_at,
                wf["snapshot"].input_hash,
                wf["snapshot"].model_revision,
                json.dumps(snapshot),
                job_id,
            ),
        )
        conn.execute(
            "INSERT INTO ranking_entries SELECT %s,n,business,opportunity,prediction,"
            "jsonb_build_array('synthetic_storage_workload') FROM perf_candidates ORDER BY n",
            (run_id,),
        )
        conn.execute(
            "UPDATE ranking_runs SET status='published',published_at=clock_timestamp() WHERE id=%s",
            (run_id,),
        )
    queue.finish(job_id, claim.lease_token, result_ref="record:" + str(run_id))
    for table in (
        "businesses",
        "opportunities",
        "predictions",
        "feature_snapshots",
        "ranking_entries",
        "prediction_contexts",
    ):
        conn.execute(f"ANALYZE {table}")
    return run_id


@contextmanager
def live_server(app):
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    server = uvicorn.Server(
        uvicorn.Config(
            app, access_log=False, log_level="warning", proxy_headers=False, limit_concurrency=16
        )
    )
    thread = threading.Thread(target=lambda: server.run(sockets=[sock]), daemon=True)
    thread.start()
    try:
        deadline = time.monotonic() + 10
        while not server.started:
            assert thread.is_alive() and time.monotonic() < deadline
            time.sleep(0.01)
        yield f"http://127.0.0.1:{sock.getsockname()[1]}"
    finally:
        server.should_exit = True
        thread.join(timeout=10)
        sock.close()
        assert not thread.is_alive()


def percentiles(values):
    ordered = sorted(values)
    return {
        f"p{p}_ms": round(ordered[math.ceil(p / 100 * len(ordered)) - 1], 3) for p in (50, 95, 99)
    } | {"max_ms": round(max(values), 3), "count": len(values)}


def command(*args):
    return subprocess.check_output(args, cwd=ROOT, text=True).strip()


def test_shortlist_api_ten_thousand_candidates(workflow, tmp_path):
    destination = os.environ.get("BIZDAR_API_ACCEPTANCE_DIRECTORY")
    if not destination:
        pytest.skip(
            "set BIZDAR_API_ACCEPTANCE_DIRECTORY for declared 10000-candidate HTTP workload"
        )
    folder = Path(destination)
    folder.mkdir(parents=True, exist_ok=True)
    started = datetime.now(UTC).isoformat()
    roles = workflow["roles"]
    run_id = seed_ten_thousand(workflow)
    dsns = {
        kind: make_conninfo(
            roles.database.dsn, user=roles.names[kind], password=roles.passwords[kind]
        )
        for kind in ("reader", "operator")
    }
    token = secrets.token_hex(32)
    app = create_app(
        WorkbenchSettings(WorkbenchData(dsns["reader"], dsns["operator"], tmp_path), token)
    )
    shapes = [
        {"after": 0},
        {"after": 5000},
        {"after": 9975},
        {"after": 10000},
        {"service": "website_repair"},
        {"after": 5000, "service": "digital_marketing"},
        {"country": "NP"},
        {"country": "XX"},
    ]
    with (
        live_server(app) as origin,
        httpx.Client(
            base_url=origin,
            headers={"Authorization": "Bearer " + token},
            timeout=10,
            trust_env=False,
            limits=httpx.Limits(max_connections=8, max_keepalive_connections=8),
        ) as client,
    ):
        seen, positions, cursor = set(), [], 0
        while True:
            result = client.get(f"/api/ranks/{run_id}", params={"after": cursor, "limit": 100})
            assert result.status_code == 200
            page = result.json()
            for row in page["entries"]:
                assert row["evidence_expires_at"] is not None
                assert row["business_id"] not in seen
                seen.add(row["business_id"])
                positions.append(row["rank_position"])
            cursor = page["next_after"]
            if cursor is None:
                break
        assert positions == list(range(1, 10001)) and len(seen) == 10000

        def request(index):
            shape = shapes[index % len(shapes)]
            start = time.perf_counter()
            response = client.get(f"/api/ranks/{run_id}", params={"limit": 25, **shape})
            elapsed = (time.perf_counter() - start) * 1000
            rows = response.json().get("entries", []) if response.status_code == 200 else []
            valid = response.status_code == 200 and len(rows) <= 25
            ranks = [r["rank_position"] for r in rows]
            valid &= ranks == sorted(set(ranks)) and all(n > shape.get("after", 0) for n in ranks)
            valid &= (
                all(r["service"] == shape["service"] for r in rows) if "service" in shape else True
            )
            valid &= (
                all(r["country"] == shape["country"] for r in rows) if "country" in shape else True
            )
            expected = (
                0
                if shape.get("after") == 10000 or shape.get("country") == "XX"
                else (10 if shape.get("country") == "NP" else 25)
            )
            valid &= len(rows) == expected
            return {
                "shape": index % 8,
                "latency_ms": elapsed,
                "bytes": len(response.content),
                "status": response.status_code,
                "valid": bool(valid),
            }

        for i in range(32):
            assert request(i)["valid"]
        with ThreadPoolExecutor(max_workers=8) as pool:
            samples = list(pool.map(request, range(400)))
    failures = [s for s in samples if not s["valid"]]
    overall = percentiles([s["latency_ms"] for s in samples])
    per_shape = [
        percentiles([s["latency_ms"] for s in samples if s["shape"] == i]) for i in range(8)
    ]
    passed = not failures and all(p["p95_ms"] < 500 for p in [overall, *per_shape])
    conn = workflow["cohort"][0]
    machine = {
        "os": platform.platform(),
        "architecture": platform.machine(),
        "python": platform.python_version(),
        "cpu_count": os.cpu_count(),
    }
    if platform.system() == "Darwin":
        machine.update(
            cpu=command("sysctl", "-n", "machdep.cpu.brand_string"),
            ram_bytes=int(command("sysctl", "-n", "hw.memsize")),
        )
    report = {
        "passed": passed,
        "synthetic_sql_fixture_only": True,
        "started_at": started,
        "finished_at": datetime.now(UTC).isoformat(),
        "revision": command("git", "rev-parse", "HEAD"),
        "dirty": bool(command("git", "status", "--porcelain")),
        "workload_sha256": hashlib.sha256(
            (ROOT / "docs/evaluation/workbench-api-workload.md").read_bytes()
        ).hexdigest(),
        "test_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
        "migrations_sha256": {
            p.name: hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted((ROOT / "db/migrations").glob("*.sql"))
        },
        "machine": machine,
        "postgres": conn.execute("SHOW server_version").fetchone()["server_version"],
        "candidates": len(seen),
        "current_prediction_contexts": 10000,
        "complete_cursor_traversal": True,
        "callers": 8,
        "measured_requests": len(samples),
        "warmup_requests": 32,
        "shapes": shapes,
        "overall": overall,
        "per_shape": per_shape,
        "errors": len(failures),
        "samples": samples,
        "python_peak_rss_bytes": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
        * (1 if platform.system() == "Darwin" else 1024),
        "database_bytes": conn.execute(
            "SELECT pg_database_size(current_database()) AS n"
        ).fetchone()["n"],
        "relation_bytes": {
            table: conn.execute(
                "SELECT pg_total_relation_size(%s::regclass) AS n", (table,)
            ).fetchone()["n"]
            for table in (
                "businesses",
                "opportunities",
                "predictions",
                "feature_snapshots",
                "ranking_runs",
                "ranking_entries",
                "prediction_contexts",
            )
        },
        "host_other_work": "Not isolated; other development tasks may run concurrently.",
        "excluded_claims": [
            "automatic ingestion scale",
            "model inference",
            "evidence publication throughput",
            "commercial quality",
            "recovery",
            "complete first release",
        ],
    }
    (folder / "api-performance.json").write_text(json.dumps(report, indent=2) + "\n")
    assert passed, f"HTTP acceptance failed: {overall}, invalid responses={len(failures)}"
