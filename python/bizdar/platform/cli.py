"""Local developer commands. No model/service/network is started implicitly."""

import argparse
import json
import os
from pathlib import Path

from jsonschema.exceptions import ValidationError as SchemaValidationError

from bizdar.contracts.registry import export_contracts, validate_message
from bizdar.platform.config import load_config
from bizdar.platform.database import connect, migrate


def main() -> None:
    parser = argparse.ArgumentParser(prog="bizdar")
    parser.add_argument("--root", type=Path, default=Path.cwd())
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("doctor", help="validate configuration; does not probe service availability")
    export = sub.add_parser("contracts", help="export/check schemas and validate fixture manifest")
    export.add_argument("--check", action="store_true")
    sub.add_parser("migrate", help="apply migrations to explicit BIZDAR_DATABASE_URL")
    args = parser.parse_args()
    root = args.root.resolve()
    if args.command == "contracts":
        changed = export_contracts(root, check=args.check)
        cases = json.loads((root / "contracts/fixtures/manifest.json").read_text())
        for case in cases:
            value = json.loads((root / "contracts/fixtures" / case["file"]).read_text())
            try:
                validate_message(case["contract"], value)
                valid = True
            except (ValueError, SchemaValidationError):
                valid = False
            if valid != case["valid"]:
                raise SystemExit(f"fixture expectation failed: {case['file']}")
        print(json.dumps({"schemas_changed": changed, "fixtures_passed": len(cases)}))
    elif args.command == "doctor":
        path = Path(os.environ.get("BIZDAR_CONFIG", str(root / "config/runtime.toml")))
        config = load_config(path)
        print(
            json.dumps(
                {
                    "config_valid": True,
                    "profile": config.profile,
                    "model": config.model.id,
                    "model_revision": config.model.revision,
                    "search": config.search.base_url,
                    "services_probed": False,
                    "database_url_configured": bool(os.environ.get("BIZDAR_DATABASE_URL")),
                    "searxng_secret_configured": bool(os.environ.get("SEARXNG_SECRET"))
                    and not os.environ["SEARXNG_SECRET"].startswith("REPLACE_"),
                    "limits": config.limits.model_dump(),
                },
                indent=2,
            )
        )
    else:
        dsn = os.environ.get("BIZDAR_DATABASE_URL")
        if not dsn:
            raise SystemExit("Set BIZDAR_DATABASE_URL to your separate development database")
        with connect(dsn) as connection:
            applied = migrate(connection, root / "migrations")
        print(json.dumps({"migrations_applied": applied}))
