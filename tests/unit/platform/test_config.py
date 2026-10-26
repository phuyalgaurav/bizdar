import tomllib

import pytest
import yaml
from pydantic import ValidationError

from bizdar.platform.config import RuntimeConfig, load_config
from tests.support.paths import ROOT


def config_data():
    return tomllib.loads((ROOT / "config/runtime.toml").read_text())


def test_selected_stack_and_profile():
    config = load_config(ROOT / "config/runtime.toml")
    assert config.model.id == "IFM/K2-Type-0.9B"
    assert config.limits.domain_stages == [8, 20, 50]
    assert config.limits.initial_concurrency == 8
    assert config.search.accounting == "conservative"


@pytest.mark.parametrize(
    "url",
    [
        "https://external.example.org",
        "http://user:password@127.0.0.1:8888",
        "file:///etc/passwd",
        "http://127.0.0.1:8888/?destination=http://external.example.org",
    ],
)
def test_fixed_private_service_endpoints(url):
    data = config_data()
    data["search"]["base_url"] = url
    with pytest.raises(ValidationError):
        RuntimeConfig.model_validate(data)


def test_substituted_model_is_not_accepted():
    data = config_data()
    data["model"]["id"] = "another-model"
    with pytest.raises(ValidationError):
        RuntimeConfig.model_validate(data)


@pytest.mark.parametrize(
    "mutate",
    [
        lambda data: data["profiles"]["deep"].update(initial_concurrency=33),
        lambda data: data["profiles"]["deep"].update(domain_stages=[20, 8, 8]),
        lambda data: data["profiles"]["deep"].update(domain_stages=[8, 30]),
        lambda data: data.update(data_directory="../outside"),
        lambda data: data["search"].update(max_engines_per_query=100),
    ],
)
def test_inconsistent_resource_limits_rejected(mutate):
    data = config_data()
    mutate(data)
    with pytest.raises(ValidationError):
        RuntimeConfig.model_validate(data)


def test_searxng_configuration_is_private_and_enables_json():
    config = yaml.safe_load((ROOT / "infra/searxng/settings.yml").read_text())
    assert "json" in config["search"]["formats"]
    assert config["server"]["bind_address"] == "127.0.0.1"
    assert config["server"]["public_instance"] is False
    assert config["outgoing"]["retries"] == 0
    assert "proxies" not in config["outgoing"]
    assert len(config["use_default_settings"]["engines"]["keep_only"]) <= 3


def test_doctor_reports_configuration_without_leaking_credentials(monkeypatch, capsys):
    import json
    import sys

    from bizdar.platform.cli import main

    monkeypatch.setattr(sys, "argv", ["bizdar", "--root", str(ROOT), "doctor"])
    monkeypatch.setenv("BIZDAR_DATABASE_URL", "postgresql://user:do-not-leak@127.0.0.1/local")
    main()
    output = capsys.readouterr().out
    assert "do-not-leak" not in output
    assert json.loads(output)["services_probed"] is False
