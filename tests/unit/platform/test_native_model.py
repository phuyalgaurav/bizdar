import os
import plistlib
import shutil
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from bizdar.platform import native_model as native
from bizdar.platform.config import load_config
from tests.support.paths import ROOT


@pytest.fixture
def supervised(tmp_path, monkeypatch):
    (tmp_path / "config").mkdir()
    shutil.copy(ROOT / "config/runtime.toml", tmp_path / "config/runtime.toml")
    config = load_config(tmp_path / "config/runtime.toml")
    state = {"loaded": None, "calls": [], "verified": 0, "health_pid": 9999999}
    monkeypatch.setattr(
        native, "sys", SimpleNamespace(platform="darwin", executable=sys.executable)
    )
    monkeypatch.setattr(native.importlib.util, "find_spec", lambda _: object())
    monkeypatch.setattr(native.socket, "socket", MagicMock())

    def verified(*args):
        state["verified"] += 1

    monkeypatch.setattr(native, "verify_model", verified)

    def launch(*args, **kwargs):
        state["calls"].append(args)
        if args[0] == "bootstrap":
            state["path"] = Path(args[2])
            state["loaded"] = f"\tpath = {args[2]}\n\tstate = running\n\tpid = 9999999\n"
        if args[0] == "bootout":
            state["loaded"] = None
        return state["loaded"]

    monkeypatch.setattr(native, "_launch", launch)

    def health(*args):
        definition = plistlib.loads(state["path"].read_bytes())
        return {
            "ready": True,
            "process_id": state["health_pid"],
            "runtime_instance": definition["EnvironmentVariables"]["BIZDAR_NATIVE_INSTANCE"],
            "model_id": config.model.id,
            "model_revision": config.model.revision,
        }

    monkeypatch.setattr(native, "_json", health)
    return tmp_path, config, state


def test_native_lifecycle_is_offline_private_owned_and_idempotent(supervised):
    root, config, state = supervised
    assert native.native_model(root, config, "status")["state"] == "stopped"
    result = native.native_model(root, config, "start", device="mps")
    assert result["ready"] is True and result["process_id"] == 9999999
    definition = plistlib.loads(state["path"].read_bytes())
    assert definition["KeepAlive"] == {"SuccessfulExit": False}
    assert definition["ThrottleInterval"] == 10
    assert definition["EnvironmentVariables"]["HF_HUB_OFFLINE"] == "1"
    assert definition["EnvironmentVariables"]["TRANSFORMERS_OFFLINE"] == "1"
    assert definition["StandardErrorPath"] == os.devnull
    assert state["path"].stat().st_mode & 0o777 == 0o600
    assert native.native_model(root, config, "start", device="mps")["ready"] is True
    assert state["verified"] == 1
    assert sum(call[0] == "bootstrap" for call in state["calls"]) == 1
    native.native_model(root, config, "restart")
    assert any(call[0] == "kickstart" and call[1] == "-k" for call in state["calls"])
    assert native.native_model(root, config, "stop")["managed"] is False
    assert native.native_model(root, config, "stop")["state"] == "stopped"


def test_native_rejects_configuration_change_and_unrelated_loaded_service(supervised):
    root, config, state = supervised
    native.native_model(root, config, "start", device="mps")
    with pytest.raises(ValueError, match="stop the current model"):
        native.native_model(root, config, "start", device="cpu")
    state["loaded"] = "\tpath = /unrelated/service.plist\n\tpid = 9999999\n"
    for action in ("stop", "restart", "status"):
        with pytest.raises(ValueError, match="differently scoped"):
            native.native_model(root, config, action)
    assert not any(call[0] in {"bootout", "kickstart"} for call in state["calls"])


def test_native_readiness_requires_matching_pid_instance_and_pin(supervised, monkeypatch):
    root, config, state = supervised
    native.native_model(root, config, "start")
    state["health_pid"] = 1111111
    assert native.native_model(root, config, "status")["ready"] is False
    original = native._json

    def wrong_instance(*args):
        return {**original(*args), "process_id": 9999999, "runtime_instance": "wrong"}

    monkeypatch.setattr(native, "_json", wrong_instance)
    assert native.native_model(root, config, "status")["ready"] is False


def test_native_refuses_changed_private_supervision_before_any_signal(supervised):
    root, config, state = supervised
    native.native_model(root, config, "start")
    definition = plistlib.loads(state["path"].read_bytes())
    definition["EnvironmentVariables"]["HF_HUB_OFFLINE"] = "0"
    state["path"].write_bytes(plistlib.dumps(definition))
    with pytest.raises(ValueError, match="supervision differs"):
        native.native_model(root, config, "stop")
    assert not any(call[0] == "bootout" for call in state["calls"])


def test_native_missing_weights_or_occupied_port_does_not_bootstrap(supervised, monkeypatch):
    root, config, state = supervised

    def missing(*args):
        raise ValueError("missing pinned weights")

    monkeypatch.setattr(native, "verify_model", missing)
    with pytest.raises(ValueError, match="missing pinned"):
        native.native_model(root, config, "start")
    monkeypatch.setattr(native, "verify_model", lambda *args: None)
    native.socket.socket.return_value.__enter__.return_value.bind.side_effect = OSError("occupied")
    with pytest.raises(ValueError, match="port is already in use"):
        native.native_model(root, config, "start")
    assert not any(call[0] == "bootstrap" for call in state["calls"])
