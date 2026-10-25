import json
import os
import plistlib
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

import psutil
import pytest

from bizdar.discovery.daily import DailyOptions, code_signature
from bizdar.platform import daily_service as native


@pytest.fixture
def service(tmp_path, monkeypatch):
    root, runtime = tmp_path / "source", tmp_path / "runtime"
    root.mkdir()
    runtime.mkdir()
    state = {"loaded": None, "calls": [], "pid": 9999999}
    monkeypatch.setattr(
        native, "autostart_path", lambda *args: tmp_path / "LaunchAgents/research.plist"
    )
    monkeypatch.setattr(
        native, "sys", SimpleNamespace(platform="darwin", executable=sys.executable)
    )
    monkeypatch.setattr(native.importlib.util, "find_spec", lambda _: object())
    monkeypatch.setattr(native.shutil, "which", lambda *args, **kwargs: "/usr/local/bin/go")

    def launch(*args, **kwargs):
        state["calls"].append(args)
        if args[0] == "bootstrap":
            state["path"] = Path(args[2])
            state["loaded"] = f"\tpath = {args[2]}\n\tpid = {state['pid']}\n"
        elif args[0] == "bootout":
            state["loaded"] = None
        return state["loaded"]

    monkeypatch.setattr(native, "_launch", launch)
    process = SimpleNamespace(
        is_running=lambda: True,
        cmdline=lambda: plistlib.loads(state["path"].read_bytes())["ProgramArguments"],
        cwd=lambda: str(root),
        wait=lambda **kwargs: None,
    )
    monkeypatch.setattr(psutil, "Process", lambda _: process)

    def receipt(**changes):
        definition = plistlib.loads(state["path"].read_bytes())
        instance = definition["EnvironmentVariables"]["BIZDAR_DAILY_INSTANCE"]
        path = runtime / "data/runtime" / f"daily-controller-{instance}.json"
        value = {
            "version": "daily-controller-state-v1",
            "process_id": state["pid"],
            "source_root": str(root),
            "runtime_root": str(runtime),
            "instance": instance,
            "updated_at": datetime.now(UTC).isoformat(),
            "code_signature": code_signature(root),
            "state": "daily_target_filled",
            **changes,
        }
        path.write_text(json.dumps(value))
        path.chmod(0o600)
        return path

    return root, runtime, state, process, receipt


def test_owned_lifecycle_is_idempotent_and_does_not_claim_ready_before_receipt(service):
    root, runtime, state, _, receipt = service
    assert native.daily_service(root, runtime, "status")["state"] == "stopped"
    assert not native.daily_service(root, runtime, "start")["running"]
    assert state["path"].stat().st_mode & 0o777 == 0o600
    definition = plistlib.loads(state["path"].read_bytes())
    assert definition["KeepAlive"] is True and definition["StandardErrorPath"] == os.devnull
    assert state["path"] == native.autostart_path(root, runtime)
    assert state["path"].exists()
    assert not any("DATABASE" in k for k in definition["EnvironmentVariables"])
    receipt()
    assert native.daily_service(root, runtime, "start")["running"]
    assert sum(c[0] == "bootstrap" for c in state["calls"]) == 1
    native.daily_service(root, runtime, "restart")
    assert any(c[:2] == ("kickstart", "-k") for c in state["calls"])
    assert native.daily_service(root, runtime, "stop")["managed"] is False
    assert not native.autostart_path(root, runtime).exists()
    assert native.daily_service(root, runtime, "stop")["state"] == "stopped"


@pytest.mark.parametrize(
    "changes",
    [
        {"process_id": 1},
        {"instance": "f" * 64},
        {"source_root": "/other"},
        {"updated_at": (datetime.now(UTC) - timedelta(minutes=2)).isoformat()},
        {"updated_at": datetime.now().isoformat()},
        {"updated_at": 0},
        {"state": "stopped"},
        {"code_signature": "old"},
    ],
)
def test_readiness_requires_current_matching_live_process_and_heartbeat(service, changes):
    root, runtime, _, _, receipt = service
    native.daily_service(root, runtime, "start")
    receipt(**changes)
    assert native.daily_service(root, runtime, "status")["running"] is False


def test_malformed_receipt_or_different_process_cannot_become_active(service):
    root, runtime, _, process, receipt = service
    native.daily_service(root, runtime, "start")
    path = receipt()
    path.write_text("[]")
    assert not native.daily_service(root, runtime, "status")["running"]
    receipt()
    process.cmdline = lambda: []
    assert native.daily_service(root, runtime, "status")["state"] == "process_identity_unverified"


def test_changed_options_or_unowned_definition_cannot_be_signalled(service):
    root, runtime, state, _, _ = service
    native.daily_service(root, runtime, "start")
    with pytest.raises(ValueError, match="stop the daily service"):
        native.daily_service(root, runtime, "start", DailyOptions(businesses=20))
    value = plistlib.loads(state["path"].read_bytes())
    value["KeepAlive"] = False
    state["path"].write_bytes(plistlib.dumps(value))
    for action in ("stop", "restart", "status"):
        with pytest.raises(ValueError, match="differs"):
            native.daily_service(root, runtime, action)
    assert not any(c[0] in {"bootout", "kickstart"} for c in state["calls"])


def test_start_reuses_owned_startup_definition_after_login_session_ends(service):
    root, runtime, state, _, receipt = service
    native.daily_service(root, runtime, "start")
    before = state["path"].read_bytes()
    receipt()
    state["loaded"] = None
    native.daily_service(root, runtime, "start")
    assert state["path"].read_bytes() == before
    assert native.daily_service(root, runtime, "status")["starts_at_login"]


def test_stop_refuses_to_delete_an_unowned_startup_definition(service):
    root, runtime, state, _, _ = service
    native.daily_service(root, runtime, "start")
    path = state["path"]
    value = plistlib.loads(path.read_bytes())
    value["WorkingDirectory"] = "/unrelated"
    path.write_bytes(plistlib.dumps(value))
    with pytest.raises(ValueError, match="differs"):
        native.daily_service(root, runtime, "stop")
    assert path.exists()


def test_ram_and_thread_limits_persist_across_login_and_restart(service):
    root, runtime, state, _, receipt = service
    options = DailyOptions(ram_gb=16, workers=3)
    native.daily_service(root, runtime, "start", options)
    definition = plistlib.loads(state["path"].read_bytes())
    assert definition["ProgramArguments"][-5:] == ["--ram-gb", "16", "--workers", "3", "--watch"]
    receipt(ram_gb=16, worker_limit=3, parallel={"workers": 2})
    assert native.daily_service(root, runtime, "status")["ram_gb"] == 16
    native.daily_service(root, runtime, "restart")
    assert plistlib.loads(state["path"].read_bytes()) == definition


def test_previous_owned_service_definition_can_still_be_stopped(service):
    root, runtime, state, _, _ = service
    definition, _ = native._definition(root, runtime, DailyOptions(), "a" * 64, legacy=True)
    path = native.autostart_path(root, runtime)
    path.parent.mkdir()
    path.write_bytes(plistlib.dumps(definition))
    path.chmod(0o600)
    state["path"] = path
    state["loaded"] = f"path = {path}\npid = {state['pid']}\n"
    assert native.daily_service(root, runtime, "stop")["state"] == "stopped"
