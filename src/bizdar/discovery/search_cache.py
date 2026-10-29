"""Retained query results: immutable replay and original SQL accounting, never identity proof."""

import hashlib
import os
import re
import subprocess
import tempfile
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import UUID, uuid5

from bizdar.discovery.pipeline import NAMESPACE, _audit
from bizdar.discovery.preview import canonical, strict_json
from bizdar.platform.search_limits import EXA_PROFILE, EXA_VERSION, PROFILE, VERSION, allowance
from bizdar.platform.services import _private_file

MAX_REPORT = 64 << 10


def _exa_quota(extensions, created_at):
    try:
        at = datetime.fromisoformat(
            extensions["acquisition.exa_quota_start"].replace("Z", "+00:00")
        )
        ordinal = extensions["acquisition.exa_quota_ordinal"]
        return (
            at.tzinfo is not None
            and at <= created_at + timedelta(seconds=60)
            and created_at < at + timedelta(days=1)
            and type(ordinal) is int
            and 1 <= ordinal <= 40
            and type(extensions.get("acquisition.exa_quota_limit")) is int
            and extensions["acquisition.exa_quota_limit"] == 40
            and extensions.get("acquisition.upstream_wire_bytes_known") is False
        )
    except (KeyError, AttributeError, TypeError, ValueError):
        return False


def input_reference(request):
    return "urn:sha256:" + hashlib.sha256(canonical(request)).hexdigest()


def _key(reference):
    return uuid5(NAMESPACE, "retained-search:" + reference)


def validate_report(conn, store, root, binary, artifact_root, folder, request, report, *, now=None):
    """The replay process receives no database credential and has no transport mode."""
    now = now or datetime.now(UTC)
    reference = input_reference(request)
    if not isinstance(report, dict) or report.get("input_ref") != reference:
        raise ValueError("search cache request differs")
    if not isinstance(report.get("reservation_id"), str) or not isinstance(
        report.get("captured_at"), str
    ):
        raise ValueError("search cache transport metadata is unavailable")
    reservation = UUID(report["reservation_id"])
    at = datetime.fromisoformat(report["captured_at"].replace("Z", "+00:00"))
    row = conn.execute(
        "SELECT state,request_allowance,byte_allowance,requests_used,bytes_used,"
        "accounting,extensions,created_at,settled_at FROM budget_reservations WHERE id=%s",
        (reservation,),
    ).fetchone()
    engines = request["engines"]
    reserved = allowance(len(engines), version=report.get("version"))
    if (
        row is None
        or row["state"] != "settled"
        or row["accounting"] != "conservative"
        or row["request_allowance"] != len(engines)
        or row["requests_used"] != len(engines)
        or row["byte_allowance"] != reserved
        or row["bytes_used"] != reserved
        or row["extensions"].get("acquisition.kind") != "metasearch"
        or row["extensions"].get("acquisition.engines") != engines
        or (
            report["version"] == VERSION
            and row["extensions"].get("acquisition.search_profile") != PROFILE
        )
        or (
            report["version"] == EXA_VERSION
            and (
                request.get("version") != "anonymous-exa-search-v1"
                or request.get("origin") != "https://mcp.exa.ai"
                or engines != ["exa"]
                or row["extensions"].get("acquisition.search_profile") != EXA_PROFILE
                or not _exa_quota(row["extensions"], row["created_at"])
            )
        )
        or at.tzinfo is None
        or at < row["created_at"] - timedelta(seconds=60)
        or at > row["settled_at"] + timedelta(seconds=60)
    ):
        raise ValueError("search cache transport accounting is unavailable or differs")
    # Partial engine results expire quickly, so an old provider outage cannot
    # suppress a healthy engine for the full ordinary cache lifetime.
    ttl = timedelta(minutes=15) if report.get("unresponsive_engines") != [] else timedelta(days=1)
    if not now - ttl <= min(at, row["created_at"]) <= now + timedelta(seconds=60):
        raise ValueError("retained search response is stale")
    if store.read(reference[11:], max_bytes=1 << 20) != canonical(request):
        raise ValueError("retained query input differs from its immutable request")
    encoded = canonical(report)
    if len(encoded) > MAX_REPORT:
        raise ValueError("retained search report exceeds its bound")
    with tempfile.NamedTemporaryFile(dir=folder, suffix=".search-replay.json") as snapshot:
        snapshot.write(encoded)
        snapshot.flush()
        try:
            process = subprocess.run(
                [
                    str(binary),
                    "--replay-search",
                    snapshot.name,
                    "--search-input-ref",
                    reference,
                    "--artifacts",
                    str(artifact_root),
                ],
                cwd=root,
                env={"PATH": os.environ.get("PATH", "/usr/bin:/bin")},
                capture_output=True,
                timeout=10,
                check=False,
            )
        except subprocess.TimeoutExpired:
            raise RuntimeError("retained search verification timed out") from None
    if process.returncode or len(process.stdout) > MAX_REPORT:
        raise ValueError("retained search response does not replay")
    replayed = strict_json(process.stdout.decode())
    if replayed != report:
        raise ValueError("retained search replay changed its original report")
    return replayed


def retain_search(conn, store, root, binary, artifact_root, folder, request, report):
    import io

    report = validate_report(conn, store, root, binary, artifact_root, folder, request, report)
    saved = store.put(io.BytesIO(canonical(report)), max_bytes=MAX_REPORT)
    reference = input_reference(request)
    _audit(
        conn,
        _key(reference),
        "discovery.search_retained",
        {
            "version": "retained-search-v1",
            "input_ref": reference,
            "report_ref": saved.ref,
            "engines": request["engines"],
            "capture_version": report["version"],
            "reservation_id": report["reservation_id"],
        },
        reason="Complete original query response retained; no accounting or timestamp renewal",
    )
    return report


def retained_search(conn, store, root, binary, artifact_root, folder, request, business_id):
    reference = input_reference(request)
    events = conn.execute(
        "SELECT payload FROM audit_events WHERE action='discovery.search_retained' "
        "AND entity_id=%s ORDER BY recorded_at DESC,id DESC LIMIT 4",
        (_key(reference),),
    ).fetchall()
    for event in events:
        try:
            payload = event["payload"]
            if not isinstance(payload, dict):
                continue
            if payload["version"] != "retained-search-v1" or payload["input_ref"] != reference:
                continue
            if not isinstance(payload.get("report_ref"), str) or not re.fullmatch(
                r"urn:sha256:[a-f0-9]{64}", payload["report_ref"]
            ):
                continue
            report = strict_json(
                store.read(payload["report_ref"][11:], max_bytes=MAX_REPORT).decode()
            )
            return validate_report(
                conn, store, root, binary, artifact_root, folder, request, report
            )
        except (ValueError, OSError, KeyError, TypeError):
            continue
    # Recover complete historical Go reports from the original job's private
    # folder. Every recovered report is rebound to immutable input/body bytes
    # and its settled SQL reservation before it can enter the shared cache.
    previous = conn.execute(
        "SELECT payload->>'result_ref' AS ref FROM audit_events "
        "WHERE action='discovery.identity_checked' AND entity_id=%s "
        "ORDER BY recorded_at DESC,id DESC LIMIT 4",
        (business_id,),
    ).fetchall()
    for event in previous:
        try:
            old = strict_json(store.read(event["ref"][11:], max_bytes=256 << 10).decode())
            if not isinstance(old, dict):
                continue
            if old.get("search_input_ref") != reference or not old.get("recipe_sha256"):
                continue
            jobs = conn.execute(
                "SELECT id FROM jobs WHERE job_type='identity_resolve' AND entity_id=%s "
                "AND result_ref=%s AND extensions->>'identity.recipe_sha256'=%s "
                "ORDER BY created_at DESC,id DESC LIMIT 4",
                (business_id, event["ref"], old["recipe_sha256"]),
            ).fetchall()
            for job in jobs:
                try:
                    path = Path(artifact_root).parent / "research" / str(job["id"]) / "search.json"
                    if path.parent.is_symlink() or path.parent.parent.is_symlink():
                        raise ValueError("legacy search directory cannot be a symlink")
                    report = strict_json(_private_file(path))
                    if not isinstance(report, dict):
                        continue
                    if report.get("artifact") != old.get("search_ref"):
                        raise ValueError(
                            "legacy search body differs from immutable identity result"
                        )
                    return retain_search(
                        conn, store, root, binary, artifact_root, folder, request, report
                    )
                except (ValueError, OSError, KeyError, TypeError):
                    continue
        except (ValueError, OSError, KeyError, TypeError):
            continue
    return None
