"""Owned launchd supervision for the daily pipeline; no credentials in its definition."""

import fcntl
import hashlib
import importlib.util
import os
import plistlib
import re
import secrets
import shutil
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path

from bizdar.discovery.daily import DailyOptions, code_signature, runtime_directory
from bizdar.discovery.preview import canonical, strict_json
from bizdar.platform.services import _private_file

PATH = "/opt/homebrew/bin:/usr/local/go/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin"


def label(root, runtime):
    return (
        "com.bizdar."
        + hashlib.sha256(canonical([str(root.resolve()), str(runtime.resolve())])).hexdigest()[:12]
        + ".daily"
    )


def _launch(*args, missing_ok=False):
    try:
        result = subprocess.run(
            ["/bin/launchctl", *args],
            capture_output=True,
            text=True,
            timeout=5 if args[0] == "print" else 30,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        raise RuntimeError("daily service operation is unavailable or timed out") from None
    if result.returncode:
        if missing_ok and result.returncode == 113 and "Could not find service" in result.stderr:
            return None
        raise RuntimeError("daily service operation failed; inspect its private runtime")
    if len(result.stdout) > 65536:
        raise RuntimeError("daily service status exceeds its limit")
    return result.stdout


def _definition(root, runtime, options, instance):
    args = [
        sys.executable,
        "-c",
        "from bizdar.platform.cli import main; main()",
        "--root",
        str(root),
        "daily",
        "run",
        "--runtime-root",
        str(runtime),
        "--businesses",
        str(options.businesses),
        "--batches",
        str(options.batches),
        "--interval",
        str(options.interval),
        "--watch",
    ]
    definition = {
        "Label": label(root, runtime),
        "ProgramArguments": args,
        "WorkingDirectory": str(root),
        "RunAtLoad": True,
        "KeepAlive": True,
        "ThrottleInterval": 30,
        "ExitTimeOut": 20,
        "ProcessType": "Background",
        "Umask": 0o077,
        "StandardOutPath": os.devnull,
        "StandardErrorPath": os.devnull,
        "EnvironmentVariables": {
            "PATH": PATH,
            "PYTHONNOUSERSITE": "1",
            "PYTHONUNBUFFERED": "1",
            "BIZDAR_DAILY_INSTANCE": instance,
        },
    }
    without_instance = {
        **definition,
        "EnvironmentVariables": {**definition["EnvironmentVariables"], "BIZDAR_DAILY_INSTANCE": ""},
    }
    name = "daily-" + hashlib.sha256(plistlib.dumps(without_instance)).hexdigest()[:16] + ".plist"
    return definition, runtime / "data/runtime" / name


def _owned(root, runtime, text):
    match = re.search(r"^\s*path = (.+)$", text, re.M)
    if not match:
        raise ValueError("loaded daily service has no managed definition")
    path = Path(match[1])
    if path.parent != runtime / "data/runtime" or not re.fullmatch(
        r"daily-[a-f0-9]{16}\.plist", path.name
    ):
        raise ValueError("refusing to manage an unrelated daily service")
    definition = plistlib.loads(_private_file(path).encode())
    if not isinstance(definition, dict):
        raise ValueError("invalid daily service definition")
    args = definition.get("ProgramArguments", [])
    environment = definition.get("EnvironmentVariables", {})
    instance = environment.get("BIZDAR_DAILY_INSTANCE", "") if isinstance(environment, dict) else ""
    if (
        not isinstance(args, list)
        or len(args) != 16
        or not all(isinstance(value, str) for value in args)
        or not isinstance(instance, str)
        or not re.fullmatch(r"[a-f0-9]{64}", instance)
    ):
        raise ValueError("invalid daily service definition")
    options = DailyOptions(businesses=int(args[10]), batches=int(args[12]), interval=int(args[14]))
    expected, expected_path = _definition(root, runtime, options, instance)
    if definition != expected or path != expected_path:
        raise ValueError("daily service definition differs from its managed scope")
    return definition, path


def _status(root, runtime, text):
    if text is None:
        return {"available": True, "managed": False, "running": False, "state": "stopped"}
    import psutil

    definition, _ = _owned(root, runtime, text)
    match = re.search(r"^\s*pid = (\d+)$", text, re.M)
    instance = definition["EnvironmentVariables"]["BIZDAR_DAILY_INSTANCE"]
    exit_code = re.search(r"^\s*last exit code = (.+)$", text, re.M)
    last_exit = exit_code[1] if exit_code and exit_code[1] != "(never exited)" else None
    result = {
        "available": True,
        "managed": True,
        "running": False,
        "state": "restart_pending" if last_exit is not None else "starting",
        "last_exit_code": last_exit,
    }
    if not match:
        return result
    pid = int(match[1])
    result["process_id"] = pid
    try:
        process = psutil.Process(pid)
        arguments = process.cmdline()
        if (
            not process.is_running()
            or not arguments
            or arguments[1:] != definition["ProgramArguments"][1:]
            or Path(arguments[0]).resolve() != Path(definition["ProgramArguments"][0]).resolve()
            or Path(process.cwd()).resolve() != root
        ):
            return {**result, "state": "process_identity_unverified"}
        receipt = strict_json(
            _private_file(runtime / "data/runtime" / f"daily-controller-{instance}.json")
        )
        if not isinstance(receipt, dict):
            return {**result, "state": "heartbeat_unverified"}
        age = (datetime.now(UTC) - datetime.fromisoformat(receipt["updated_at"])).total_seconds()
        if (
            receipt.get("version") != "daily-controller-state-v1"
            or receipt.get("process_id") != pid
            or receipt.get("instance") != instance
            or receipt.get("source_root") != str(root)
            or receipt.get("runtime_root") != str(runtime)
            or not -5 <= age <= 45
        ):
            return {**result, "state": "heartbeat_unverified"}
        if receipt.get("code_signature") != code_signature(root):
            return {**result, "state": "code_changed_restart_required"}
        return {
            **result,
            **{
                k: v
                for k, v in receipt.items()
                if k
                in {
                    "state",
                    "run_id",
                    "qualified_today",
                    "batches_completed",
                    "batch",
                    "waiting_for",
                    "error_type",
                    "updated_at",
                    "last_audited_sites",
                    "last_researched_businesses",
                    "budget",
                }
            },
            "running": receipt.get("state") != "stopped",
            "heartbeat_age_seconds": round(age, 2),
        }
    except (OSError, ValueError, TypeError, KeyError, psutil.Error):
        return {**result, "state": "heartbeat_unverified"}


def daily_service(root: Path, runtime: Path, action: str, options: DailyOptions | None = None):
    root, runtime = root.resolve(), runtime.resolve()
    if sys.platform != "darwin":
        return {
            "available": False,
            "managed": False,
            "running": False,
            "state": "native_supervision_unavailable",
        }
    if action not in {"start", "stop", "restart", "status"}:
        raise ValueError("invalid daily service action")
    options = options or DailyOptions()
    target = f"gui/{os.getuid()}/{label(root, runtime)}"
    directory = runtime_directory(runtime)
    lock = directory / "daily-service.lock"
    _private_file(lock, "")
    with lock.open("r") as stream:
        fcntl.flock(stream.fileno(), fcntl.LOCK_EX)
        current = _launch("print", target, missing_ok=True)
        definition, path = _owned(root, runtime, current) if current is not None else (None, None)
        if action == "status":
            return _status(root, runtime, current)
        if action == "stop":
            if current is not None:
                import psutil

                pid = re.search(r"^\s*pid = (\d+)$", current, re.M)
                try:
                    process = psutil.Process(int(pid[1])) if pid else None
                except psutil.NoSuchProcess:
                    process = None
                _launch("bootout", target)
                if process:
                    process.wait(timeout=25)
            return _status(root, runtime, _launch("print", target, missing_ok=True))
        if action == "restart":
            if current is None:
                raise ValueError("start the daily controller before restarting it")
            _launch("kickstart", "-k", target)
        else:
            if any(
                importlib.util.find_spec(module) is None for module in ("bs4", "psutil", "psycopg")
            ) or not shutil.which("go", path=PATH):
                raise ValueError(
                    "install the locked intelligence extra and Go before daily startup"
                )
            instance = (
                definition["EnvironmentVariables"]["BIZDAR_DAILY_INSTANCE"]
                if definition
                else secrets.token_hex(32)
            )
            desired, selected = _definition(root, runtime, options, instance)
            if current is not None:
                if path != selected:
                    raise ValueError("stop the daily service before changing its options")
                return _status(root, runtime, current)
            if (
                _private_file(selected, plistlib.dumps(desired).decode())
                != plistlib.dumps(desired).decode()
            ):
                prior = plistlib.loads(_private_file(selected).encode())
                prior_instance = prior.get("EnvironmentVariables", {}).get(
                    "BIZDAR_DAILY_INSTANCE", ""
                )
                expected, _ = _definition(root, runtime, options, prior_instance)
                if not re.fullmatch(r"[a-f0-9]{64}", prior_instance) or prior != expected:
                    raise ValueError("existing daily definition is not owned")
            _launch("bootstrap", target.rsplit("/", 1)[0], str(selected))
        return _status(root, runtime, _launch("print", target))
