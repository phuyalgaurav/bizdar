"""Commission the existing catalog → policy → ingestion path without dataset inputs.

Identity research and qualification remain separate stages. Imported registry rows
are never counted as delivered leads. Domain ingestion currently needs the local
administrator; the web API never receives that credential.
"""

import hashlib
import io
import json
import os
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path
from uuid import UUID, uuid4, uuid5

from psycopg.types.json import Jsonb

from bizdar.discovery.preview import canonical
from bizdar.ingest.worker import enqueue_run, processing_recipe, register_mission, run_once
from bizdar.platform.artifacts import ArtifactStore
from bizdar.platform.config import load_config
from bizdar.platform.database import connect
from bizdar.platform.resources import StoragePressure
from bizdar.platform.services import service_environment

NAMESPACE = UUID("7946169a-5ca8-4fbc-830b-3814a6f7a7f9")


def daily_budget(conn, scope: str, limits, *, at: datetime | None = None) -> UUID:
    """Reuse committed allowance on restarts, including uncertain transfers."""
    at = at or datetime.now(UTC)
    if at.tzinfo is None:
        raise ValueError("budget date must be timezone aware")
    start = at.astimezone(UTC).replace(hour=0, minute=0, second=0, microsecond=0)
    from datetime import timedelta

    conn.execute(
        "INSERT INTO resource_budgets(scope_key,window_start,window_end,"
        "max_requests,max_bytes,kind_limits) "
        "VALUES (%s,%s,%s,%s,%s,%s) ON CONFLICT(scope_key,window_start) DO NOTHING",
        (
            scope,
            start,
            start + timedelta(days=1),
            limits.requests_per_day,
            limits.bytes_per_day,
            Jsonb(
                {
                    "search": limits.search_calls_per_day,
                    "html": limits.html_per_day,
                    "catalog": limits.catalog_per_day,
                }
            ),
        ),
    )
    budget = conn.execute(
        "SELECT id FROM resource_budgets WHERE scope_key=%s AND window_start=%s", (scope, start)
    ).fetchone()["id"]
    # Upgrading an already-active legacy window tightens an unbounded sublimit.
    # Later calls preserve the first assigned ceilings and all committed usage.
    conn.execute(
        "UPDATE resource_budgets SET kind_limits=%s WHERE id=%s AND kind_limits='{}'::jsonb",
        (
            Jsonb(
                {
                    "search": limits.search_calls_per_day,
                    "html": limits.html_per_day,
                    "catalog": limits.catalog_per_day,
                }
            ),
            budget,
        ),
    )
    return budget


def _audit(conn, run_id, action, payload, *, reason="Automatic catalog acquisition cycle"):
    conn.execute(
        "INSERT INTO audit_events(actor,action,entity_id,payload,payload_sha256,reason) "
        "VALUES ('local_discovery',%s,%s,%s,"
        "encode(sha256(convert_to((%s::jsonb)::text,'UTF8')),'hex'),%s)",
        (action, run_id, Jsonb(payload), Jsonb(payload), reason),
    )


def crawler_binary(root: Path) -> Path:
    # Building is local and explicit; cache by all Go source/module inputs.
    paths = (
        sorted(
            p
            for folder in ("cmd", "internal", "contracts")
            for p in (root / folder).rglob("*.go")
            if not p.name.endswith("_test.go")
        )
        + sorted((root / "contracts").rglob("*.json"))
        + [root / "go.mod", root / "go.sum"]
    )
    digest = hashlib.sha256()
    for path in paths:
        digest.update(str(path.relative_to(root)).encode() + b"\0" + path.read_bytes())
    directory = root / "dist" / "crawler" / digest.hexdigest()[:20]
    binary = directory / "bizdar-crawl"
    if not binary.exists():
        directory.mkdir(parents=True, exist_ok=True)
        temporary = directory / (".build-" + uuid4().hex)
        try:
            subprocess.run(
                ["go", "build", "-trimpath", "-o", str(temporary), "./cmd/bizdar-crawl"],
                cwd=root,
                capture_output=True,
                check=True,
                timeout=120,
            )
            os.replace(temporary, binary)
        finally:
            temporary.unlink(missing_ok=True)
    return binary


def _stage(binary, root, environment, folder, name, arguments):
    print(f"Discovery: {name}", file=sys.stderr, flush=True)
    result = subprocess.run(
        [str(binary), *arguments], cwd=root, env=environment, capture_output=True, timeout=420
    )
    if len(result.stdout) > 32 << 20:
        raise ValueError("acquisition report exceeds bound")
    try:
        report = json.loads(result.stdout)
    except (ValueError, UnicodeError):
        # Subprocess diagnostics can contain database credentials. Do not echo them.
        raise RuntimeError(f"{name} did not return an acquisition report") from None
    path = folder / f"{name}.json"
    path.write_bytes(canonical(report))
    path.chmod(0o600)
    # A partial public-source outage must not discard healthy captures.
    return report, path, result.returncode


def acquire(root: Path, runtime_root: Path, *, pages=24, previews=8, jobs=8):
    if not 1 <= pages <= 100 or not 1 <= previews <= 20 or not 1 <= jobs <= 100:
        raise ValueError("acquisition limits out of bounds")
    root, runtime_root = root.resolve(), runtime_root.resolve()
    config = load_config(root / "config/runtime.toml")
    environment = {
        **os.environ,
        **service_environment(runtime_root),
        "BIZDAR_STORAGE_MIN_FREE_BYTES": str(config.storage.min_free_bytes),
        "BIZDAR_STORAGE_MIN_FREE_RATIO": str(config.storage.min_free_ratio),
        "BIZDAR_EGRESS_STATE_DIR": str(runtime_root / config.data_directory / "egress"),
    }
    from bizdar.platform.resources import StoragePolicy

    policy = StoragePolicy(config.storage.min_free_bytes, config.storage.min_free_ratio)
    artifacts = runtime_root / config.data_directory / "artifacts"
    run_id, started = uuid4(), datetime.now(UTC)
    folder = runtime_root / config.data_directory / "discovery" / str(run_id)
    # One session owns commissioning; disconnect/crash releases the lock. No
    # database transaction is held open across network or parsing work.
    with (
        connect(environment["BIZDAR_DATABASE_URL"]) as conn,
        ArtifactStore(artifacts, storage_policy=policy) as store,
    ):
        if not conn.execute(
            "SELECT pg_try_advisory_lock(hashtext('bizdar.acquisition'),"
            "hashtext(current_database())) AS acquired"
        ).fetchone()["acquired"]:
            raise RuntimeError("an acquisition cycle is already active")
        store.check_capacity(max_bytes=64 << 20)
        mission_bytes = (root / "config/discovery/mission.v1.json").read_bytes()
        mission_id = uuid5(NAMESPACE, hashlib.sha256(mission_bytes).hexdigest())
        register_mission(conn, mission_id, mission_bytes)
        budget_id = daily_budget(conn, "automatic-discovery", config.limits)
        folder.mkdir(parents=True, mode=0o700)
        report = {
            "version": "automatic-acquisition-v1",
            "run_id": str(run_id),
            "started_at": started.isoformat(),
            "mission_id": str(mission_id),
            "budget_id": str(budget_id),
            "daily_target": 3,
            "qualified_businesses": 0,
            "state": "acquiring",
            "pipeline_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
            "ingestion_recipe_sha256": hashlib.sha256(processing_recipe()).hexdigest(),
            "config_snapshot_ref": store.put(
                io.BytesIO((root / "config/runtime.toml").read_bytes()), max_bytes=1 << 20
            ).ref,
        }
        _audit(conn, run_id, "discovery.acquisition_started", report)
        before = conn.execute("SELECT count(*) AS n FROM businesses").fetchone()["n"]
        try:
            binary = crawler_binary(root)
            report["crawler_sha256"] = hashlib.sha256(binary.read_bytes()).hexdigest()
            common = ["--artifacts", str(artifacts), "--budget-id", str(budget_id)]
            catalog, catalog_path, catalog_exit = _stage(
                binary,
                root,
                environment,
                folder,
                "catalog",
                [*common, "--mission-id", str(mission_id), "--pages", str(pages)],
            )
            preview, _, preview_exit = _stage(
                binary,
                root,
                environment,
                folder,
                "previews",
                [
                    *common,
                    "--preview-catalog-run",
                    str(catalog_path),
                    "--preview-limit",
                    str(previews),
                ],
            )
            ids = enqueue_run(
                conn,
                store,
                canonical(preview),
                (root / "config/discovery/source-policy.v1.json").read_bytes(),
                mission_config=mission_bytes,
            )
            print(f"Discovery: {len(ids)} ingestion jobs admitted", file=sys.stderr, flush=True)
            completed, failed = 0, 0
            for _ in range(jobs):
                try:
                    outcome = run_once(
                        environment["BIZDAR_DATABASE_URL"],
                        artifacts,
                        (root / "config/discovery/source-policy.v1.json").read_bytes(),
                        storage_policy=policy,
                    )
                except (ValueError, OSError):
                    failed += 1
                    continue
                if outcome is None:
                    break
                completed += 1
            report.update(
                state="identity_research_pending",
                catalog_probes=len(catalog.get("events", [])),
                catalog_failures=sum(bool(e.get("error")) for e in catalog.get("events", [])),
                catalog_exit=catalog_exit,
                preview_exit=preview_exit,
                captured_distributions=sum(
                    r.get("status") == "captured" for r in preview.get("results", [])
                ),
                ingestion_jobs=len(ids),
                completed_ingestion_jobs=completed,
                failed_ingestion_calls=failed,
                new_business_records=conn.execute(
                    "SELECT count(*) AS n FROM businesses"
                ).fetchone()["n"]
                - before,
            )
        except Exception as error:
            report.update(
                state="held" if isinstance(error, StoragePressure) else "failed",
                failure_type=type(error).__name__,
            )
            raise
        finally:
            report["finished_at"] = datetime.now(UTC).isoformat()
            body = canonical(report)
            (folder / "result.json").write_bytes(body)
            (folder / "result.json").chmod(0o600)
            try:
                saved = store.put(io.BytesIO(body), max_bytes=64 << 10)
                reference = saved.ref
            except OSError:
                reference = None
            _audit(
                conn, run_id, "discovery.acquisition_finished", {**report, "result_ref": reference}
            )
    return report
