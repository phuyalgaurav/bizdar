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
    serve = sub.add_parser("serve", help="start the local dashboard (workbench extra)")
    serve.add_argument("--port", type=int, default=8765)
    serve.add_argument("--actor", default="local_operator")
    serve.add_argument(
        "--runtime-root", type=Path, help="existing checkout-owned private runtime and data"
    )
    discover = sub.add_parser(
        "discover", help="automatically acquire and ingest permitted business sources"
    )
    discover.add_argument("--runtime-root", type=Path)
    discover.add_argument("--pages", type=int, default=24)
    discover.add_argument("--previews", type=int, default=8)
    discover.add_argument("--jobs", type=int, default=8)
    discover.add_argument(
        "--catalog-jobs",
        type=int,
        default=1,
        help="durable catalog probes per invocation; 0 runs the whole frontier",
    )
    identity = sub.add_parser(
        "research", help="corroborate imported businesses against captured official sites"
    )
    identity.add_argument("--runtime-root", type=Path)
    identity.add_argument("--businesses", type=int, default=6)
    identity.add_argument("--no-wait", action="store_true")
    audits = sub.add_parser(
        "audit-sites", help="measure corroborated sites' customer-path endpoints"
    )
    audits.add_argument("--runtime-root", type=Path)
    audits.add_argument("--businesses", type=int, default=6)
    scores = sub.add_parser(
        "score-sites", help="assess retained sites and directory gaps; publish need research"
    )
    scores.add_argument("--runtime-root", type=Path)
    scores.add_argument("--businesses", type=int, default=2)
    delivery = sub.add_parser(
        "deliver", help="publish current evidence-qualified daily repair prospects"
    )
    delivery.add_argument("--runtime-root", type=Path)
    daily = sub.add_parser(
        "engine", aliases=["daily"], help="run or supervise continuous automatic research"
    )
    daily.add_argument("action", choices=["run", "start", "stop", "restart", "status"])
    daily.add_argument("--runtime-root", type=Path)
    daily.add_argument("--businesses", type=int, default=12)
    daily.add_argument("--batches", type=int, default=2)
    daily.add_argument("--interval", type=int, default=300)
    daily.add_argument("--watch", action="store_true")
    for command in (serve, identity, audits, daily):
        command.add_argument(
            "--ram-gb",
            type=int,
            choices=range(5, 257),
            default=16,
            metavar="GiB",
            help="RAM budget for I/O concurrency (default: 16 GiB)",
        )
        command.add_argument(
            "--workers",
            type=int,
            choices=range(1, 9),
            default=8,
            help="maximum I/O threads; RAM admission may reduce this",
        )
    services = sub.add_parser("services", help="manage this checkout's private infrastructure")
    services.add_argument("action", choices=["init", "up", "stop", "status", "migrate"])
    services.add_argument("--runtime-root", type=Path)
    native = sub.add_parser(
        "native-model", help="supervise pinned offline K2 in macOS user launchd"
    )
    native.add_argument("action", choices=["start", "stop", "restart", "status"])
    native.add_argument("--device", choices=["auto", "cpu", "mps", "cuda"], default="auto")
    health = sub.add_parser("health", help="probe database, search, and pinned K2 readiness")
    health.add_argument("--local", action="store_true", help="use generated local database secret")
    health.add_argument("--runtime-root", type=Path)
    health.add_argument("--timeout", type=float, default=3)
    health.add_argument(
        "--search-query", help="explicit commissioning query; makes real upstream search requests"
    )
    from bizdar.recovery.arguments import add_parser

    add_parser(sub)
    args = parser.parse_args()
    root = args.root.resolve()
    if args.command in {"engine", "daily"}:
        from bizdar.discovery.daily import DailyOptions, run_daily
        from bizdar.platform.daily_service import daily_service

        try:
            options = DailyOptions(
                businesses=args.businesses,
                batches=args.batches,
                interval=args.interval,
                ram_gb=args.ram_gb,
                workers=args.workers,
            )
            runtime = (args.runtime_root or root).resolve()
            result = (
                run_daily(root, runtime, options, watch=args.watch or args.command == "engine")
                if args.action == "run"
                else daily_service(root, runtime, args.action, options)
            )
        except Exception:
            raise SystemExit(
                "Research engine operation failed; inspect its private runtime and Operations. "
                "Credentials withheld."
            ) from None
        print(json.dumps(result, indent=2))
    elif args.command == "deliver":
        from bizdar.discovery.delivery import deliver_current

        try:
            result = deliver_current(root, args.runtime_root or root)
        except Exception:
            raise SystemExit(
                "Daily delivery held or failed; inspect current source evidence and private logs. "
                "Credentials withheld."
            ) from None
        print(json.dumps(result, indent=2))
    elif args.command == "audit-sites":
        from bizdar.discovery.site_audit import audit_sites

        try:
            result = audit_sites(
                root,
                args.runtime_root or root,
                businesses=args.businesses,
                ram_gb=args.ram_gb,
                workers=args.workers,
            )
        except Exception:
            raise SystemExit(
                "Site auditing held or failed; inspect private site-audit reports and Operations. "
                "Credentials withheld."
            ) from None
        print(json.dumps(result, indent=2))
    elif args.command == "score-sites":
        from bizdar.discovery.intelligence import score_sites

        try:
            result = score_sites(root, args.runtime_root or root, businesses=args.businesses)
        except Exception:
            raise SystemExit(
                "Site scoring held or failed; inspect private job results and Operations. "
                "Credentials withheld."
            ) from None
        print(json.dumps(result, indent=2))
    elif args.command == "research":
        from bizdar.discovery.research import research

        try:
            result = research(
                root,
                args.runtime_root or root,
                businesses=args.businesses,
                wait=not args.no_wait,
                ram_gb=args.ram_gb,
                workers=args.workers,
            )
        except Exception:
            raise SystemExit(
                "Identity research held or failed; inspect Operations and the private "
                "research reports. Credentials withheld."
            ) from None
        print(json.dumps(result, indent=2))
    elif args.command == "discover":
        from bizdar.discovery.pipeline import acquire

        try:
            result = acquire(
                root,
                args.runtime_root or root,
                pages=args.pages,
                previews=args.previews,
                jobs=args.jobs,
                catalog_jobs=args.catalog_jobs,
            )
        except Exception:
            raise SystemExit(
                "Discovery held or failed; inspect the private discovery report and "
                "Operations. Check runtime initialization, storage and source availability. "
                "Credentials withheld."
            ) from None
        print(json.dumps(result, indent=2))
    elif args.command == "recovery":
        try:
            from bizdar.recovery.cli import run

            result = run(args, root)
        except Exception:
            raise SystemExit(
                "Recovery operation failed. Keep restored data quarantined; check private "
                "paths, key, PostgreSQL tools and the recovery runbook. Credentials withheld."
            ) from None
        print(json.dumps(result, indent=2))
    elif args.command == "serve":
        import uvicorn

        from bizdar.api.data import WorkbenchData
        from bizdar.api.server import WorkbenchSettings, create_app
        from bizdar.discovery.daily import DailyOptions
        from bizdar.platform.daily_service import daily_service
        from bizdar.platform.health import CachedServiceProbe
        from bizdar.platform.services import _private_file, service_environment

        runtime_root = (args.runtime_root or root).resolve()
        if not 1 <= args.port <= 65535:
            raise SystemExit("Port must be in 1..65535")
        try:
            config = load_config(
                Path(os.environ.get("BIZDAR_CONFIG", root / "config/runtime.toml"))
            )
            os.environ["BIZDAR_STORAGE_MIN_FREE_BYTES"] = str(config.storage.min_free_bytes)
            os.environ["BIZDAR_STORAGE_MIN_FREE_RATIO"] = str(config.storage.min_free_ratio)
            data = WorkbenchData(
                service_environment(runtime_root, role="reader")["BIZDAR_DATABASE_URL"],
                service_environment(runtime_root, role="operator")["BIZDAR_DATABASE_URL"],
                runtime_root / config.data_directory / "artifacts",
                CachedServiceProbe(
                    config,
                    root,
                    service_environment(runtime_root, role="reader")["BIZDAR_DATABASE_URL"],
                ),
                lambda: daily_service(root, runtime_root, "status"),
                source_root=root,
            )
            app = create_app(
                WorkbenchSettings(
                    data,
                    _private_file(runtime_root / "data/runtime/workbench-token"),
                    args.actor,
                    lambda action: daily_service(
                        root,
                        runtime_root,
                        action,
                        DailyOptions(ram_gb=args.ram_gb, workers=args.workers),
                    ),
                )
            )
        except (OSError, ValueError):
            raise SystemExit(
                "Initialize and migrate the local runtime before starting the workbench"
            ) from None
        uvicorn.run(
            app,
            host="127.0.0.1",
            port=args.port,
            proxy_headers=False,
            workers=1,
            limit_concurrency=16,
            timeout_keep_alive=5,
            access_log=False,
        )
    elif args.command == "services":
        from bizdar.platform.services import (
            initialize_services,
            provision_local_roles,
            run_services,
            service_environment,
        )

        runtime_root = (args.runtime_root or root).resolve()
        try:
            if args.action == "init":
                result = initialize_services(runtime_root)
            elif args.action == "migrate":
                initialize_services(runtime_root)
                with connect(
                    service_environment(runtime_root)["BIZDAR_DATABASE_URL"]
                ) as connection:
                    result = {"migrations_applied": migrate(connection, root / "db/migrations")}
                    result["runtime_roles"] = provision_local_roles(connection, runtime_root)
            else:
                result = run_services(runtime_root, args.action)
        except Exception:
            raise SystemExit(
                "Local service operation failed. Check Docker availability, ports, and private "
                "runtime files; see docs/operations/local-runtime.md. Credentials were withheld."
            ) from None
        print(json.dumps(result, indent=2))
    elif args.command == "native-model":
        from bizdar.platform.native_model import native_model

        try:
            config = load_config(
                Path(os.environ.get("BIZDAR_CONFIG", root / "config/runtime.toml"))
            )
            result = native_model(root, config, args.action, device=args.device)
        except ValueError as error:
            raise SystemExit(str(error)) from None
        except Exception:
            raise SystemExit(
                "Native K2 operation failed. Check the locked intelligence environment, private "
                "runtime definition and local user launchd session. Credentials withheld."
            ) from None
        print(json.dumps(result, indent=2))
    elif args.command == "health":
        from bizdar.platform.health import probe_services
        from bizdar.platform.services import service_environment

        try:
            config = load_config(
                Path(os.environ.get("BIZDAR_CONFIG", root / "config/runtime.toml"))
            )
        except (OSError, ValueError):
            raise SystemExit("Invalid runtime configuration; check BIZDAR_CONFIG locally") from None
        dsn = os.environ.get("BIZDAR_DATABASE_URL")
        if args.local:
            try:
                dsn = service_environment((args.runtime_root or root).resolve(), role="reader")[
                    "BIZDAR_DATABASE_URL"
                ]
            except (OSError, ValueError):
                raise SystemExit(
                    "Local runtime environment is unavailable; run services init"
                ) from None
        try:
            result = probe_services(
                config, root, dsn, timeout=args.timeout, search_query=args.search_query
            )
        except ValueError as exc:
            raise SystemExit(str(exc)) from None
        print(json.dumps(result, indent=2))
        if not result["ready"]:
            raise SystemExit(1)
    elif args.command == "contracts":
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
                    "storage_policy": {
                        "min_free_bytes": config.storage.min_free_bytes,
                        "min_free_ratio": config.storage.min_free_ratio,
                    },
                },
                indent=2,
            )
        )
    else:
        dsn = os.environ.get("BIZDAR_DATABASE_URL")
        if not dsn:
            raise SystemExit("Set BIZDAR_DATABASE_URL to your separate development database")
        with connect(dsn) as connection:
            applied = migrate(connection, root / "db/migrations")
        print(json.dumps({"migrations_applied": applied}))
