"""Missing transport reports are unavailable evidence, never leaked diagnostics."""

import subprocess

import pytest

from bizdar.discovery.pipeline import AcquisitionReportUnavailable, _stage


@pytest.mark.parametrize("body", [b"", b"PRIVATE_DIAGNOSTIC", b"null", b"[]", b'"text"'])
def test_unusable_capture_report_has_a_scoped_sanitized_error(tmp_path, monkeypatch, body):
    monkeypatch.setattr(
        subprocess,
        "run",
        lambda *args, **kwargs: subprocess.CompletedProcess(
            args[0], 1, body, b"PRIVATE_DIAGNOSTIC with credentials"
        ),
    )
    with pytest.raises(
        AcquisitionReportUnavailable, match="web-0 did not return an acquisition report"
    ) as caught:
        _stage(tmp_path / "crawler", tmp_path, {}, tmp_path, "web-0", [])
    assert "PRIVATE_DIAGNOSTIC" not in str(caught.value)
    assert not (tmp_path / "web-0.json").exists()


def test_structured_unsuccessful_report_is_preserved_for_normal_admission(tmp_path, monkeypatch):
    monkeypatch.setattr(
        subprocess,
        "run",
        lambda *args, **kwargs: subprocess.CompletedProcess(
            args[0], 1, b'{"status":"blocked"}', b"PRIVATE_DIAGNOSTIC"
        ),
    )
    report, path, code = _stage(tmp_path / "crawler", tmp_path, {}, tmp_path, "web-0", [])
    assert report == {"status": "blocked"} and code == 1
    assert path.is_file()
