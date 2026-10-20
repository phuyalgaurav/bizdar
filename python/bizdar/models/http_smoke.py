"""Eight synthetic mixed requests against a temporary real loopback K2 server."""

import argparse
import hashlib
import importlib.metadata
import json
import math
import os
import platform
import signal
import socket
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from pathlib import Path
from uuid import UUID

from bizdar.contracts.intelligence import SchemaDecisionRequest
from bizdar.evidence.packets import content_hash
from bizdar.models.client import LocalDecisionClient
from bizdar.models.decisions import MODEL_REVISION, DecisionRequest


def run_smoke(root: Path, *, device: str = "auto") -> dict:
    import httpx
    import psutil

    root = root.resolve()
    cases_path = root / "tests/fixtures/intelligence/typed-decision-smoke.json"
    cases = json.loads(cases_path.read_text())
    if len(cases) != 4 or any(case.get("synthetic") is not True for case in cases):
        raise ValueError("HTTP smoke requires exactly four explicitly synthetic fixture cases")
    with socket.socket() as selection:
        selection.bind(("127.0.0.1", 0))
        port = selection.getsockname()[1]
    origin = f"http://127.0.0.1:{port}"
    schema = SchemaDecisionRequest.model_validate(
        {
            "schema_version": "1.0",
            "request_id": str(UUID(int=1)),
            "source_schema_hash": "a" * 64,
            "language": "en",
            "columns": [
                {
                    "source_column": "homepage",
                    "declared_type": "string",
                    "description": "Official business website URL",
                    "sample_values": ["https://example.org"],
                    "candidate_fields": ["website", "unknown"],
                },
                {
                    "source_column": "business_count",
                    "declared_type": "integer",
                    "description": "Count of firms per city; aggregate statistics",
                    "sample_values": ["100", "250"],
                    "candidate_fields": ["external_id", "name", "unknown"],
                },
            ],
        }
    )

    def invoke(index):
        client, start = LocalDecisionClient(origin), time.perf_counter()
        if index < 4:
            case = cases[index]
            response = client.decide(DecisionRequest.model_validate(case["request"]))
            if any(
                response.answers[key].selected != value for key, value in case["expected"].items()
            ):
                raise ValueError("synthetic typed decision differs from expected choice")
            result = {
                "kind": "typed",
                "case_id": case["id"],
                "result": response.model_dump(mode="json"),
            }
        else:
            response = client.decide_schema(
                schema.model_copy(update={"request_id": UUID(int=index)})
            )
            if response.outcome != "supported" or [
                field.selected_field for field in response.fields
            ] != ["website", "unknown"]:
                raise ValueError("synthetic schema result differs from expected mappings")
            result = {"kind": "schema", "result": response.model_dump(mode="json")}
        result["http_elapsed_ms"] = (time.perf_counter() - start) * 1000
        return result

    peak_rss, peak_queued, forced_kill = 0, {"schema": 0, "service": 0}, False
    with tempfile.TemporaryDirectory(prefix="bizdar-k2-http-") as scratch:
        log_path = Path(scratch) / "server.log"
        with log_path.open("wb") as diagnostics:
            process = subprocess.Popen(
                [
                    sys.executable,
                    "-m",
                    "bizdar.models.cli",
                    "--root",
                    str(root),
                    "serve",
                    "--device",
                    device,
                    "--port",
                    str(port),
                ],
                cwd=root,
                env=os.environ.copy(),
                stdout=diagnostics,
                stderr=diagnostics,
            )
            monitored = psutil.Process(process.pid)
            start = time.monotonic()
            try:
                with httpx.Client(
                    timeout=2, trust_env=False, follow_redirects=False
                ) as health_client:
                    while time.monotonic() - start < 45:
                        if process.poll() is not None:
                            raise RuntimeError("temporary K2 server exited before readiness")
                        peak_rss = max(peak_rss, monitored.memory_info().rss)
                        try:
                            initial = health_client.get(origin + "/health").json()
                            if (
                                initial.get("ready")
                                and initial.get("model_revision") == MODEL_REVISION
                            ):
                                break
                        except (httpx.HTTPError, ValueError):
                            pass
                        time.sleep(0.1)
                    else:
                        raise RuntimeError(
                            "temporary K2 server did not become ready within 45 seconds"
                        )
                    startup_seconds = time.monotonic() - start
                    with ThreadPoolExecutor(max_workers=8) as pool:
                        futures = [pool.submit(invoke, i) for i in range(8)]
                        while not all(future.done() for future in futures):
                            peak_rss = max(peak_rss, monitored.memory_info().rss)
                            health = health_client.get(origin + "/health")
                            health.raise_for_status()
                            queue = health.json()["inference_queue"]["queued"]
                            peak_queued = {
                                key: max(peak_queued[key], queue[key]) for key in peak_queued
                            }
                            time.sleep(0.02)
                        results = [future.result() for future in futures]
                    final = health_client.get(origin + "/health").json()
                    if final["inference_queue"]["completed"] != 12:
                        raise ValueError(
                            "expected twelve model calls across eight mixed HTTP requests"
                        )
            finally:
                if process.poll() is None:
                    process.send_signal(signal.SIGTERM)
                    try:
                        process.wait(timeout=10)
                    except subprocess.TimeoutExpired:
                        forced_kill = True
                        process.kill()
                        process.wait(timeout=5)
        shutdown_complete = "Application shutdown complete" in log_path.read_text(errors="replace")
        if forced_kill or not shutdown_complete:
            raise RuntimeError("temporary K2 server did not complete graceful application shutdown")
    latencies = sorted(item["http_elapsed_ms"] for item in results)
    source_files = [
        "scheduler.py",
        "server.py",
        "schema.py",
        "client.py",
        "cli.py",
        "http_smoke.py",
    ]
    return {
        "report_version": "k2-mixed-http-smoke-v1",
        "recorded_at": datetime.now(UTC).isoformat(),
        "source_commit": subprocess.check_output(
            ["git", "rev-parse", "HEAD"], cwd=root, text=True
        ).strip(),
        "source_dirty": bool(
            subprocess.check_output(["git", "status", "--porcelain"], cwd=root, text=True).strip()
        ),
        "fixture_sha256": hashlib.sha256(cases_path.read_bytes()).hexdigest(),
        "schema_request_hash": content_hash(schema.model_dump(mode="json")),
        "source_sha256": {
            f"python/bizdar/models/{name}": hashlib.sha256(
                (root / "python/bizdar/models" / name).read_bytes()
            ).hexdigest()
            for name in source_files
        },
        "packages": {
            name: importlib.metadata.version(name)
            for name in ("torch", "transformers", "fastapi", "uvicorn", "httpx")
        },
        "hardware": {
            "machine": platform.machine(),
            "system": platform.system(),
            "ram_bytes": psutil.virtual_memory().total,
        },
        "requests": 8,
        "concurrent_callers": 8,
        "completed_model_calls": 12,
        "startup_seconds": startup_seconds,
        "initial_health": initial,
        "final_health": final,
        "sampled_process_rss_max_bytes": peak_rss,
        "observed_peak_queue_depth": peak_queued,
        "http_latency_ms": {
            "sample_count": 8,
            "p50": (latencies[3] + latencies[4]) / 2,
            "p95": latencies[math.ceil(0.95 * 8) - 1],
        },
        "shutdown": {
            "exit_code": process.returncode,
            "application_shutdown_complete": shutdown_complete,
            "forced_kill": forced_kill,
        },
        "results": results,
        "limitations": {
            "synthetic_only": True,
            "domain_accuracy_validated": False,
            "laya_superiority_validated": False,
            "commercial_lift_validated": False,
            "production_load_validated": False,
            "sampled_rss_is_not_exact_peak_or_hard_limit": True,
        },
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path.cwd())
    parser.add_argument("--device", choices=["auto", "cpu", "mps", "cuda"], default="auto")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    report = run_smoke(args.root, device=args.device)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, indent=2, allow_nan=False) + "\n")
    print(
        json.dumps(
            {
                "report": str(args.output),
                "requests": report["requests"],
                "shutdown": report["shutdown"],
            }
        )
    )


if __name__ == "__main__":
    main()
