"""Opt-in real ENOSPC on an owned 64 MiB macOS disk image, never the host volume."""

import errno
import io
import json
import os
import shutil
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path

import pytest
from psycopg.conninfo import make_conninfo
from test_rank_publication import cohort as cohort
from test_rank_publication import queued

from bizdar.platform.artifacts import ArtifactStore
from bizdar.platform.jobs import JobQueue, StaleLeaseError
from bizdar.platform.ranks import publish_rank
from bizdar.platform.resources import StoragePolicy, StoragePressure, require_storage

pytestmark = pytest.mark.integration


def test_real_artifact_volume_exhaustion_preserves_committed_records(
    cohort, runtime_roles, tmp_path
):
    destination = os.environ.get("BIZDAR_DISK_ACCEPTANCE_DIRECTORY")
    if not destination or sys.platform != "darwin" or not shutil.which("hdiutil"):
        pytest.skip(
            "set BIZDAR_DISK_ACCEPTANCE_DIRECTORY on macOS for the private disk-image drill"
        )
    folder = Path(destination).resolve()
    folder.mkdir(parents=True, mode=0o700, exist_ok=False)
    image, mount = folder / "pressure.dmg", folder / "volume"
    mount.mkdir(mode=0o700)

    def disk(*args):
        return subprocess.run(
            ["hdiutil", *map(str, args)], capture_output=True, text=True, check=True, timeout=60
        )

    disk("create", "-size", "64m", "-fs", "HFS+", "-volname", "BizdarPressureTest", image)
    attached = False
    try:
        disk("attach", "-nobrowse", "-mountpoint", mount, image)
        attached = True
        conn, _, _, _, _ = cohort
        first, claim = queued(cohort)
        publish_rank(conn, claim, cohort[1])
        second, pending = queued(cohort)
        JobQueue(conn).fail(
            pending.job_id,
            pending.lease_token,
            kind="synthetic_storage_pressure",
            retryable=True,
            available_at=datetime.now(UTC),
        )
        original_rows = conn.execute("SELECT count(*) AS n FROM ranking_entries").fetchone()["n"]
        shutil.copytree(tmp_path / "artifacts", mount / "artifacts")
        protected = b"synthetic committed evidence survives ENOSPC"
        with ArtifactStore(mount / "artifacts", storage_policy=StoragePolicy(0, 0)) as store:
            artifact = store.put(io.BytesIO(protected), max_bytes=1024)
        with pytest.raises(StoragePressure):
            require_storage(mount)  # The real default 10 GiB/20% floor holds new work.
        filler = mount / "filler"
        block = os.urandom(65536)

        def fill_volume():
            written = 0
            with filler.open("wb", buffering=0) as stream:
                while written <= 80 * 1024**2:
                    try:
                        written += stream.write(block)
                    except OSError as error:
                        assert error.errno == errno.ENOSPC
                        return written
                pytest.fail("private image did not reach ENOSPC within its declared bound")

        written = fill_volume()
        with ArtifactStore(mount / "artifacts", storage_policy=StoragePolicy(0, 0)) as store:
            with pytest.raises(StoragePressure):
                store.put(io.BytesIO(block), max_bytes=2 * 1024**2)
        filler.unlink()

        class ConcurrentPressure:
            def __init__(self):
                self.source = io.BytesIO(os.urandom(2 * 1024**2))
                self.filled = False

            def read(self, size):
                if not self.filled:
                    # Space disappears after successful admission, before writes.
                    fill_volume()
                    self.filled = True
                return self.source.read(size)

        with ArtifactStore(mount / "artifacts", storage_policy=StoragePolicy(0, 0)) as store:
            with pytest.raises(OSError) as failure:
                store.put(ConcurrentPressure(), max_bytes=2 * 1024**2)
            assert failure.value.errno == errno.ENOSPC
            assert store.read(artifact.sha256, max_bytes=1024) == protected
        assert not list((mount / "artifacts").glob(".incoming-*"))
        assert (
            conn.execute("SELECT count(*) AS n FROM ranking_entries").fetchone()["n"]
            == original_rows
        )
        assert (
            conn.execute("SELECT status FROM ranking_runs WHERE id=%s", (first.run_id,)).fetchone()[
                "status"
            ]
            == "published"
        )
        filler.unlink()
        disk("detach", mount)
        attached = False
        disk("attach", "-nobrowse", "-mountpoint", mount, image)
        attached = True
        worker_dsn = make_conninfo(
            runtime_roles.database.dsn,
            user=runtime_roles.names["worker"],
            password=runtime_roles.passwords["worker"],
        )
        script = """
import json,os,sys
from pathlib import Path
from bizdar.platform.artifacts import ArtifactStore
from bizdar.platform.database import connect
from bizdar.platform.jobs import JobQueue
from bizdar.platform.ranks import publish_rank
from bizdar.platform.resources import StoragePolicy
with (connect(os.environ['BIZDAR_PRESSURE_WORKER_DSN']) as conn,
      ArtifactStore(Path(sys.argv[1]),storage_policy=StoragePolicy(0,0)) as store):
    assert store.read(sys.argv[2],max_bytes=1024)==b'synthetic committed evidence survives ENOSPC'
    job=JobQueue(conn).claim('restarted-pressure-worker',job_types=['rank_refresh'])
    assert job is not None
    result=publish_rank(conn,job,store)
    print(json.dumps({'run_id':str(result),'new_process':True,'restricted_worker':True}))
"""
        result = subprocess.run(
            [sys.executable, "-c", script, str(mount / "artifacts"), artifact.sha256],
            env={**os.environ, "BIZDAR_PRESSURE_WORKER_DSN": worker_dsn},
            capture_output=True,
            text=True,
            check=False,
            timeout=20,
        )
        if result.returncode:
            details = result.stderr.replace(worker_dsn, "[REDACTED]").replace(
                runtime_roles.passwords["worker"], "[REDACTED]"
            )
            (folder / "worker-error.txt").write_text(details)
            pytest.fail("restarted worker failed; see private worker-error.txt")
        continued = json.loads(result.stdout)
        assert continued["run_id"] == str(second.run_id)
        with pytest.raises(StaleLeaseError):
            publish_rank(conn, pending, cohort[1])
        report = {
            "passed": True,
            "synthetic_only": True,
            "image_mib": 64,
            "filler_bytes_before_enospc": written,
            "real_enospc": True,
            "partial_artifacts_published": 0,
            "original_rank_entries_retained": original_rows,
            "protected_artifact_verified_after_remount": True,
            "restricted_worker_continued_in_new_process": continued["new_process"],
            "stale_claim_rejected": True,
            "postgres_volume_exhaustion_tested": False,
            "host_disk_filled": False,
        }
        (folder / "disk-verification.json").write_text(json.dumps(report, indent=2) + "\n")
    finally:
        if attached:
            disk("detach", mount)
