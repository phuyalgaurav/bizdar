"""Inspect auto-acquired previews. Ordinary operation never takes a dataset input."""

import argparse
import json
import sys
from pathlib import Path

from bizdar.discovery.inspect import inspect_run
from bizdar.platform.artifacts import ArtifactStore


def _read(path: Path, limit: int) -> bytes:
    with path.open("rb") as stream:
        data = stream.read(limit + 1)
    if len(data) > limit:
        raise ValueError("manifest_byte_limit")
    return data


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--preview-run", type=Path, required=True)
    parser.add_argument(
        "--source-policy", type=Path, default=Path("config/discovery/source-policy.v1.json")
    )
    parser.add_argument("--artifacts", type=Path, default=Path("data/acquisition/artifacts"))
    args = parser.parse_args()
    try:
        run_bytes, policy_bytes = (
            _read(args.preview_run, 32 << 20),
            _read(args.source_policy, 1 << 20),
        )
        with ArtifactStore(args.artifacts) as store:
            result = inspect_run(run_bytes, policy_bytes, store)
    except (ValueError, OSError) as error:
        print("Acquisition inspection failed: " + str(error), file=sys.stderr)
        return 1
    json.dump(result, sys.stdout, ensure_ascii=False, indent=2, allow_nan=False)
    print()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
