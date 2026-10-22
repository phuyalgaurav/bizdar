"""Run actual CLI commands through sealed backup, fresh-instance restore and hold replay."""

import hashlib
import json
import os
import shutil
import subprocess
import sys
import time
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

import pytest
from test_rank_publication import cohort as cohort
from test_recovery_snapshots import fresh_database as fresh_database
from test_recovery_snapshots import tools as tools
from test_workflow import workflow as workflow

from bizdar.contracts.api import SuppressionCommand
from bizdar.platform.database import connect
from bizdar.platform.suppressions import suppress

pytestmark = pytest.mark.integration


def test_recovery_cli_runs_the_real_sequence_and_redacts_connection_errors(
    workflow, fresh_database, tools, tmp_path
):
    tmp_path.chmod(0o700)
    key, backup, journal, receipt = [
        tmp_path / name for name in ("key", "backup.sealed", "journal.sealed", "receipt.json")
    ]
    restored = tmp_path / "restored"
    environment = {
        **os.environ,
        "BIZDAR_DATABASE_URL": workflow["roles"].database.dsn,
        "BIZDAR_RESTORE_DATABASE_URL": fresh_database,
    }

    timings = []

    def command(action, *args, success=True):
        started = time.perf_counter()
        result = subprocess.run(
            [
                str(Path(sys.executable).parent / "bizdar"),
                "recovery",
                action,
                "--key-file",
                str(key),
                *map(str, args),
            ],
            env=environment,
            capture_output=True,
            text=True,
            timeout=60,
        )
        timings.append(
            {
                "action": action,
                "seconds": time.perf_counter() - started,
                "expected_success": success,
                "returncode": result.returncode,
            }
        )
        assert (result.returncode == 0) == success, result.stderr
        assert workflow["roles"].database.dsn not in result.stdout + result.stderr
        return json.loads(result.stdout) if success else result

    assert command("init-key")["initialized"]
    created = command(
        "backup",
        "--output",
        backup,
        "--artifacts",
        tmp_path / "artifacts",
        "--pg-bin",
        tools.directory,
    )
    assert created["artifacts"] >= 6
    review = workflow["review"]
    suppress(
        workflow["cohort"][0],
        SuppressionCommand(
            schema_version="1.0",
            suppression_id=uuid4(),
            scope="business",
            target_key=str(review.business_id),
            reason="Synthetic CLI opt-out",
            effective_at=datetime.now(UTC),
        ),
        actor="synthetic_operator",
    )
    latest = command("journal", "--output", journal)
    assert command(
        "restore",
        "--input",
        backup,
        "--artifacts",
        restored,
        "--receipt",
        receipt,
        "--pg-bin",
        tools.directory,
    )["quarantined"]
    assert receipt.stat().st_mode & 0o777 == 0o600
    assert command(
        "replay",
        "--input",
        journal,
        "--artifacts",
        restored,
        "--receipt",
        receipt,
        "--expected-sha256",
        latest["journal_sha256"],
    )["replayed"]
    with connect(fresh_database) as conn:
        assert conn.execute(
            "SELECT bizdar_is_suppressed(%s) AS held", (review.business_id,)
        ).fetchone()["held"]
    environment["BIZDAR_RESTORE_DATABASE_URL"] = (
        "postgresql://private-user:DO_NOT_LEAK@127.0.0.1:1/not_running"
    )
    failure = command(
        "restore",
        "--input",
        backup,
        "--artifacts",
        tmp_path / "other",
        "--receipt",
        tmp_path / "other.json",
        "--pg-bin",
        tools.directory,
        success=False,
    )
    assert "DO_NOT_LEAK" not in failure.stderr + failure.stdout
    assert "Credentials withheld" in failure.stderr

    destination = os.environ.get("BIZDAR_RECOVERY_ACCEPTANCE_DIRECTORY")
    if destination:
        folder = Path(destination)
        folder.mkdir(mode=0o700, parents=True, exist_ok=True)
        folder.chmod(0o700)
        evidence = {}
        for path in (key, backup, journal, receipt):
            saved = folder / path.name
            shutil.copyfile(path, saved)
            saved.chmod(0o600)
            evidence[path.name] = hashlib.sha256(saved.read_bytes()).hexdigest()
        verified = json.loads(receipt.read_text())
        separate = verified["source"]["cluster"] != verified["target"]["cluster"]
        if os.environ.get("BIZDAR_RESTORE_TEST_DSN"):
            assert separate
        report = {
            "passed": True,
            "synthetic_only": True,
            "timings": timings,
            "independent_postgres_clusters": separate,
            "quarantined": True,
            "source_snapshot_at": verified["snapshot_at"],
            "snapshot_table_rows": {
                name: data["rows"] for name, data in verified["tables"].items()
            },
            "artifacts": verified["artifacts"],
            "post_backup_optout_replayed": True,
            "source_and_artifact_hashes_verified": True,
            "evidence_sha256": evidence,
            "disk_loss_recovery_proven": False,
            "full_personal_data_erasure_proven": False,
        }
        (folder / "recovery-verification.json").write_text(json.dumps(report, indent=2) + "\n")
        (folder / "recovery-verification.json").chmod(0o600)
