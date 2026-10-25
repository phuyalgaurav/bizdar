from types import SimpleNamespace

import pytest

from bizdar.platform import health, native_model
from bizdar.platform.config import load_config
from tests.support.paths import ROOT


def test_model_readiness_holds_on_transport_errors_and_revision_mismatch(monkeypatch):
    config = load_config(ROOT / "config/runtime.toml")

    def unavailable(*args):
        raise OSError("synthetic unavailable endpoint")

    monkeypatch.setattr(health, "_json", unavailable)
    assert health.model_readiness(config) == {
        "ready": False,
        "reason": "model_unavailable",
        "inference_probed": False,
    }
    monkeypatch.setattr(
        health,
        "_json",
        lambda *args: {
            "ready": True,
            "model_id": config.model.id,
            "model_revision": "wrong",
        },
    )
    assert not health.model_readiness(config)["ready"]


@pytest.mark.parametrize("ready,managed", [(True, False), (False, True), (False, False)])
def test_recovery_reuses_ready_or_owned_services_and_only_starts_missing_one(
    tmp_path, monkeypatch, ready, managed
):
    (tmp_path / "models/k2-type-0.9b").mkdir(parents=True)
    monkeypatch.setattr(native_model, "sys", SimpleNamespace(platform="darwin"))
    monkeypatch.setattr(native_model, "model_readiness", lambda config: {"ready": ready})
    calls = []

    def service(root, config, action):
        calls.append(action)
        return {
            "managed": managed if action == "status" else True,
            "ready": False,
            "process_id": 9999 if managed else None,
        }

    monkeypatch.setattr(native_model, "native_model", service)
    result = native_model.ensure_local_model(tmp_path, object())
    assert calls == ([] if ready else ["status"] if managed else ["status", "start"])
    assert result["ready"] == ready


def test_recovery_restarts_an_owned_service_that_has_no_process(tmp_path, monkeypatch):
    (tmp_path / "models/k2-type-0.9b").mkdir(parents=True)
    monkeypatch.setattr(native_model, "sys", SimpleNamespace(platform="darwin"))
    monkeypatch.setattr(native_model, "model_readiness", lambda config: {"ready": False})
    calls = []

    def service(root, config, action):
        calls.append(action)
        return {"managed": True, "process_id": None, "ready": action == "restart"}

    monkeypatch.setattr(native_model, "native_model", service)
    assert native_model.ensure_local_model(tmp_path, object())["ready"]
    assert calls == ["status", "restart"]


def test_recovery_never_downloads_missing_weights_or_overrides_startup_ownership_hold(
    tmp_path, monkeypatch
):
    monkeypatch.setattr(native_model, "sys", SimpleNamespace(platform="darwin"))
    monkeypatch.setattr(native_model, "model_readiness", lambda config: {"ready": False})

    def held(*args):
        raise ValueError("synthetic occupied listener")

    monkeypatch.setattr(native_model, "native_model", held)
    assert native_model.ensure_local_model(tmp_path, object()) == {"ready": False}
    (tmp_path / "models/k2-type-0.9b").mkdir(parents=True)
    assert native_model.ensure_local_model(tmp_path, object())["reason"] == "model_startup_held"
