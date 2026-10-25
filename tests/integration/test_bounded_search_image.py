"""Actual pinned-image transfer limits; every upstream response is a local fixture."""

import json
import os
import re
import subprocess

import pytest
import yaml

from tests.support.paths import ROOT

pytestmark = pytest.mark.integration


def test_pinned_search_image_aborts_oversize_and_reports_partial_engines(tmp_path):
    image = os.environ.get("BIZDAR_BOUNDED_SEARCH_IMAGE")
    if not image:
        pytest.skip("set BIZDAR_BOUNDED_SEARCH_IMAGE to the built candidate image")
    if not re.fullmatch(r"bizdar-searxng:[A-Za-z0-9_.-]+", image):
        raise ValueError("expected a locally built Bizdar search image")
    settings = yaml.safe_load((ROOT / "infra/searxng/settings.yml").read_text())
    settings["server"]["secret_key"] = "bounded-fixture-only-not-a-production-secret"
    settings["valkey"] = {"url": False}
    path = tmp_path / "search.yml"
    path.write_text(yaml.safe_dump(settings))
    path.chmod(0o600)
    result = subprocess.run(
        [
            "docker",
            "run",
            "--rm",
            "--pull=never",
            "--network",
            "none",
            "--user",
            "0",
            "--entrypoint",
            "/usr/local/searxng/.venv/bin/python",
            "-e",
            "PYTHONPATH=/usr/local/searxng",
            "-e",
            "SEARXNG_SETTINGS_PATH=/settings.yml",
            "-v",
            f"{path}:/settings.yml:ro",
            "-v",
            f"{ROOT / 'tests/helpers/bounded_search_image.py'}:/probe.py:ro",
            image,
            "/probe.py",
        ],
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    assert result.returncode == 0, (result.stdout + result.stderr)[-5000:]
    receipt = next(
        json.loads(line) for line in reversed(result.stdout.splitlines()) if line.startswith("{")
    )
    assert receipt["complete_route_validated"]
    assert receipt["oversized_engine_reported_unresponsive"]
    assert set(receipt["oversize_cases"]) == {"declared", "chunked", "gzip", "headers"}
    assert all(case["rejected"] for case in receipt["oversize_cases"].values())
    assert receipt["redirects_followed"] == receipt["external_provider_calls"] == 0
    assert not receipt["hidden_retry_dispatched"]
    assert not receipt["second_engine_request_dispatched"]
