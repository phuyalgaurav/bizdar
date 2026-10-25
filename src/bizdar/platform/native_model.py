"""Checkout-scoped, offline native K2 supervision through the current user's launchd."""

import fcntl
import hashlib
import importlib.util
import os
import plistlib
import re
import secrets
import socket
import subprocess
import sys
from contextlib import contextmanager
from pathlib import Path
from urllib.parse import urlsplit

from bizdar.models.install import verify_model
from bizdar.platform.config import RuntimeConfig
from bizdar.platform.health import _json, model_readiness
from bizdar.platform.services import _directory, _private_file


def label(root: Path):
    return "com.bizdar." + hashlib.sha256(str(root.resolve()).encode()).hexdigest()[:12] + ".k2"


def _target(root):
    if sys.platform != "darwin":
        raise ValueError("native-model supervision currently requires macOS user launchd")
    return f"gui/{os.getuid()}/{label(root)}"


def _launch(*arguments, missing_ok=False):
    try:
        result = subprocess.run(
            ["/bin/launchctl", *arguments],
            capture_output=True,
            text=True,
            timeout=30,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        raise RuntimeError("native model service operation is unavailable or timed out") from None
    if result.returncode:
        if missing_ok and result.returncode == 113 and "Could not find service" in result.stderr:
            return None
        raise RuntimeError(
            "native model service operation failed; inspect its private configuration"
        )
    if len(result.stdout) > 65536:
        raise RuntimeError("native model service status exceeds its limit")
    return result.stdout


@contextmanager
def _lock(root):
    runtime = root / "data/runtime"
    if (root / "data").is_symlink():
        raise ValueError("native runtime data directory cannot be a symlink")
    (root / "data").mkdir(exist_ok=True)
    _directory(runtime)
    path = runtime / "native-model.lock"
    _private_file(path, "")
    with path.open("r") as stream:
        fcntl.flock(stream.fileno(), fcntl.LOCK_EX)
        yield runtime


def _definition(root, config, device):
    if device not in {"auto", "cpu", "mps", "cuda"}:
        raise ValueError("invalid model device")
    origin = urlsplit(config.model.base_url)
    host = "::1" if origin.hostname == "::1" else "127.0.0.1"
    port = origin.port or (443 if origin.scheme == "https" else 80)
    if origin.scheme != "http":
        raise ValueError("the native model launcher requires a private loopback HTTP origin")
    arguments = [
        sys.executable,
        "-c",
        "from bizdar.models.cli import main; main()",
        "--root",
        str(root),
        "serve",
        "--model-directory",
        str(root / "models/k2-type-0.9b"),
        "--device",
        device,
        "--host",
        host,
        "--port",
        str(port),
    ]
    definition = {
        "Label": label(root),
        "ProgramArguments": arguments,
        "WorkingDirectory": str(root),
        "RunAtLoad": True,
        "KeepAlive": {"SuccessfulExit": False},
        "ThrottleInterval": 10,
        "ExitTimeOut": 20,
        "ProcessType": "Background",
        "Umask": 0o077,
        # No unbounded stdout/stderr files or page/contact bodies in routine logs.
        "StandardOutPath": os.devnull,
        "StandardErrorPath": os.devnull,
        "EnvironmentVariables": {
            "PATH": "/usr/bin:/bin:/usr/sbin:/sbin",
            "PYTHONNOUSERSITE": "1",
            "PYTHONUNBUFFERED": "1",
            "HF_HUB_OFFLINE": "1",
            "TRANSFORMERS_OFFLINE": "1",
            "TOKENIZERS_PARALLELISM": "false",
        },
    }
    encoded = plistlib.dumps(definition)
    name = "native-k2-" + hashlib.sha256(encoded).hexdigest()[:16] + ".plist"
    return definition, root / "data/runtime" / name


def _managed(root, text):
    match = re.search(r"^\s*path = (.+)$", text, re.M)
    if not match:
        raise ValueError("loaded model service has no managed definition")
    path = Path(match[1])
    if path.parent != root / "data/runtime" or not re.fullmatch(
        r"native-k2-[a-f0-9]{16}\.plist", path.name
    ):
        raise ValueError("refusing to manage a differently scoped model service")
    definition = plistlib.loads(_private_file(path).encode())
    arguments = definition.get("ProgramArguments", [])
    if (
        definition.get("Label") != label(root)
        or definition.get("WorkingDirectory") != str(root)
        or len(arguments) != 14
        or arguments[0] != sys.executable
        or arguments[1:8]
        != [
            "-c",
            "from bizdar.models.cli import main; main()",
            "--root",
            str(root),
            "serve",
            "--model-directory",
            str(root / "models/k2-type-0.9b"),
        ]
        or arguments[8] != "--device"
        or arguments[9] not in {"auto", "cpu", "mps", "cuda"}
        or arguments[10] != "--host"
        or arguments[11] not in {"127.0.0.1", "::1"}
        or arguments[12] != "--port"
        or not arguments[13].isdigit()
        or not 1 <= int(arguments[13]) <= 65535
        or not re.fullmatch(
            r"[a-f0-9]{64}",
            definition.get("EnvironmentVariables", {}).get("BIZDAR_NATIVE_INSTANCE", ""),
        )
    ):
        raise ValueError("loaded model definition does not match this checkout")
    # Validate supervision/environment too, while allowing stop after a local
    # endpoint configuration change. Only the managed command's stored port is used.
    origin = (
        f"http://[{arguments[11]}]:{arguments[13]}"
        if arguments[11] == "::1"
        else (f"http://{arguments[11]}:{arguments[13]}")
    )
    from bizdar.platform.config import load_config

    config = load_config(root / "config/runtime.toml")
    config.model.base_url = origin
    expected, expected_path = _definition(root, config, arguments[9])
    expected["EnvironmentVariables"]["BIZDAR_NATIVE_INSTANCE"] = definition["EnvironmentVariables"][
        "BIZDAR_NATIVE_INSTANCE"
    ]
    if definition != expected or path != expected_path:
        raise ValueError("loaded model supervision differs from the managed definition")
    return path, definition


def _status(root, config, text):
    if text is None:
        return {"managed": False, "state": "stopped", "ready": False}
    _, definition = _managed(root, text)
    pid = re.search(r"^\s*pid = (\d+)$", text, re.M)
    state = re.search(r"^\s*state = ([a-z ]+)$", text, re.M)
    exit_code = re.search(r"^\s*last exit code = (.+)$", text, re.M)
    process_id = int(pid[1]) if pid else None
    try:
        health = _json(config.model.base_url, "/health", 2)
        ready = (
            process_id is not None
            and health.get("process_id") == process_id
            and health.get("runtime_instance")
            == definition["EnvironmentVariables"]["BIZDAR_NATIVE_INSTANCE"]
            and health.get("ready") is True
            and health.get("model_id") == config.model.id
            and health.get("model_revision") == config.model.revision
        )
    except Exception:
        ready = False
    return {
        "managed": True,
        "state": state[1] if state else "unknown",
        "process_id": process_id,
        "ready": ready,
        "model_id": config.model.id,
        "model_revision": config.model.revision,
        "last_exit_code": exit_code[1] if exit_code else None,
        "crash_restart_throttle_seconds": 10,
        "inference_probed": False,
    }


def native_model(root: Path, config: RuntimeConfig, action: str, *, device="auto"):
    root = root.resolve()
    target = _target(root)
    if action not in {"start", "stop", "restart", "status"}:
        raise ValueError("unsupported native model action")
    with _lock(root):
        current = _launch("print", target, missing_ok=True)
        if current is not None:
            path, _ = _managed(root, current)  # Verify ownership before any signal/bootout.
        if action == "status":
            return _status(root, config, current)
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
            return _status(root, config, _launch("print", target, missing_ok=True))
        if action == "restart":
            if current is None:
                raise ValueError("start the managed native model before restarting")
            _launch("kickstart", "-k", target)
        else:
            definition, selected = _definition(root, config, device)
            if current is not None:
                if path != selected:
                    raise ValueError(
                        "stop the current model before changing its runtime configuration"
                    )
                return _status(root, config, current)
            if any(
                importlib.util.find_spec(name) is None
                for name in ("torch", "transformers", "safetensors", "uvicorn")
            ):
                raise ValueError(
                    "install the locked intelligence extra before native model startup"
                )
            verify_model(
                root / "models/k2-type-0.9b", root / "config/models/k2-runtime-manifest.json"
            )
            arguments = definition["ProgramArguments"]
            family = socket.AF_INET6 if arguments[-3] == "::1" else socket.AF_INET
            with socket.socket(family, socket.SOCK_STREAM) as probe:
                try:
                    probe.bind((arguments[-3], int(arguments[-1])))
                except OSError:
                    raise ValueError(
                        "Model port is already in use or unavailable. Inspect its owning service."
                    ) from None
            if selected.exists() or selected.is_symlink():
                prior = plistlib.loads(_private_file(selected).encode())
                instance = prior.get("EnvironmentVariables", {}).get("BIZDAR_NATIVE_INSTANCE", "")
                if not re.fullmatch(r"[a-f0-9]{64}", instance):
                    raise ValueError("invalid native model instance")
            else:
                instance = secrets.token_hex(32)
            definition["EnvironmentVariables"]["BIZDAR_NATIVE_INSTANCE"] = instance
            encoded = plistlib.dumps(definition).decode()
            if _private_file(selected, encoded) != encoded:
                raise ValueError("native model configuration differs from its private definition")
            _launch("bootstrap", target.rsplit("/", 1)[0], str(selected))
        return _status(root, config, _launch("print", target))


def ensure_local_model(root: Path, config: RuntimeConfig) -> dict:
    """Restore the installed owned service; never install weights or replace a listener."""
    ready = model_readiness(config)
    if ready["ready"] or sys.platform != "darwin":
        return ready
    if not (root / "models/k2-type-0.9b").is_dir():
        return ready
    try:
        current = native_model(root, config, "status")
        if current["managed"]:
            if current.get("process_id") is None:
                restored = native_model(root, config, "restart")
                return {**ready, "managed": True, "ready": restored["ready"]}
            return {**ready, "managed": True}
        restored = native_model(root, config, "start")
        return {**ready, "managed": restored["managed"], "ready": restored["ready"]}
    except (OSError, ValueError, RuntimeError):
        return {**ready, "reason": "model_startup_held"}
