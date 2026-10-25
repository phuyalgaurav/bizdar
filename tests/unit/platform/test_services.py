import json
import os
import stat
import subprocess
from unittest.mock import Mock

import pytest
import yaml

from bizdar.platform.services import initialize_services, run_services, service_environment
from tests.support.paths import ROOT


@pytest.fixture(params=["infra", "config"])
def checkout(tmp_path, request):
    # Existing private runtime checkouts keep their original config layout.
    directory = tmp_path / request.param / "searxng"
    directory.mkdir(parents=True)
    (directory / "settings.yml").write_bytes((ROOT / "infra/searxng/settings.yml").read_bytes())
    return tmp_path


def test_init_is_private_replay_safe_and_never_prints_secrets(checkout):
    first = initialize_services(checkout)
    env = service_environment(checkout)
    assert initialize_services(checkout) == first
    assert service_environment(checkout) == env
    runtime = checkout / "data/runtime"
    for name in (
        "postgres-password",
        "search-secret",
        "workbench-token",
        "runtime.env",
        "searxng/settings.yml",
        "worker-password",
        "reader-password",
        "runtime-worker.env",
        "runtime-reader.env",
        "operator-password",
        "runtime-operator.env",
    ):
        assert stat.S_IMODE((runtime / name).stat().st_mode) == 0o600
    settings = yaml.safe_load((runtime / "searxng/settings.yml").read_text())
    assert settings["server"]["secret_key"] == (runtime / "search-secret").read_text()
    assert settings["server"]["public_instance"] is False
    assert settings["server"]["bind_address"] == "0.0.0.0"
    assert settings["valkey"]["url"] == "valkey://valkey:6379/0"
    assert (runtime / "postgres-password").read_text() not in json.dumps(first)
    for kind in ("worker", "reader", "operator"):
        value = service_environment(checkout, role=kind)["BIZDAR_DATABASE_URL"]
        assert f"_{kind}:" in value
        assert (runtime / f"{kind}-password").read_text() in value


def test_init_rejects_placeholder_and_changed_settings(checkout):
    initialize_services(checkout)
    settings = checkout / "data/runtime/searxng/settings.yml"
    settings.write_text("changed")
    with pytest.raises(ValueError, match="settings changed"):
        initialize_services(checkout)
    (checkout / "data/runtime/postgres-password").write_text("REPLACE_WITH_SECRET")
    with pytest.raises(ValueError, match="random bytes"):
        initialize_services(checkout)


def test_init_refuses_symlinks_and_insecure_files(checkout, tmp_path):
    initialize_services(checkout)
    secret = checkout / "data/runtime/search-secret"
    secret.chmod(0o644)
    with pytest.raises(ValueError, match="private files"):
        initialize_services(checkout)
    secret.unlink()
    secret.symlink_to(tmp_path / "elsewhere")
    with pytest.raises(OSError):
        initialize_services(checkout)


def test_environment_cannot_inject_shell_or_connection_parameters(checkout):
    initialize_services(checkout)
    (checkout / "data/runtime/runtime.env").write_text(
        "BIZDAR_DATABASE_URL=postgresql://evil.example/db\nEXTRA=command\n"
    )
    with pytest.raises(ValueError, match="invalid generated"):
        service_environment(checkout)


def test_lifecycle_is_scoped_retains_volumes_and_redacts_failures(checkout, monkeypatch):
    runner = Mock(return_value=subprocess.CompletedProcess([], 0, "", ""))
    monkeypatch.setattr(subprocess, "run", runner)
    run_services(checkout, "up")
    command = runner.call_args.args[0]
    expected = "infra" if (checkout / "infra").is_dir() else "config"
    assert command[command.index("-f") + 1] == str(checkout / expected / "compose.yml")
    project = command[command.index("--project-name") + 1]
    assert project.startswith("bizdar-")
    assert command[command.index("--env-file") + 1] == os.devnull
    assert "--wait" in command
    run_services(checkout, "stop")
    assert runner.call_args.args[0][-3:] == ["stop", "--timeout", "20"]
    assert "down" not in runner.call_args.args[0]
    runner.return_value = subprocess.CompletedProcess(
        [], 0, '{"Service":"postgres","State":"running","Labels":"PRIVATE"}\n', ""
    )
    status = run_services(checkout, "status")
    assert status["containers"][0]["Service"] == "postgres"
    assert "PRIVATE" not in json.dumps(status)
    runner.return_value = subprocess.CompletedProcess([], 1, "PASSWORD_SECRET", "secret DSN")
    with pytest.raises(RuntimeError) as exc:
        run_services(checkout, "status")
    assert "SECRET" not in str(exc.value) and "DSN" not in str(exc.value)


def test_compose_private_ports_pinned_images_and_postgres_18_data_layout():
    config = yaml.safe_load((ROOT / "infra/compose.yml").read_text())
    for name, service in config["services"].items():
        if name == "searxng":
            assert service["build"] == "./searxng"
            assert (
                "FROM docker.io/searxng/searxng@sha256:"
                in (ROOT / "infra/searxng/Dockerfile").read_text()
            )
        else:
            assert "@sha256:" in service["image"]
        assert service["restart"] == "no"
        assert "mem_limit" in service
        for port in service.get("ports", []):
            assert port.startswith("127.0.0.1:")
        if name == "valkey":
            assert "ports" not in service
    postgres = config["services"]["postgres"]
    assert postgres["volumes"] == ["postgres-data:/var/lib/postgresql"]
    assert "POSTGRES_PASSWORD" not in postgres["environment"]


def test_workbench_token_is_preserved_and_placeholder_is_rejected(checkout):
    initialize_services(checkout)
    token = checkout / "data/runtime/workbench-token"
    initial = token.read_text()
    assert len(initial) == 64
    initialize_services(checkout)
    assert token.read_text() == initial
    token.write_text("REPLACE_WITH_SECRET")
    with pytest.raises(ValueError, match="random bytes"):
        initialize_services(checkout)
