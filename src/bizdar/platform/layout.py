"""Tracked infrastructure paths, including existing pre-layout runtime checkouts."""

from pathlib import Path


def infrastructure_directory(root: Path) -> Path:
    """Keep checkout-owned services usable without moving their private data."""
    directory = root / "infra"
    return directory if directory.is_dir() else root / "config"
