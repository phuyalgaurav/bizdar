"""Resumable daily orchestration over the existing acquisition/research/ledger stages."""

import hashlib
import json
import os
import secrets
import signal
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Annotated
from uuid import uuid4

import psycopg
from pydantic import Field

from bizdar.contracts.common import Record
from bizdar.discovery.delivery import deliver_current
from bizdar.discovery.intelligence import score_sites
from bizdar.discovery.pipeline import _audit, acquire, daily_budget
from bizdar.discovery.research import research
from bizdar.discovery.site_audit import audit_sites
from bizdar.platform.config import load_config
from bizdar.platform.database import connect
from bizdar.platform.parallel import memory_snapshot, parallel_plan
from bizdar.platform.resources import StoragePressure, require_storage
from bizdar.platform.services import _directory, _private_file, service_environment


class DailyOptions(Record):
    ram_gb: Annotated[int, Field(strict=True, ge=5, le=256)] = 16
    workers: Annotated[int, Field(strict=True, ge=1, le=8)] = 8
    businesses: Annotated[int, Field(strict=True, ge=1, le=50)] = 12
    batches: Annotated[int, Field(strict=True, ge=1, le=8)] = 2
    interval: Annotated[int, Field(strict=True, ge=60, le=3600)] = 300


class ControllerStopped(BaseException):
    pass


def cycle_delay(options, result, *, now=None):
    """Wake for a real shared-search deadline without turning idle work into a spin loop."""
    if result.get("state") in {"budget_held", "held"}:
        return options.interval
    if not result.get("research_pending_jobs"):
        # A full useful-work window is a scheduling boundary, not an idle period.
        if result.get("state") == "batch_limit_reached" and result.get(
            "last_researched_businesses"
        ):
            return 1
        return options.interval
    try:
        retry = datetime.fromisoformat(result["research_next_at"])
        if retry.tzinfo is None:
            return options.interval
        remaining = (retry - (now or datetime.now(UTC))).total_seconds()
    except (KeyError, ValueError, TypeError):
        return options.interval
    return min(options.interval, max(1, remaining))


def code_signature(root):
    digest = hashlib.sha256()
    files = (
        sorted((root / "src/bizdar").rglob("*.py"))
        + sorted(
            p
            for folder in ("config", "infra")
            for p in (root / folder).rglob("*")
            if p.suffix in {".json", ".toml", ".yml"}
        )
        + sorted((root / "db/migrations").glob("*.sql"))
        + sorted(
            path
            for folder in ("cmd", "internal", "contracts")
            for path in (root / folder).rglob("*.go")
            if not path.name.endswith("_test.go")
        )
        + sorted((root / "contracts").rglob("*.json"))
        + [
            root / name
            for name in ("go.mod", "go.sum", "pyproject.toml", "uv.lock")
            if (root / name).is_file()
        ]
    )
    for path in files:
        digest.update(str(path.relative_to(root)).encode() + b"\0" + path.read_bytes())
    return digest.hexdigest()


def runtime_directory(root):
    if (root / "data").is_symlink():
        raise ValueError("daily runtime data cannot be a symlink")
    (root / "data").mkdir(exist_ok=True)
    result = root / "data/runtime"
    _directory(result)
    return result


class Progress:
    """Atomic private heartbeat; readiness also requires a matching live process."""

    def __init__(self, root, runtime, instance):
        self.path = runtime_directory(runtime) / f"daily-controller-{instance}.json"
        self.lock = threading.RLock()
        self.stop = threading.Event()
        self.value = {
            "version": "daily-controller-state-v1",
            "process_id": os.getpid(),
            "instance": instance,
            "source_root": str(root),
            "runtime_root": str(runtime),
            "code_signature": code_signature(root),
            "state": "starting",
        }
        self.thread = threading.Thread(target=self._heartbeat, daemon=True)

    def update(self, **changes):
        with self.lock:
            # Cycle payloads have their own schema version. They must not
            # replace the heartbeat envelope used to verify the live process.
            if "version" in changes:
                changes["cycle_version"] = changes.pop("version")
            if changes.get("run_id") and changes["run_id"] != self.value.get("run_id"):
                self.value = {
                    k: v
                    for k, v in self.value.items()
                    if k
                    in {
                        "version",
                        "process_id",
                        "instance",
                        "source_root",
                        "runtime_root",
                        "code_signature",
                    }
                }
            self.value.update(changes, updated_at=datetime.now(UTC).isoformat())
            if self.path.exists() or self.path.is_symlink():
                _private_file(self.path)
            temporary = self.path.with_name(".daily-state-" + uuid4().hex)
            try:
                fd = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
                with os.fdopen(fd, "w") as stream:
                    json.dump(self.value, stream, sort_keys=True)
                    stream.flush()
                    os.fsync(stream.fileno())
                os.replace(temporary, self.path)
            finally:
                temporary.unlink(missing_ok=True)

    def _heartbeat(self):
        while not self.stop.wait(15):
            try:
                self.update()
            except (OSError, ValueError):
                pass

    def __enter__(self):
        self.update()
        self.thread.start()
        return self

    def __exit__(self, *args):
        self.stop.set()
        self.thread.join(timeout=20)
        self.update(state="stopped", last_state=self.value.get("state"))


def daily_count(conn):
    return conn.execute(
        "SELECT count(*) AS n FROM daily_deliveries WHERE delivery_day="
        "(clock_timestamp() AT TIME ZONE 'Asia/Kathmandu')::date "
        "AND bizdar_daily_delivery_current(id)"
    ).fetchone()["n"]


def budget_status(conn, config):
    ident = daily_budget(conn, "automatic-discovery", config.limits)
    row = conn.execute(
        "SELECT max_requests-requests_committed AS requests_remaining,"
        "max_bytes-bytes_committed AS bytes_remaining,kind_limits,kind_committed,window_end "
        "FROM resource_budgets WHERE id=%s",
        (ident,),
    ).fetchone()
    return {
        "requests_remaining": row["requests_remaining"],
        "bytes_remaining": row["bytes_remaining"],
        "kind_remaining": {
            k: max(0, v - row["kind_committed"].get(k, 0)) for k, v in row["kind_limits"].items()
        },
        "window_end": row["window_end"].isoformat(),
    }


def external_stage(conn):
    for name in (
        "bizdar.acquisition",
        "bizdar.identity_research",
        "bizdar.customer_path_audit",
        "bizdar.site_intelligence",
    ):
        if not conn.execute(
            "SELECT pg_try_advisory_lock(hashtext(%s),hashtext(current_database())) acquired",
            (name,),
        ).fetchone()["acquired"]:
            return name.removeprefix("bizdar.")
        conn.execute(
            "SELECT pg_advisory_unlock(hashtext(%s),hashtext(current_database()))", (name,)
        )
    return None


def admit_resources(runtime, config):
    require_storage(runtime, expected_bytes=64 << 20, policy=config.storage)
    if memory_snapshot()[1] < 512 << 20:
        raise StoragePressure("Daily work held for available memory")


def run_batch(root, runtime, options, *, research_size, audit_size):
    """Overlap identity I/O with retained-site auditing and serial model work.

    Divide one admitted I/O allowance between both stages; do not create two
    full-size pools. Each stage continues to own its advisory lock and DB handles.
    """
    plan = parallel_plan(options.ram_gb, options.workers)
    research_workers = max(1, plan.workers // 2)
    audit_workers = plan.workers - research_workers if research_size else plan.workers

    def identities():
        return research(
            root,
            runtime,
            businesses=research_size,
            wait=False,
            ram_gb=options.ram_gb,
            workers=research_workers,
        )

    def sites():
        audited = audit_sites(
            root,
            runtime,
            businesses=audit_size,
            ram_gb=options.ram_gb,
            workers=max(1, audit_workers),
        )
        delivered = deliver_current(root, runtime)
        intelligence = score_sites(root, runtime, businesses=2)
        return {"audit": audited, "delivery": delivered, "intelligence": intelligence}

    if research_size and plan.workers > 1:
        with ThreadPoolExecutor(max_workers=1, thread_name_prefix="bizdar-research") as pool:
            future = pool.submit(identities)
            result = sites()
            result["research"] = future.result()
    else:
        result = sites()
        if research_size:
            result["research"] = identities()
    return {
        **result,
        "parallel": {
            **plan.report(),
            "research_workers": research_workers if research_size else 0,
            "audit_workers": max(1, audit_workers),
            "stages_overlap": bool(research_size and plan.workers > 1),
        },
    }


def run_cycle(conn, root, runtime, config, options, report, *, expected_signature=None):
    """No transaction spans external I/O. Every stage retains its own fencing."""
    if not conn.execute(
        "SELECT pg_try_advisory_lock(hashtext('bizdar.daily_controller'),"
        "hashtext(current_database())) acquired"
    ).fetchone()["acquired"]:
        result = {"state": "waiting_for_controller", "qualified_today": daily_count(conn)}
        report(**result)
        return result
    run_id = uuid4()
    result = {
        "version": "daily-cycle-v1",
        "run_id": str(run_id),
        "state": "checking",
        "batches_completed": 0,
        "ram_gb": options.ram_gb,
        "worker_limit": options.workers,
    }

    def stage(state, **values):
        if expected_signature is not None and code_signature(root) != expected_signature:
            raise RuntimeError("daily source changed; restart required")
        result.update(state=state, **values)
        report(**result)
        _audit(
            conn,
            run_id,
            "discovery.daily_cycle_progress",
            result,
            reason="Bounded daily orchestration; existing stages retain authority",
        )

    try:
        _audit(conn, run_id, "discovery.daily_cycle_started", result)
        stage("publishing_ready_evidence")
        delivered = deliver_current(root, runtime)
        result["new_deliveries"] = delivered["new_deliveries"]
        result["qualified_today"] = daily_count(conn)
        if active := external_stage(conn):
            result.update(state="waiting_for_existing_work", waiting_for=active)
        else:
            admit_resources(runtime, config)
            result["parallel"] = parallel_plan(options.ram_gb, options.workers).report()
            # Retained evidence must keep progressing even while discovery waits
            # on slow upstream catalogs or the shared search cooldown.
            stage("scoring_sites")
            result["intelligence"] = score_sites(root, runtime, businesses=2)
            sources = conn.execute(
                "SELECT (SELECT count(*) FROM businesses) AS n,"
                "(SELECT max(captured_at) FROM source_releases) AS captured_at,"
                "EXISTS(SELECT 1 FROM jobs WHERE job_type='catalog_search' "
                "AND (status IN ('pending','running') OR (status='succeeded' AND NOT EXISTS "
                "(SELECT 1 FROM audit_events a WHERE a.action='discovery.catalog_preview_enqueued' "
                "AND a.entity_id=jobs.id AND a.payload->>'source_policy_sha256'=%s)))) "
                "AS catalog_pending",
                (
                    hashlib.sha256(
                        (root / "config/discovery/source-policy.v1.json").read_bytes()
                    ).hexdigest(),
                ),
            ).fetchone()
            budget = budget_status(conn, config)
            if (
                not sources["n"]
                or sources["captured_at"] is None
                or sources["captured_at"] < datetime.now(UTC) - timedelta(days=1)
                or sources["catalog_pending"]
            ):
                if (
                    budget["kind_remaining"].get("catalog", 0) == 0
                    or budget["requests_remaining"] < 2
                    or budget["bytes_remaining"] < 16 << 20
                ):
                    result["acquisition_held"] = {"reason": "source_allowance", "budget": budget}
                else:
                    stage("acquiring_sources")
                    try:
                        acquire(root, runtime, pages=24, previews=2, jobs=8)
                    except (OSError, ValueError, RuntimeError, psycopg.DatabaseError) as error:
                        # A catalog outage cannot prevent affordable retained-site
                        # audits, identity research or model/ranking work.
                        result["acquisition_held"] = {"error_type": type(error).__name__}
            if result["state"] != "budget_held":
                for number in range(options.batches + 1):
                    budget = budget_status(conn, config)
                    if (
                        budget["bytes_remaining"] < (2 << 20) + 1
                        or budget["requests_remaining"] < 1
                        or budget["kind_remaining"].get("html", 0) < 1
                    ):
                        result.update(state="budget_held", budget=budget)
                        break
                    size = (
                        0
                        if number == options.batches
                        else min(
                            options.businesses,
                            budget["kind_remaining"].get("html", 0),
                            budget["requests_remaining"],
                            budget["bytes_remaining"] // ((2 << 20) + 1),
                        )
                    )
                    if not size and number != options.batches:
                        result.update(state="budget_held", budget=budget)
                        break
                    admit_resources(runtime, config)
                    stage(
                        "researching_and_auditing" if size else "auditing_sites", batch=number + 1
                    )
                    batch = run_batch(
                        root,
                        runtime,
                        options,
                        research_size=size,
                        audit_size=min(50, max(1, budget["kind_remaining"]["html"] // 20)),
                    )
                    audited = batch["audit"]
                    result["last_audited_sites"] = audited["processed"]
                    result["new_deliveries"] += batch["delivery"]["new_deliveries"]
                    result["qualified_today"] = daily_count(conn)
                    result["intelligence"] = batch["intelligence"]
                    result["parallel"] = batch["parallel"]
                    if not size:
                        result["state"] = (
                            "budget_held" if audited.get("budget_held") else "batch_limit_reached"
                        )
                        break
                    researched = batch["research"]
                    result["batches_completed"] += 1
                    result["last_researched_businesses"] = researched["processed"]
                    result["research_budget_held"] = researched.get("budget_held", False)
                    result["research_pending_jobs"] = researched.get("pending_jobs", 0)
                    result["research_next_at"] = researched.get("next_work_at") or researched.get(
                        "next_search_at"
                    )
                    if audited.get("budget_held") or result["research_budget_held"]:
                        result.update(state="budget_held", budget=budget_status(conn, config))
                        break
                    if (
                        not researched["processed"]
                        and not researched["enqueued"]
                        and not researched.get("superseded_jobs")
                        and not researched.get("budget_held")
                        and not researched.get("pending_jobs")
                        and not researched.get("deferred_searches")
                    ):
                        result["state"] = "waiting_for_research_inputs"
                        break
        result["qualified_today"] = daily_count(conn)
        report(**result)
        _audit(conn, run_id, "discovery.daily_cycle_finished", result)
        return result
    except (OSError, ValueError, RuntimeError, psycopg.DatabaseError) as error:
        result.update(state="held", error_type=type(error).__name__)
        report(**result)
        try:
            _audit(conn, run_id, "discovery.daily_cycle_finished", result)
        except psycopg.DatabaseError:
            pass
        return result
    finally:
        if not conn.closed:
            conn.execute(
                "SELECT pg_advisory_unlock(hashtext('bizdar.daily_controller'),"
                "hashtext(current_database()))"
            )


def run_daily(root: Path, runtime: Path, options: DailyOptions, *, watch=False):
    root, runtime = root.resolve(), runtime.resolve()
    config = load_config(root / "config/runtime.toml")
    environment = service_environment(runtime)
    instance = os.environ.get("BIZDAR_DAILY_INSTANCE") or secrets.token_hex(32)
    if (
        not isinstance(instance, str)
        or len(instance) != 64
        or any(c not in "0123456789abcdef" for c in instance)
    ):
        raise ValueError("invalid daily instance")

    def stop(signum, frame):
        raise ControllerStopped()

    old = {s: signal.signal(s, stop) for s in (signal.SIGTERM, signal.SIGINT)}
    result = {"state": "starting"}
    try:
        with Progress(root, runtime, instance) as progress:
            frozen = progress.value["code_signature"]
            while True:
                if code_signature(root) != frozen:
                    progress.update(state="code_changed_restart_required")
                    raise RuntimeError("daily source changed; restart required")
                try:
                    with connect(environment["BIZDAR_DATABASE_URL"]) as conn:
                        result = run_cycle(
                            conn,
                            root,
                            runtime,
                            config,
                            options,
                            progress.update,
                            expected_signature=frozen,
                        )
                except (OSError, ValueError, RuntimeError, psycopg.DatabaseError) as error:
                    result = {"state": "held", "error_type": type(error).__name__}
                    progress.update(**result)
                if not watch:
                    return result
                if code_signature(root) != frozen:
                    raise RuntimeError("daily source changed; restart required")
                delay = cycle_delay(options, result)
                progress.update(
                    next_check_at=(datetime.now(UTC) + timedelta(seconds=delay)).isoformat()
                )
                deadline = time.monotonic() + delay
                while time.monotonic() < deadline:
                    time.sleep(min(15, max(0, deadline - time.monotonic())))
    except ControllerStopped:
        return {"state": "stopped"}
    finally:
        for signum, handler in old.items():
            signal.signal(signum, handler)
