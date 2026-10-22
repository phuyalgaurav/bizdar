"""Explicit local infrastructure lifecycle. Never prints generated credentials."""

from __future__ import annotations

import hashlib
import json
import os
import re
import secrets
import stat
import subprocess
from pathlib import Path

import yaml

from bizdar.platform.layout import infrastructure_directory


def _private_file(path: Path, content: str | None = None) -> str:
    """Create once, refuse symlinks/insecure existing files, and preserve credentials."""
    if content is not None:
        try:
            fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        except FileExistsError:
            pass
        else:
            with os.fdopen(fd, "w") as stream:
                stream.write(content)
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd) as stream:
        info = os.fstat(stream.fileno())
        if not stat.S_ISREG(info.st_mode) or stat.S_IMODE(info.st_mode) & 0o077:
            raise ValueError("runtime files must be regular, private files (mode 600)")
        value = stream.read(65537)
        if len(value) > 65536:
            raise ValueError("runtime file exceeds limit")
        return value


def _directory(path: Path) -> None:
    if path.is_symlink():
        raise ValueError("runtime directory cannot be a symlink")
    path.mkdir(mode=0o700, exist_ok=True)
    path.chmod(0o700)


def initialize_services(root: Path) -> dict:
    root = root.resolve()
    data = root / "data"
    if data.is_symlink():
        raise ValueError("runtime data directory cannot be a symlink")
    data.mkdir(exist_ok=True)
    runtime = data / "runtime"
    _directory(runtime)
    _directory(runtime / "searxng")
    password = _private_file(runtime / "postgres-password", secrets.token_hex(32))
    secret = _private_file(runtime / "search-secret", secrets.token_hex(32))
    workbench_token = _private_file(runtime / "workbench-token", secrets.token_hex(32))
    for value in (password, secret, workbench_token):
        if not re.fullmatch(r"[0-9a-f]{64}", value):
            raise ValueError("runtime secret must be 32 random bytes encoded as lowercase hex")
    settings = yaml.safe_load((infrastructure_directory(root) / "searxng/settings.yml").read_text())
    settings["server"].update(bind_address="0.0.0.0", port=8080, secret_key=secret)
    settings["valkey"] = {"url": "valkey://valkey:6379/0"}
    expected = yaml.safe_dump(settings, sort_keys=False)
    actual = _private_file(runtime / "searxng/settings.yml", expected)
    if actual != expected:
        raise ValueError(
            "runtime search settings changed; stop services and review before replacing"
        )
    environment = f"BIZDAR_DATABASE_URL=postgresql://bizdar:{password}@127.0.0.1:55432/bizdar_dev\n"
    if _private_file(runtime / "runtime.env", environment) != environment:
        raise ValueError("runtime environment does not match the stored database secret")
    prefix = "bizdar_" + hashlib.sha256(str(root).encode()).hexdigest()[:12]
    for kind in ("worker", "reader", "operator"):
        credential = _private_file(runtime / f"{kind}-password", secrets.token_hex(32))
        if not re.fullmatch(r"[0-9a-f]{64}", credential):
            raise ValueError("invalid runtime role credential")
        generated = f"BIZDAR_DATABASE_URL=postgresql://{prefix}_{kind}:{credential}@127.0.0.1:55432/bizdar_dev\n"
        if _private_file(runtime / f"runtime-{kind}.env", generated) != generated:
            raise ValueError("runtime role environment differs from stored credential")
    return {"initialized": True, "environment_file": str(runtime / "runtime.env")}


def service_environment(root: Path, *, role: str = "admin") -> dict[str, str]:
    """Read only our generated dotenv subset; never evaluate a shell file."""
    if role not in {"admin", "worker", "reader", "operator"}:
        raise ValueError("unknown runtime role")
    prefix = "bizdar_" + hashlib.sha256(str(root.resolve()).encode()).hexdigest()[:12]
    filename = "runtime.env" if role == "admin" else f"runtime-{role}.env"
    username = "bizdar" if role == "admin" else f"{prefix}_{role}"
    value = _private_file(root / "data/runtime" / filename)
    match = re.fullmatch(
        rf"BIZDAR_DATABASE_URL=(postgresql://{username}:[0-9a-f]{{64}}@127\.0\.0\.1:55432/bizdar_dev)\n",
        value,
    )
    if not match:
        raise ValueError("invalid generated runtime environment; run services init")
    return {"BIZDAR_DATABASE_URL": match[1]}


def provision_local_roles(connection, root: Path) -> dict:
    from bizdar.platform.roles import provision_roles

    prefix = "bizdar_" + hashlib.sha256(str(root.resolve()).encode()).hexdigest()[:12]
    return provision_roles(
        connection,
        prefix,
        worker_password=_private_file(root / "data/runtime/worker-password"),
        reader_password=_private_file(root / "data/runtime/reader-password"),
        operator_password=_private_file(root / "data/runtime/operator-password"),
    )


def run_services(root: Path, action: str) -> dict:
    if action not in {"up", "stop", "status"}:
        raise ValueError("unsupported service action")
    if action == "up":
        initialize_services(root)
    # No automatic Docker Desktop launch, global shutdown, volume removal, or model download.
    project = "bizdar-" + hashlib.sha256(str(root.resolve()).encode()).hexdigest()[:12]
    command = [
        "docker",
        "compose",
        "--project-name",
        project,
        "--env-file",
        os.devnull,
        "-f",
        str(infrastructure_directory(root) / "compose.yml"),
    ]
    arguments = {
        "up": ["up", "-d", "--wait", "--wait-timeout", "90"],
        "stop": ["stop", "--timeout", "20"],
        "status": ["ps", "--all", "--format", "json"],
    }
    try:
        result = subprocess.run(
            command + arguments[action],
            cwd=root,
            capture_output=True,
            text=True,
            timeout=600 if action == "up" else 45,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        raise RuntimeError(
            "Docker Compose unavailable or timed out; check Docker locally"
        ) from None
    if result.returncode:
        # Compose/daemon output can contain runtime environment values. Do not echo it.
        raise RuntimeError(
            "Docker Compose failed; check the daemon, private ports, and pinned image availability"
        )
    report = {"action": action, "completed": True, "project": project}
    if action == "status":
        # Compose emits newline-delimited JSON; omit command lines and private mount labels.
        rows = [json.loads(line) for line in result.stdout.splitlines() if line.strip()]
        report["containers"] = [
            {key: row.get(key) for key in ("Service", "State", "Health", "Publishers")}
            for row in rows
        ]
    return report
