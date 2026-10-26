"""Identity capture honors the selected profile's durable domain page ceiling."""

import json
from pathlib import Path

import pytest

from bizdar.discovery import research
from tests.support.paths import ROOT


@pytest.mark.parametrize(
    "profile,stages,expected",
    [("bootstrap", "[8]", 8), ("deep", "[8, 20]", 20), ("deep", "[8, 20, 50]", 50)],
)
def test_capture_request_uses_the_selected_domain_ceiling(
    tmp_path, monkeypatch, profile, stages, expected
):
    (tmp_path / "config").mkdir()
    text = (ROOT / "config/runtime.toml").read_text()
    text = text.replace('profile = "deep"', f'profile = "{profile}"')
    text = text.replace("domain_stages = [8, 20, 50]", f"domain_stages = {stages}")
    (tmp_path / "config/runtime.toml").write_text(text)
    packets = []

    def stage(*args):
        arguments = args[5]
        path = arguments[arguments.index("--web-capture") + 1]
        packets.append(json.loads(Path(path).read_text()))
        return {"status": "exhausted"}, None, 0

    monkeypatch.setattr(research, "_stage", stage)
    result, artifact = research.capture_site(
        None,
        tmp_path,
        {"BIZDAR_RESEARCH_ARTIFACTS": str(tmp_path / "artifacts")},
        tmp_path,
        "https://example.com/",
        None,
        None,
        "https://example.com/research",
        0,
    )
    assert result["status"] == "exhausted" and artifact is None
    assert packets[0]["version"] == "web-capture-input-v2"
    assert packets[0]["max_pages"] == expected
    assert packets[0]["url"] == "https://example.com/"
