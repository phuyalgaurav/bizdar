"""Current measured repair prospects and distinct-business daily delivery.

This is an evidence ordering, not a K2 prediction or calibrated purchase model.
Existing K2 ranks and their replay contracts keep their original meaning.
"""

import re
from datetime import datetime
from pathlib import Path
from typing import Annotated, Literal
from uuid import UUID, uuid5

import psycopg
from psycopg.types.json import Jsonb
from pydantic import Field

from bizdar.contracts.common import Record, Timestamp
from bizdar.discovery.pipeline import NAMESPACE
from bizdar.discovery.preview import strict_json
from bizdar.discovery.site_audit import current_identity, evaluate_measurements, validate_accounting
from bizdar.platform.artifacts import ArtifactStore
from bizdar.platform.config import load_config
from bizdar.platform.database import connect
from bizdar.platform.resources import StoragePolicy
from bizdar.platform.services import service_environment

POLICY = "measured-repair-qualification-v2"
ArtifactRef = Annotated[str, Field(pattern=r"^urn:sha256:[a-f0-9]{64}$")]


class RepairQualification(Record):
    policy_version: Literal["measured-repair-qualification-v2"] = POLICY
    business_id: UUID
    proof_id: UUID
    proof_ref: ArtifactRef
    service: Literal["website_repair"] = "website_repair"
    basis: Literal["blocked_customer_journey"] = "blocked_customer_journey"
    failed_categories: list[Literal["home", "contact", "quote", "booking"]]
    distinct_failed_endpoints: Annotated[int, Field(ge=1)]
    reachable_paths: Annotated[int, Field(ge=1)]
    last_fault_observed_at: Timestamp
    intent: Literal["unknown"] = "unknown"
    purchase_probability: None = None
    sort_reasons: Annotated[list[str], Field(min_length=1)]


def _category(path):
    label = path["label"].lower()
    if path["source_artifact_id"] is None:
        return "home"
    if re.search(r"quote|estimate", label):
        return "quote"
    if re.search(r"book|schedule|appointment|reservation", label):
        return "booking"
    return "contact"


def qualify_repair(conn, store, event) -> tuple[RepairQualification, dict]:
    """Replay literal observations, current identity and ledger before ranking."""
    payload = event["payload"]
    reference = payload.get("result_ref", "")
    if not re.fullmatch(r"urn:sha256:[a-f0-9]{64}", reference):
        raise ValueError("repair proof lacks an immutable result")
    saved = strict_json(store.read(reference[11:], max_bytes=256 << 10).decode())
    if saved != {k: v for k, v in payload.items() if k != "result_ref"}:
        raise ValueError("repair audit differs from its immutable result")
    identity = current_identity(conn, store, event["entity_id"], expected_ref=saved["identity_ref"])
    measurements = strict_json(
        store.read(saved["measurements_ref"][11:], max_bytes=64 << 10).decode()
    )
    replayed, _ = evaluate_measurements(store, identity, measurements, allow_retained=True)
    expected = {k: v for k, v in saved.items() if k not in {"measurements_ref", "recipe_sha256"}}
    if replayed != expected or replayed["outcome"] != "confirmed_fault":
        raise ValueError("repair opportunity does not replay as a current measured fault")
    if (
        replayed.get("version") != "customer-path-audit-v2"
        or replayed.get("target_assessment", {}).get("state") != "blocked_customer_journey"
    ):
        raise ValueError("a broken link with working or unverified alternatives is not a target")
    validate_accounting(conn, store, replayed)
    faults = [p for p in replayed["paths"] if p["state"] == "confirmed_not_found"]
    reachable = [p for p in replayed["paths"] if p["state"] == "http_reachable"]
    if not faults or not reachable:
        raise ValueError("repair qualification needs both a confirmed fault and reachable context")
    context = conn.execute(
        "SELECT bizdar_repair_proof_context(%s) AS context", (event["id"],)
    ).fetchone()["context"]
    if context is None or context["source_fields"] != identity.row["fields"]:
        raise ValueError("repair opportunity has changed source or identity context")
    categories = sorted({_category(p) for p in faults})
    qualification = RepairQualification(
        business_id=identity.business_id,
        proof_id=event["id"],
        proof_ref=reference,
        failed_categories=categories,
        distinct_failed_endpoints=replayed["confirmed_faults"],
        reachable_paths=len(reachable),
        last_fault_observed_at=max(
            datetime.fromisoformat(o["captured_at"]) for p in faults for o in p["observations"]
        ),
        sort_reasons=[
            "All offered customer paths were checked and repeatedly missing; "
            "no working or unverified alternative was retained",
            f"{len(categories)} affected customer action "
            f"{'category' if len(categories) == 1 else 'categories'}: " + ", ".join(categories),
            f"{replayed['confirmed_faults']} distinct missing "
            f"{'endpoint' if replayed['confirmed_faults'] == 1 else 'endpoints'}; {len(reachable)} "
            f"reachable checked {'path' if len(reachable) == 1 else 'paths'} retained as context",
            "Order: affected action categories, distinct endpoints, then evidence freshness",
            "Equal evidence uses a stable business identifier; "
            "the tie-break has no commercial meaning",
            "Buying intent, budget, business impact and purchase probability remain unknown",
        ],
    )
    return qualification, context


def qualification_order(candidate):
    qualification = candidate[0]
    return (
        -len(qualification.failed_categories),
        -qualification.distinct_failed_endpoints,
        -qualification.last_fault_observed_at.timestamp(),
        str(qualification.business_id),
    )


def publish_qualifications(conn, qualified):
    results, changed = [], []
    for qualification, context in sorted(qualified, key=qualification_order):
        try:
            result = conn.execute(
                "SELECT bizdar_publish_daily_delivery(%s,%s,%s,%s) AS result",
                (
                    uuid5(NAMESPACE, "first-daily-delivery:" + str(qualification.business_id)),
                    qualification.proof_id,
                    Jsonb(context),
                    Jsonb(qualification.model_dump(mode="json")),
                ),
            ).fetchone()["result"]
        except psycopg.errors.InvalidParameterValue as error:
            if error.diag.message_primary not in {
                "delivery evidence is no longer current",
                "delivery account/domain changed",
            }:
                raise
            changed.append(
                {
                    "business_id": str(qualification.business_id),
                    "reason": "evidence_changed_during_publication",
                }
            )
            continue
        results.append({"business_id": str(qualification.business_id), **result})
    return results, changed


def deliver_current(root: Path, runtime_root: Path, *, limit=100):
    if not 1 <= limit <= 1000:
        raise ValueError("delivery scan limit must be 1..1000")
    root, runtime_root = root.resolve(), runtime_root.resolve()
    config = load_config(root / "config/runtime.toml")
    environment = service_environment(runtime_root, role="worker")
    artifacts = runtime_root / config.data_directory / "artifacts"
    policy = StoragePolicy(config.storage.min_free_bytes, config.storage.min_free_ratio)
    with (
        connect(environment["BIZDAR_DATABASE_URL"]) as conn,
        ArtifactStore(artifacts, storage_policy=policy) as store,
    ):
        rows = conn.execute(
            "WITH latest AS (SELECT DISTINCT ON(entity_id) id,entity_id,payload,recorded_at "
            "FROM audit_events WHERE action='discovery.site_audited' "
            "ORDER BY entity_id,recorded_at DESC,id DESC) "
            "SELECT * FROM latest WHERE payload->>'outcome'='confirmed_fault' "
            "ORDER BY recorded_at DESC,id LIMIT %s",
            (limit,),
        ).fetchall()
        qualified, excluded = [], []
        for row in rows:
            try:
                qualified.append(qualify_repair(conn, store, row))
            except (ValueError, OSError):
                excluded.append(
                    {
                        "business_id": str(row["entity_id"]),
                        "reason": "proof_requires_refresh_or_further_research",
                    }
                )
        results, changed = publish_qualifications(conn, qualified)
        excluded.extend(changed)
        return {
            "qualified_candidates": len(qualified),
            "excluded": excluded,
            "results": results,
            "new_deliveries": sum(r["new_delivery"] for r in results),
            "policy_version": POLICY,
            "purchase_probabilities_available": False,
        }
