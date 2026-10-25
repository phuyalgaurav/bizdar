"""Explicit model installation, private serving, evidence assessment and rank commands."""

import argparse
import contextlib
import json
import os
import resource
import sys
import time
from datetime import UTC, datetime
from pathlib import Path
from uuid import UUID, uuid4

from bizdar.models.decisions import DecisionRequest


def _json(path):
    if path.stat().st_size > 16 * 1024 * 1024:
        raise ValueError("input JSON exceeds 16 MiB")
    return json.loads(path.read_text())


def main():
    parser = argparse.ArgumentParser(prog="bizdar-intelligence")
    parser.add_argument("--root", type=Path, default=Path.cwd())
    parser.add_argument("--output", type=Path)
    sub = parser.add_subparsers(dest="command", required=True)
    for name in ("model-install", "model-verify", "decide", "benchmark", "serve", "analyze"):
        command = sub.add_parser(name)
        command.add_argument("--model-directory", type=Path)
        if name not in {"model-install", "model-verify"}:
            command.add_argument("--device", choices=["auto", "cpu", "mps", "cuda"], default="auto")
        if name == "decide":
            command.add_argument("--request", type=Path, required=True)
        if name == "serve":
            command.add_argument("--host", choices=["127.0.0.1", "::1"], default="127.0.0.1")
            command.add_argument("--port", type=int, default=8081)
        if name == "analyze":
            command.add_argument("--business", type=Path, required=True)
            command.add_argument("--artifact-directory", type=Path, required=True)
            command.add_argument("--language", required=True)
            command.add_argument("--cutoff", required=True)
            command.add_argument(
                "--service",
                choices=["website_creation", "website_repair", "local_search", "digital_marketing"],
                required=True,
            )
            command.add_argument("--opportunity-id", type=UUID, required=True)
    rank = sub.add_parser("rank")
    rank.add_argument("--candidates", type=Path, required=True)
    rank.add_argument("--campaign-id", type=UUID, required=True)
    rank.add_argument("--run-id", type=UUID, default=None)
    rank.add_argument("--cutoff", required=True)
    rank.add_argument("--mode", choices=["need", "sales"], default="need")
    evaluate = sub.add_parser("evaluate")
    evaluate.add_argument("--input", type=Path, required=True)
    work = sub.add_parser("work")
    work.add_argument("--artifact-directory", type=Path, required=True)
    work.add_argument("--once", action="store_true")
    work.add_argument("--worker-id", default="intelligence-score")
    args = parser.parse_args()
    root = args.root.resolve()
    if args.command == "work":
        from bizdar.features.worker import run_once
        from bizdar.models.client import LocalDecisionClient
        from bizdar.platform.config import load_config

        dsn = os.environ.get("BIZDAR_DATABASE_URL")
        if not dsn:
            raise SystemExit("Set BIZDAR_DATABASE_URL; score jobs are never imported manually")
        config = load_config(Path(os.environ.get("BIZDAR_CONFIG", root / "config/runtime.toml")))
        backend = LocalDecisionClient(config.model.base_url)
        while True:
            claimed = run_once(
                dsn,
                args.artifact_directory,
                backend,
                worker_id=args.worker_id,
                storage_policy=config.storage,
            )
            if args.once:
                result = {"claimed_score_job": claimed}
                break
            if not claimed:
                time.sleep(2)
    elif args.command == "rank":
        from bizdar.ranking.provisional import RankCandidate, rank_provisional

        result = rank_provisional(
            [RankCandidate.model_validate(item) for item in _json(args.candidates)],
            run_id=args.run_id or uuid4(),
            campaign_id=args.campaign_id,
            cutoff_at=datetime.fromisoformat(args.cutoff),
            mode=args.mode,
        ).model_dump(mode="json")
    elif args.command == "evaluate":
        from bizdar.evaluation.metrics import ranking_metrics, validate_splits
        from bizdar.evaluation.temporal import validate_temporal_splits

        data = _json(args.input)
        result = {
            "split_validation": validate_splits(data["examples"]),
            "temporal_validation": (
                validate_temporal_splits(data["examples"], data["temporal_policy"])
                if "temporal_policy" in data
                else {"temporal_validated": False, "reason": "no_temporal_policy_supplied"}
            ),
            "ranking_metrics": ranking_metrics(
                data["grades"], data["actionable"], k=data.get("k", 20)
            ),
            "quality_promotion": "requires independent locked evaluation and declared gates",
        }
        if "ranking_comparison" in data:
            from bizdar.evaluation.comparison import paired_ranking_report

            result["paired_ranking"] = paired_ranking_report(
                data["ranking_comparison"], examples=data["examples"]
            )
    else:
        from bizdar.models.install import install_model, verify_model

        directory = args.model_directory or root / "models/k2-type-0.9b"
        manifest = root / "config/models/k2-runtime-manifest.json"
        if args.command in {"model-install", "model-verify"}:
            checked = (install_model if args.command == "model-install" else verify_model)(
                directory, manifest
            )
            result = {
                "verified": True,
                "model_id": checked["model_id"],
                "revision": checked["revision"],
                "files": len(checked["files"]),
            }
        else:
            from bizdar.models.k2 import K2Runtime

            with contextlib.redirect_stdout(sys.stderr):
                runtime = K2Runtime(directory, manifest, device=args.device)
            if args.command == "serve":
                import uvicorn

                from bizdar.models.server import create_app

                uvicorn.run(
                    create_app(runtime),
                    host=args.host,
                    port=args.port,
                    workers=1,
                    limit_concurrency=16,
                    timeout_keep_alive=5,
                    access_log=False,
                )
                return
            if args.command == "decide":
                result = runtime.decide(
                    DecisionRequest.model_validate(_json(args.request))
                ).model_dump(mode="json")
            elif args.command == "analyze":
                from bizdar.contracts.registry import validate_message
                from bizdar.evidence.extract import extract_capture
                from bizdar.evidence.packets import build_packet
                from bizdar.features.assess import assess_service
                from bizdar.platform.artifacts import ArtifactStore

                business = validate_message("acquisition/business-evidence", _json(args.business))
                with ArtifactStore(args.artifact_directory) as store:
                    interpreted = [
                        extract_capture(
                            business.business_id,
                            artifact,
                            store.read(artifact.sha256, max_bytes=8 * 1024 * 1024),
                        )
                        for artifact in business.artifacts
                    ]
                packet = build_packet(
                    business,
                    [item.document for item in interpreted],
                    language=args.language,
                    cutoff_at=datetime.fromisoformat(args.cutoff),
                )
                result = assess_service(
                    packet,
                    service=args.service,
                    opportunity_id=args.opportunity_id,
                    backend=runtime,
                    html_structure=[
                        item.html_structure
                        for item in interpreted
                        if item.html_structure is not None
                    ],
                ).model_dump(mode="json")
            else:
                from bizdar.models.benchmark import benchmark

                result = benchmark(
                    runtime, root / "tests/fixtures/intelligence/typed-decision-smoke.json"
                )
                result["process_peak_rss_bytes"] = resource.getrusage(
                    resource.RUSAGE_SELF
                ).ru_maxrss * (1 if sys.platform == "darwin" else 1024)
                result["recorded_at"] = datetime.now(UTC).isoformat()
    output = json.dumps(result, indent=2, ensure_ascii=False, allow_nan=False) + "\n"
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(output)
    else:
        print(output, end="")


if __name__ == "__main__":
    main()
