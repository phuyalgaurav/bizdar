"""Explicit, checksum-pinned installation; runtime loading never downloads files."""

import hashlib
import json
import os
import re
from pathlib import Path
from uuid import uuid4

from bizdar.models.decisions import MODEL_ID, MODEL_REVISION

REQUIRED_FILES = {
    "README.md",
    "config.json",
    "configuration_k2_horizon.py",
    "modeling_k2_horizon.py",
    "decision_config.json",
    "jev/encode.py",
    "jev/model.py",
    "pointer_head.safetensors",
    "tokenizer.json",
    "tokenizer_config.json",
    "special_tokens_map.json",
    "model.safetensors",
}


def file_hash(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def read_manifest(path: Path) -> dict:
    manifest = json.loads(path.read_text())
    if manifest["model_id"] != MODEL_ID or manifest["revision"] != MODEL_REVISION:
        raise ValueError("unapproved model/revision")
    if set(manifest["files"]) != REQUIRED_FILES:
        raise ValueError("manifest does not contain the exact reviewed runtime file set")
    for name, entry in manifest["files"].items():
        if Path(name).is_absolute() or ".." in Path(name).parts:
            raise ValueError("invalid manifest path")
        if not re.fullmatch(r"[a-f0-9]{64}", entry["sha256"]) or entry["bytes"] <= 0:
            raise ValueError("invalid manifest digest/size")
    return manifest


def verify_model(directory: Path, manifest_path: Path) -> dict:
    manifest = read_manifest(manifest_path)
    for name, entry in manifest["files"].items():
        path = directory / name
        if not path.is_file() or path.is_symlink():
            raise ValueError(f"missing or unsafe model file: {name}")
        if path.stat().st_size != entry["bytes"] or file_hash(path) != entry["sha256"]:
            raise ValueError(f"model checksum/size mismatch: {name}")
    return manifest


def install_model(directory: Path, manifest_path: Path) -> dict:
    import httpx

    manifest = read_manifest(manifest_path)
    directory.mkdir(parents=True, exist_ok=True)
    with httpx.Client(follow_redirects=True, timeout=httpx.Timeout(60, read=120)) as client:
        for name, entry in manifest["files"].items():
            target = directory / name
            if target.is_file() and target.stat().st_size == entry["bytes"]:
                if file_hash(target) == entry["sha256"]:
                    continue
            target.parent.mkdir(parents=True, exist_ok=True)
            temporary = target.with_name(target.name + "." + uuid4().hex + ".part")
            try:
                url = f"https://huggingface.co/{MODEL_ID}/resolve/{MODEL_REVISION}/{name}"
                with client.stream("GET", url) as response, temporary.open("xb") as stream:
                    response.raise_for_status()
                    count = 0
                    for block in response.iter_bytes(1024 * 1024):
                        count += len(block)
                        if count > entry["bytes"]:
                            raise ValueError(f"download exceeds pinned size: {name}")
                        stream.write(block)
                    stream.flush()
                    os.fsync(stream.fileno())
                if count != entry["bytes"] or file_hash(temporary) != entry["sha256"]:
                    raise ValueError(f"download checksum/size mismatch: {name}")
                temporary.replace(target)
            finally:
                temporary.unlink(missing_ok=True)
    return verify_model(directory, manifest_path)
