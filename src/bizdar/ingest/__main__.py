"""Enqueue auto-acquired distribution snapshots or run a shared-queue ingestion worker."""

import argparse
import json
import os
import sys
from pathlib import Path

import psycopg

from bizdar.discovery.__main__ import _read
from bizdar.ingest.worker import enqueue_run, run_once
from bizdar.platform.artifacts import ArtifactStore
from bizdar.platform.database import connect
from bizdar.platform.jobs import JobQueue, StaleLeaseError


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    enqueue = commands.add_parser(
        "enqueue", help="enqueue immutable ingestion inputs from an acquired preview run"
    )
    enqueue.add_argument("--preview-run", type=Path, required=True)
    enqueue.add_argument("--mission", type=Path, default=Path("config/discovery/mission.v1.json"))
    worker = commands.add_parser("work", help="claim and finish a bounded number of ingestion jobs")
    worker.add_argument("--jobs", type=int, default=4)
    worker.add_argument("--worker-id", default="acquisition-ingest")
    for sub in (enqueue, worker):
        sub.add_argument(
            "--source-policy", type=Path, default=Path("config/discovery/source-policy.v1.json")
        )
        sub.add_argument("--artifacts", type=Path, default=Path("data/acquisition/artifacts"))
    args = parser.parse_args()
    dsn = os.environ.get("BIZDAR_DATABASE_URL")
    if not dsn:
        parser.error("BIZDAR_DATABASE_URL must identify A's separate migrated development database")
    if args.command == "work" and not 1 <= args.jobs <= 100:
        parser.error("jobs must be between 1 and 100")
    try:
        policy = _read(args.source_policy, 1 << 20)
        if args.command == "enqueue":
            with connect(dsn) as conn, ArtifactStore(args.artifacts) as store:
                ids = enqueue_run(
                    conn,
                    store,
                    _read(args.preview_run, 32 << 20),
                    policy,
                    mission_config=_read(args.mission, 1 << 20),
                )
            result = {"version": "ingestion-enqueue-result-v1", "job_ids": [str(i) for i in ids]}
        else:
            with connect(dsn) as conn:
                reaped = JobQueue(conn).reap_expired()
            results = []
            for _ in range(args.jobs):
                outcome = run_once(dsn, args.artifacts, policy, worker_id=args.worker_id)
                if outcome is None:
                    break
                results.append(outcome)
            result = {
                "version": "ingestion-worker-run-v1",
                "completed": len(results),
                "expired_jobs_reaped": reaped,
                "results": results,
            }
    except (ValueError, OSError, psycopg.DatabaseError, StaleLeaseError) as error:
        # Connection diagnostics can contain credentials/DSN parts. Keep errors
        # generic for database failures; the SQLSTATE is safe and actionable.
        message = (
            "database operation failed (SQLSTATE " + str(error.sqlstate) + ")"
            if isinstance(error, psycopg.DatabaseError)
            else str(error)
        )
        print("Acquisition ingestion failed: " + message, file=sys.stderr)
        return 1
    json.dump(result, sys.stdout, ensure_ascii=False, allow_nan=False, indent=2)
    print()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
