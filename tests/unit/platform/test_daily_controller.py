import json

import pytest

from bizdar.discovery.daily import DailyOptions, Progress, code_signature


@pytest.mark.parametrize(
    "options", [{"businesses": True}, {"businesses": 51}, {"batches": 0}, {"interval": 59}]
)
def test_daily_options_bound_work_without_coercion(options):
    with pytest.raises(ValueError):
        DailyOptions(**options)


def test_progress_is_private_per_instance_and_resets_previous_cycle(tmp_path):
    source, runtime = tmp_path / "source", tmp_path / "runtime"
    source.mkdir()
    runtime.mkdir()
    first = Progress(source, runtime, "a" * 64)
    second = Progress(source, runtime, "b" * 64)
    with first:
        first.update(
            run_id="first",
            version="daily-cycle-v1",
            state="held",
            error_type="OSError",
            budget={"held": 1},
        )
        reported = json.loads(first.path.read_text())
        assert reported["version"] == "daily-controller-state-v1"
        assert reported["cycle_version"] == "daily-cycle-v1"
        second.update(state="checking")
        first.update(run_id="second", state="checking")
        value = json.loads(first.path.read_text())
        assert value["run_id"] == "second"
        assert "error_type" not in value and "budget" not in value
        assert first.path != second.path
        assert first.path.stat().st_mode & 0o777 == 0o600
        assert json.loads(second.path.read_text())["instance"] == "b" * 64
    assert json.loads(first.path.read_text())["state"] == "stopped"
    assert not list(first.path.parent.glob(".daily-state-*"))


def test_progress_refuses_a_symlink_receipt(tmp_path):
    progress = Progress(tmp_path, tmp_path, "a" * 64)
    other = tmp_path / "other"
    other.write_text("untouched")
    progress.path.symlink_to(other)
    with pytest.raises((ValueError, OSError)):
        progress.update(state="checking")
    assert other.read_text() == "untouched"


def test_signature_changes_with_executable_inputs_and_excludes_private_runtime(tmp_path):
    for folder in ("src/bizdar", "config", "infra", "db/migrations", "cmd", "contracts", "data"):
        (tmp_path / folder).mkdir(parents=True)
    path = tmp_path / "src/bizdar/worker.py"
    path.write_text("first")
    original = code_signature(tmp_path)
    (tmp_path / "data/secret").write_text("private")
    assert code_signature(tmp_path) == original
    for changed in (
        path,
        tmp_path / "config/runtime.toml",
        tmp_path / "infra/compose.yml",
        tmp_path / "db/migrations/0021.sql",
        tmp_path / "cmd/main.go",
        tmp_path / "contracts/record.json",
        tmp_path / "uv.lock",
    ):
        before = code_signature(tmp_path)
        changed.write_text("changed")
        assert code_signature(tmp_path) != before
