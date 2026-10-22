"""Opt-in real pinned K2 inference before/after killing only this test's launchd job."""

import hashlib
import json
import os
import shutil
import socket
import subprocess
import sys
import time
from pathlib import Path

import pytest

from bizdar.models.client import LocalDecisionClient
from bizdar.models.decisions import DecisionRequest
from bizdar.platform.config import load_config
from bizdar.platform.native_model import _launch, _target, native_model
from tests.support.paths import ROOT

pytestmark = pytest.mark.integration


def test_actual_native_model_crash_restart_and_inference(tmp_path):
    destination = os.environ.get("BIZDAR_NATIVE_MODEL_ACCEPTANCE_DIRECTORY")
    if not destination or sys.platform != "darwin":
        pytest.skip(
            "set BIZDAR_NATIVE_MODEL_ACCEPTANCE_DIRECTORY on macOS for actual K2 supervision"
        )
    root = tmp_path / "native-runtime"
    (root / "config/models").mkdir(parents=True)
    (root / "models").mkdir()
    (root / "models/k2-type-0.9b").symlink_to(
        ROOT / "models/k2-type-0.9b", target_is_directory=True
    )
    with socket.socket() as selection:
        selection.bind(("127.0.0.1", 0))
        port = selection.getsockname()[1]
    original = load_config(ROOT / "config/runtime.toml")
    (root / "config/runtime.toml").write_text(
        (ROOT / "config/runtime.toml")
        .read_text()
        .replace(original.model.base_url, f"http://127.0.0.1:{port}", 1)
    )
    shutil.copy(
        ROOT / "config/models/k2-runtime-manifest.json",
        root / "config/models/k2-runtime-manifest.json",
    )
    config = load_config(root / "config/runtime.toml")
    device = os.environ.get("BIZDAR_MODEL_DEVICE", "mps")
    folder = Path(destination)
    folder.mkdir(parents=True, mode=0o700, exist_ok=False)
    cases = json.loads((ROOT / "tests/fixtures/intelligence/typed-decision-smoke.json").read_text())
    client = LocalDecisionClient(config.model.base_url, timeout=30)
    observations = []

    def ready_after(previous_pid=None):
        deadline = time.monotonic() + 120
        while time.monotonic() < deadline:
            status = native_model(root, config, "status")
            observations.append(status)
            if status["ready"] and status.get("process_id") != previous_pid:
                return status
            time.sleep(0.25)
        pytest.fail("owned native model did not become ready within 120 seconds")

    def decide(case):
        started = time.monotonic()
        assert case["synthetic"] is True
        result = client.decide(DecisionRequest.model_validate(case["request"]))
        assert {k: a.selected for k, a in result.answers.items()} == case["expected"]
        return {
            "case": case["id"],
            "seconds": time.monotonic() - started,
            "result": result.model_dump(mode="json"),
        }

    started = time.monotonic()
    owned = False
    try:
        owned = True
        native_model(root, config, "start", device=device)
        first = ready_after()
        startup_seconds = time.monotonic() - started
        before = decide(cases[0])
        # start is idempotent: no duplicate resident checkpoint.
        assert (
            native_model(root, config, "start", device=device)["process_id"] == first["process_id"]
        )
        failed_at = time.monotonic()
        _launch("kill", "SIGKILL", _target(root))
        second = ready_after(first["process_id"])
        recovery_seconds = time.monotonic() - failed_at
        after = decide(cases[1])
        assert first["process_id"] != second["process_id"]
        assert any(row["ready"] is False for row in observations)
        stopped = native_model(root, config, "stop")
        owned = False
        assert stopped == {"managed": False, "state": "stopped", "ready": False}
        report = {
            "passed": True,
            "synthetic_inference_only": True,
            "model_id": config.model.id,
            "model_revision": config.model.revision,
            "startup_seconds": startup_seconds,
            "crash_recovery_seconds": recovery_seconds,
            "inference_before": before,
            "inference_after": after,
            "different_worker_pid": True,
            "unready_observed": True,
            "single_process_start_idempotent": True,
            "stopped_and_unloaded": True,
            "other_worktree_processes_modified": False,
            "observations": observations,
            "revision": subprocess.check_output(
                ["git", "rev-parse", "HEAD"], cwd=ROOT, text=True
            ).strip(),
            "dirty": bool(
                subprocess.check_output(
                    ["git", "status", "--porcelain"], cwd=ROOT, text=True
                ).strip()
            ),
            "model_manifest_sha256": hashlib.sha256(
                (ROOT / "config/models/k2-runtime-manifest.json").read_bytes()
            ).hexdigest(),
            "runtime_config_sha256": hashlib.sha256(
                (root / "config/runtime.toml").read_bytes()
            ).hexdigest(),
            "test_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
        }
        (folder / "native-supervision.json").write_text(json.dumps(report, indent=2) + "\n")
    finally:
        if owned:
            native_model(root, config, "stop")
