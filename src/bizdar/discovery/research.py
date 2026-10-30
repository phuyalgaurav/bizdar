"""Shared-queue registry identity research using metered search and public captures."""

import hashlib
import io
import os
import re
import sys
import threading
import time
from datetime import UTC, date, datetime, timedelta
from itertools import repeat
from pathlib import Path
from typing import Literal
from urllib.parse import urljoin, urlsplit
from uuid import UUID, uuid4, uuid5

import psycopg
from pydantic import Field

from bizdar.contracts.acquisition import EvidenceArtifact
from bizdar.contracts.common import Record, Sha256
from bizdar.contracts.jobs import JobEnvelope
from bizdar.discovery.budget_gate import AcquisitionBudgetHeld, require_acquisition_budget
from bizdar.discovery.capture_selection import search_results, select_captures
from bizdar.discovery.gap_candidates import DirectoryHint
from bizdar.discovery.identity import (
    POLICY,
    discovery_site,
    host,
    normalized_phone,
    verify_site_identity,
)
from bizdar.discovery.name_formatting import research_names
from bizdar.discovery.pipeline import (
    NAMESPACE,
    AcquisitionReportUnavailable,
    _audit,
    _stage,
    crawler_binary,
    daily_budget,
)
from bizdar.discovery.preview import canonical, strict_json
from bizdar.discovery.search_cooldown import SEARCH_COOLDOWNS
from bizdar.features.worker import _LeaseRenewal
from bizdar.platform.artifacts import ArtifactStore
from bizdar.platform.config import load_config
from bizdar.platform.database import connect
from bizdar.platform.fingerprints import job_fingerprint
from bizdar.platform.jobs import JobQueue, StaleLeaseError
from bizdar.platform.parallel import BoundedPool, parallel_plan
from bizdar.platform.resources import StoragePolicy
from bizdar.platform.search_limits import EXA_VERSION, VERSION
from bizdar.platform.search_limits import allowance as search_allowance
from bizdar.platform.services import service_environment


class IdentityInput(Record):
    version: Literal["identity-research-input-v1"] = "identity-research-input-v1"
    business_id: UUID
    source_record_id: UUID
    source_fields_sha256: Sha256
    business_identity_revision: int = Field(ge=1)
    recipe_sha256: Sha256
    refresh_day: date | None = Field(default=None, exclude_if=lambda value: value is None)
    directory_hint: DirectoryHint | None = Field(
        default=None, exclude_if=lambda value: value is None
    )


def recipe(root: Path, binary: Path) -> str:
    return hashlib.sha256(
        canonical(
            {
                "version": "identity-research-recipe-v1",
                "components": {
                    path: hashlib.sha256((root / path).read_bytes()).hexdigest()
                    for path in (
                        "src/bizdar/discovery/identity.py",
                        "src/bizdar/discovery/name_formatting.py",
                        "src/bizdar/discovery/readiness.py",
                        "src/bizdar/discovery/presence.py",
                        "src/bizdar/discovery/site_hints.py",
                        "src/bizdar/discovery/profiles.py",
                        "src/bizdar/discovery/directory_presence.py",
                        "src/bizdar/discovery/research.py",
                        "src/bizdar/discovery/search_cache.py",
                        "src/bizdar/discovery/search_cooldown.py",
                        "src/bizdar/discovery/capture_selection.py",
                        "src/bizdar/platform/search_limits.py",
                        "src/bizdar/discovery/budget_gate.py",
                        "src/bizdar/discovery/gap_candidates.py",
                        "config/runtime.toml",
                        "config/discovery/mission.v1.json",
                        "infra/searxng/Dockerfile",
                        "infra/searxng/patch_duckduckgo.py",
                        "infra/searxng/patch_bounded_search.py",
                        "infra/searxng/bounded_search.py",
                    )
                },
                "crawler_sha256": hashlib.sha256(binary.read_bytes()).hexdigest(),
            }
        )
    ).hexdigest()


def registry_record(conn, source_record_id):
    row = conn.execute(
        "SELECT r.id AS source_record_id,r.fields,r.raw_hash,b.id AS business_id,"
        "b.canonical_name,b.country,b.identity_revision,b.operating_state,"
        "s.id AS source_id,s.base_url,s.policy_status,s.policy_valid_until "
        "FROM source_records r JOIN businesses b ON b.id=r.business_id "
        "JOIN source_releases rel ON rel.id=r.source_release_id "
        "JOIN source_registry s ON s.id=rel.source_id WHERE r.id=%s",
        (source_record_id,),
    ).fetchone()
    if (
        row is None
        or row["policy_status"] != "allowed"
        or (
            row["policy_valid_until"] is not None and row["policy_valid_until"] <= datetime.now(UTC)
        )
        or row["operating_state"] in {"closed", "disputed"}
        or row["fields"].get("identity_state") == "contradicted"
    ):
        raise ValueError("identity source/business is unavailable or held")
    if conn.execute(
        "SELECT bizdar_is_suppressed(%s,NULL,NULL,NULL) AS blocked", (row["business_id"],)
    ).fetchone()["blocked"]:
        raise ValueError("identity business is suppressed")
    fields = row["fields"]
    expiry = fields.get("source_assertions", {}).get("licence_expiry_date")
    if expiry is not None and date.fromisoformat(expiry) < datetime.now(UTC).date():
        raise ValueError("identity source licence has expired")
    if (
        not isinstance(fields.get("normalized"), dict)
        or not isinstance(fields.get("raw_artifact_sha256"), str)
        or re.fullmatch(r"[a-f0-9]{64}", fields["raw_artifact_sha256"]) is None
    ):
        raise ValueError("identity source lacks validated capture provenance")
    try:
        UUID(str(fields.get("evidence_artifact_id")))
    except (ValueError, TypeError):
        raise ValueError("identity source lacks its registry capture identifier") from None
    latest = conn.execute(
        "SELECT newer.fields FROM source_releases rel LEFT JOIN source_records newer "
        "ON newer.source_release_id=rel.id AND newer.business_id=%s "
        "WHERE rel.source_id=%s ORDER BY rel.captured_at DESC,rel.id DESC,newer.id DESC LIMIT 1",
        (row["business_id"], row["source_id"]),
    ).fetchone()
    latest_fields = (latest or {}).get("fields")
    if (
        not latest_fields
        or latest_fields.get("identity_state") == "contradicted"
        or latest_fields.get("normalized") != row["fields"].get("normalized")
    ):
        raise ValueError("identity source was superseded or no longer contains this business")
    return row


def enqueue_research(
    conn,
    store,
    recipe_sha256,
    countries,
    limit,
    *,
    now=None,
    preferred_records=(),
    directory_hints=None,
    queue_capacity=None,
):
    """Admit a batch; an explicit buffer bounds each acquisition lane separately."""
    now = now or datetime.now(UTC)
    if now.tzinfo is None:
        raise ValueError("identity refresh requires an aware timestamp")
    now = now.astimezone(UTC)
    occupied = conn.execute(
        "SELECT count(*) AS n,count(*) FILTER(WHERE r.fields->'normalized' ? 'website') AS sites "
        "FROM jobs j LEFT JOIN source_records r ON r.id::text="
        "j.extensions->>'identity.source_record_id' WHERE j.job_type='identity_resolve' "
        "AND j.status IN ('pending','running') AND j.extensions->>'identity.recipe_sha256'=%s",
        (recipe_sha256,),
    ).fetchone()
    capacity = limit if queue_capacity is None else queue_capacity
    if queue_capacity is not None and (type(capacity) is not int or not limit <= capacity <= 100):
        raise ValueError("identity queue capacity must cover the batch and remain bounded")
    # With an explicit buffer, each lane owns bounded slots. Search jobs can
    # retain their real provider cooldown without filling every direct-site
    # slot. At most 2 * capacity jobs can remain pending/running; this does not
    # change the shared I/O worker limit or authorize any extra dispatch.
    if queue_capacity is None:
        site_slots = search_slots = max(0, capacity - occupied["n"])
        limit = min(limit, site_slots)
    else:
        site_slots = max(0, capacity - occupied["sites"])
        search_slots = max(0, capacity - (occupied["n"] - occupied["sites"]))
        limit = min(limit, site_slots + search_slots)
    if limit == 0:
        return []
    candidates = conn.execute(
        "WITH current_releases AS (SELECT DISTINCT ON (source_id) id,source_id,captured_at "
        "FROM source_releases ORDER BY source_id,captured_at DESC,id DESC), "
        "current_businesses AS (SELECT DISTINCT ON (b.id) r.id AS record_id,"
        "b.id AS business_id,b.canonical_name "
        ",(r.fields->'normalized' ? 'website') AS registry_website "
        ",COALESCE(r.fields->'normalized'->>'business_phone','')<>'' AS registry_phone "
        "FROM businesses b JOIN source_records r ON r.business_id=b.id "
        "JOIN current_releases rel ON rel.id=r.source_release_id "
        "JOIN source_registry s ON s.id=rel.source_id "
        "WHERE b.country=ANY(%s::text[]) AND b.operating_state NOT IN ('closed','disputed') "
        "AND s.policy_status='allowed' AND (s.policy_valid_until IS NULL OR "
        "s.policy_valid_until>clock_timestamp()) "
        "AND COALESCE(r.fields->'source_assertions'->>'licence_expiry_date','9999-12-31') "
        ">= (clock_timestamp() AT TIME ZONE 'UTC')::date::text "
        "ORDER BY b.id,rel.captured_at DESC,r.id), eligible AS ("
        "SELECT candidate.*,previous.*,CASE WHEN candidate.record_id=ANY(%s::uuid[]) THEN -1 "
        "WHEN readiness.payload->>'outcome'='pre_launch' "
        "AND (readiness.payload->>'valid_until')::timestamptz<=%s THEN 0 "
        "WHEN previous.checked_at IS NULL THEN 1 ELSE 2 END AS priority "
        "FROM current_businesses candidate LEFT JOIN LATERAL "
        "(SELECT recorded_at AS checked_at,payload->>'outcome' AS last_outcome,"
        "payload->'reasons' AS last_reasons,payload->>'captured_site_count' AS last_captures "
        "FROM audit_events WHERE entity_id=candidate.business_id "
        "AND action IN ('discovery.identity_checked','discovery.identity_reused') "
        "ORDER BY recorded_at DESC,id DESC LIMIT 1) "
        "previous ON true "
        "LEFT JOIN LATERAL (SELECT payload FROM audit_events "
        "WHERE entity_id=candidate.business_id AND action='discovery.website_readiness_checked' "
        "ORDER BY recorded_at DESC,id DESC LIMIT 1) readiness ON true "
        "WHERE (registry_website OR registry_phone) AND NOT EXISTS (SELECT 1 FROM jobs j "
        "WHERE j.job_type='identity_resolve' AND j.entity_id=candidate.business_id AND "
        "j.extensions->>'identity.recipe_sha256'=%s AND "
        "j.extensions->>'identity.source_record_id'=candidate.record_id::text "
        "AND (j.status IN ('pending','running') OR j.created_at>=%s)) "
        "), lanes AS (SELECT *,row_number() OVER (PARTITION BY priority,registry_website "
        "ORDER BY COALESCE((NOT registry_website AND last_outcome='unresolved' "
        "AND last_captures='0'),false) DESC,COALESCE((NOT registry_website "
        "AND last_outcome='unresolved' AND last_reasons ? "
        "'no_first_party_registry_phone_and_owned_name_match'),false) DESC,"
        "checked_at ASC NULLS FIRST,canonical_name,business_id) AS position FROM eligible), "
        "admissible AS (SELECT *,row_number() OVER (PARTITION BY registry_website "
        "ORDER BY priority,position) AS lane_position FROM lanes) "
        "SELECT record_id,business_id FROM admissible WHERE lane_position<=CASE "
        "WHEN registry_website THEN %s ELSE %s END ORDER BY priority,position+CASE "
        "WHEN registry_website THEN %s ELSE %s END,registry_website,canonical_name,business_id "
        "LIMIT %s",
        (
            countries,
            list(preferred_records),
            now,
            recipe_sha256,
            now - timedelta(days=1),
            site_slots,
            search_slots,
            occupied["sites"],
            occupied["n"] - occupied["sites"],
            limit,
        ),
    ).fetchall()
    ids = []
    for candidate in candidates:
        try:
            row = registry_record(conn, candidate["record_id"])
        except ValueError:
            continue
        packet = IdentityInput(
            business_id=row["business_id"],
            source_record_id=row["source_record_id"],
            source_fields_sha256=hashlib.sha256(canonical(row["fields"])).hexdigest(),
            business_identity_revision=row["identity_revision"],
            recipe_sha256=recipe_sha256,
            refresh_day=now.date(),
            directory_hint=(directory_hints or {}).get(row["source_record_id"]),
        )
        payload = store.put(
            io.BytesIO(canonical(packet.model_dump(mode="json"))), max_bytes=64 << 10
        )
        ids.append(
            JobQueue(conn).enqueue(
                JobEnvelope(
                    schema_version="1.0",
                    job_id=uuid4(),
                    job_type="identity_resolve",
                    entity_id=row["business_id"],
                    payload_ref=payload.ref,
                    input_fingerprint=job_fingerprint(
                        "identity_resolve",
                        payload.ref,
                        payload.sha256,
                        recipe_sha256,
                        entity_id=row["business_id"],
                    ),
                    available_at=datetime.now(UTC),
                    extensions={
                        "identity.recipe_sha256": recipe_sha256,
                        "identity.source_record_id": str(row["source_record_id"]),
                        "identity.refresh_day": now.date().isoformat(),
                    },
                ),
                max_attempts=20,
            )
        )
    return ids


def capture_artifact(report):
    if report.get("status") != "captured":
        return None
    capture = report["capture"]["capture"]
    raw = capture["artifact"]
    key = canonical([raw["sha256"], capture["source_url"], capture["captured_at"]]).decode()
    return EvidenceArtifact(
        artifact_id=uuid5(NAMESPACE, "identity-capture:" + key),
        sha256=raw["sha256"],
        path=f"sha256/{raw['sha256'][:2]}/{raw['sha256']}",
        source_url=capture["source_url"],
        captured_at=capture["captured_at"],
        mime_type=capture["mime_type"],
        byte_count=raw["byte_count"],
    )


def capture_site(binary, root, environment, folder, url, budget, store, policy_url, number):
    max_pages = load_config(root / "config/runtime.toml").limits.domain_stages[-1]
    domain = host(url)
    origins = [
        f"{scheme}://{prefix}{domain}" for scheme in ("https", "http") for prefix in ("", "www.")
    ]
    packet = {
        "version": "web-capture-input-v2",
        "url": url,
        "max_pages": max_pages,
        "refresh_utc": datetime.now(UTC).date().isoformat(),
        "approval": {
            "rule": "registry-identity-public-research-v1",
            "evidence_url": policy_url,
            "origins": origins,
            "valid_until": (datetime.now(UTC) + timedelta(days=1)).isoformat(),
        },
    }
    path = folder / f"web-input-{number}.json"
    path.write_bytes(canonical(packet))
    path.chmod(0o600)
    result, _, _ = _stage(
        binary,
        root,
        environment,
        folder,
        f"web-{number}",
        [
            "--web-capture",
            str(path),
            "--budget-id",
            str(budget),
            "--artifacts",
            str(store_path(environment)),
        ],
    )
    return result, capture_artifact(result)


def store_path(environment):
    return Path(environment["BIZDAR_RESEARCH_ARTIFACTS"])


def contact_pages(body, url):
    from bs4 import BeautifulSoup

    soup = BeautifulSoup(body, "html.parser")
    links = []
    for anchor in soup.find_all("a", href=True, limit=1000):
        try:
            target = urljoin(url, anchor["href"])
            parts = urlsplit(target)
        except (ValueError, TypeError):
            continue
        label = anchor.get_text(" ", strip=True).lower()
        if (
            parts.scheme not in {"https", "http"}
            or parts.fragment
            or parts.query
            or host(target) != host(url)
            or any(
                word in parts.path.lower()
                for word in (
                    "logout",
                    "signout",
                    "delete",
                    "unsubscribe",
                    "checkout",
                    "payment",
                    "reset",
                )
            )
        ):
            continue
        if (
            any(word in label or word in parts.path.lower() for word in ("contact", "about"))
            and target != url
            and target not in links
        ):
            links.append(target)
        if len(links) == 2:
            break
    return links


def retain_artifacts(conn, artifacts):
    """Keep original capture metadata; callers fence the owning job transaction."""
    for artifact in artifacts:
        conn.execute(
            "INSERT INTO evidence_artifacts(id,sha256,path,source_url,mime_type,byte_count,"
            "captured_at,expires_at) VALUES (%s,%s,%s,%s,%s,%s,%s,%s) "
            "ON CONFLICT(sha256,source_url,captured_at) DO NOTHING",
            (
                artifact.artifact_id,
                artifact.sha256,
                artifact.path,
                str(artifact.source_url),
                artifact.mime_type,
                artifact.byte_count,
                artifact.captured_at,
                artifact.captured_at + timedelta(days=7),
            ),
        )


def publish_identity(conn, store, claim, packet, row, result, artifacts, *, presence_context=None):
    from bizdar.discovery.readiness import record

    directory_gap = False
    if result.get("outcome") == "verified":
        selected = result["identity"]
        capture = next(
            (a for a in artifacts if str(a.artifact_id) == selected.get("site_artifact_id")), None
        )
        if capture is None:
            raise ValueError("verified identity lacks its exact captured source")
        replayed = verify_site_identity(
            business_id=packet.business_id,
            source_record_id=packet.source_record_id,
            registry_artifact_id=UUID(row["fields"]["evidence_artifact_id"]),
            name=row["canonical_name"],
            country=row["country"],
            phone=row["fields"]["normalized"].get("business_phone", ""),
            artifact=capture,
            body=store.read(capture.sha256, max_bytes=2 << 20),
            registry_website=row["fields"]["normalized"].get("website"),
            policy_version=selected.get("version", "registry-site-identity-v1"),
        )
        if replayed.outcome != "verified" or replayed.model_dump(mode="json") != selected:
            raise ValueError("verified identity does not replay from registry and capture")
    if result.get("presence") is not None:
        from bizdar.discovery.presence import validate

        if presence_context is None or result.get("outcome") != "unresolved":
            raise ValueError("presence proof needs its original search replay context")
        root, binary, artifact_root, folder = presence_context
        replayed = validate(
            conn, store, row, result["presence_searches"], root, binary, artifact_root, folder
        )
        if replayed is None or replayed != result["presence"]:
            raise ValueError("presence proof does not replay")
    body = canonical(result)
    saved = store.put(io.BytesIO(body), max_bytes=256 << 10)
    with conn.transaction():
        conn.execute("SELECT bizdar_heartbeat_job(%s,%s,180)", (claim.job_id, claim.lease_token))
        conn.execute(
            "SELECT pg_advisory_xact_lock(hashtext(current_database()),hashtext("
            "(SELECT n.nspname FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace "
            "WHERE c.oid='businesses'::regclass)||':business-ancestry'))"
        )
        # Lock the canonical identity and source policy through publication.
        conn.execute("SELECT id FROM source_registry WHERE id=%s FOR SHARE", (row["source_id"],))
        conn.execute("SELECT id FROM businesses WHERE id=%s FOR SHARE", (packet.business_id,))
        current = registry_record(conn, packet.source_record_id)
        if (
            current["identity_revision"] != packet.business_identity_revision
            or hashlib.sha256(canonical(current["fields"])).hexdigest()
            != packet.source_fields_sha256
        ):
            raise ValueError("identity inputs changed during research")
        if (
            result.get("outcome") == "verified"
            and conn.execute(
                "SELECT bizdar_is_suppressed(%s,NULL,%s,NULL) AS blocked",
                (packet.business_id, host(result["identity"]["website_url"])),
            ).fetchone()["blocked"]
        ):
            raise ValueError("identity domain is suppressed")
        retain_artifacts(conn, artifacts)
        _audit(
            conn,
            packet.business_id,
            "discovery.identity_checked",
            {
                "version": POLICY,
                "outcome": result["outcome"],
                "canonical_name": row["canonical_name"],
                "source_record_id": str(packet.source_record_id),
                "source_fields_sha256": packet.source_fields_sha256,
                "business_identity_revision": packet.business_identity_revision,
                "result_ref": saved.ref,
                "identity": result.get("identity"),
                "reasons": result.get("reasons", []),
                "recipe_sha256": packet.recipe_sha256,
                "discovery_method": result.get("discovery_method"),
                "captured_site_count": sum(discovery_site(str(a.source_url)) for a in artifacts),
                "captured_directory_count": sum(
                    not discovery_site(str(a.source_url)) for a in artifacts
                ),
                "presence": result.get("presence"),
            },
            reason="Registry/site identity corroboration; contact permission remains separate",
        )
        conn.execute(
            "SELECT bizdar_finish_job(%s,%s,%s)", (claim.job_id, claim.lease_token, saved.ref)
        )
        if result.get("outcome") == "verified":
            record(conn, store, packet.business_id, saved.ref, capture)
        elif presence_context is not None:
            from bizdar.discovery.directory_presence import record as record_directory

            root, binary, artifact_root, folder = presence_context
            directory_gap = record_directory(
                conn, store, root, binary, artifact_root, folder, packet.business_id, saved.ref
            )
    return dict(result, directory_website_gap=True) if directory_gap else result


def reuse_identity(conn, store, claim, packet):
    """Finish current work from replayed proof without renewing its age or identity head."""
    from bizdar.discovery.readiness import record
    from bizdar.discovery.site_audit import current_identity

    if claim.entity_id != packet.business_id:
        raise ValueError("identity reuse entity mismatch")
    try:
        current_identity(conn, store, packet.business_id)
    except ValueError:
        return None
    with conn.transaction():
        conn.execute(
            "SELECT pg_advisory_xact_lock(hashtext(current_database()),hashtext("
            "(SELECT n.nspname FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace "
            "WHERE c.oid='businesses'::regclass)||':business-ancestry'))"
        )
        row = registry_record(conn, packet.source_record_id)
        conn.execute("SELECT id FROM source_registry WHERE id=%s FOR SHARE", (row["source_id"],))
        conn.execute("SELECT id FROM businesses WHERE id=%s FOR SHARE", (packet.business_id,))
        try:
            identity = current_identity(conn, store, packet.business_id)
        except ValueError:
            return None
        if (
            identity.row["source_record_id"] != packet.source_record_id
            or identity.row["identity_revision"] != packet.business_identity_revision
            or hashlib.sha256(canonical(identity.row["fields"])).hexdigest()
            != packet.source_fields_sha256
        ):
            return None
        # Pre-launch leads have a one-day evidence lifetime. A still-valid
        # seven-day identity must not keep replaying that older homepage and
        # prevent a real recapture after the lead expires.
        if identity.artifact.captured_at <= datetime.now(UTC) - timedelta(days=1):
            from bizdar.discovery.readiness import evaluate

            if evaluate(identity.artifact, identity.body) is not None:
                return None
        reference = identity.payload["result_ref"]
        # Use the shared fenced primitive inside this publication transaction.
        # No new identity_checked event is written: downstream proof references
        # and the original capture/expiry must remain unchanged.
        conn.execute(
            "SELECT bizdar_finish_job(%s,%s,%s)", (claim.job_id, claim.lease_token, reference)
        )
        record(conn, store, packet.business_id, reference, identity.artifact)
        _audit(
            conn,
            packet.business_id,
            "discovery.identity_reused",
            {
                "job_id": str(claim.job_id),
                "recipe_sha256": packet.recipe_sha256,
                "result_ref": reference,
                "site_artifact_id": str(identity.artifact.artifact_id),
                "captured_at": identity.artifact.captured_at.isoformat(),
            },
            reason="Current registry/site identity replayed; no new capture or expiry renewal",
        )
    return {
        "outcome": "verified",
        "business_id": str(packet.business_id),
        "reused_identity_ref": reference,
        "identity": identity.payload["identity"],
    }


def search_query(
    conn, store, root, binary, environment, folder, request, business_id, budget, label
):
    from bizdar.discovery.search_cache import retain_search, retained_search

    cached = retained_search(
        conn, store, root, binary, store_path(environment), folder, request, business_id
    )
    if cached is not None:
        return cached, True
    deferred = SEARCH_COOLDOWNS.deferred(root, environment, request)
    if deferred is not None:
        return deferred, False
    path = folder / f"{label}-input.json"
    path.write_bytes(canonical(request))
    path.chmod(0o600)
    require_acquisition_budget(
        conn,
        budget,
        kind="search",
        requests=len(request["engines"]),
        byte_allowance=search_allowance(
            len(request["engines"]),
            version=EXA_VERSION if request["version"] == "anonymous-exa-search-v1" else VERSION,
        ),
    )
    report, _, _ = _stage(
        binary,
        root,
        environment,
        folder,
        label,
        [
            "--search",
            str(path),
            "--budget-id",
            str(budget),
            "--artifacts",
            str(store_path(environment)),
        ],
    )
    if report.get("status") == "deferred":
        SEARCH_COOLDOWNS.remember(root, environment, request, report)
        return report, False
    if report.get("status") != "captured":
        raise OSError("search unavailable")
    retain_search(conn, store, root, binary, store_path(environment), folder, request, report)
    return report, False


def complete_directory_search(
    conn,
    store,
    root,
    binary,
    environment,
    folder,
    budget,
    business_id,
    claim,
    artifact,
    request,
    report,
):
    """Finish a directory countersearch across independent provider windows.

    A held second provider leaves the job pending at its actual deadline. Keep
    the already captured listing so retry neither refetches nor renews its age.
    """
    if request["engines"] not in (["brave"], ["duckduckgo"], ["exa"]) or (
        report.get("unresponsive_engines") != []
    ):
        return None
    with conn.transaction():
        conn.execute("SELECT bizdar_heartbeat_job(%s,%s,180)", (claim.job_id, claim.lease_token))
        retain_artifacts(conn, [artifact])
    other = "duckduckgo" if request["engines"] == ["brave"] else "brave"
    selected = dict(request, engines=[other])
    if request["engines"] == ["exa"]:
        selected.update(
            version="local-business-search-v1", origin=environment["BIZDAR_SEARCH_ORIGIN"]
        )
    supplemental, _ = search_query(
        conn,
        store,
        root,
        binary,
        environment,
        folder,
        selected,
        business_id,
        budget,
        "directory-countersearch-" + other,
    )
    if supplemental.get("status") == "deferred":
        until = datetime.fromisoformat(supplemental["available_at"].replace("Z", "+00:00"))
        if request["engines"] == ["brave"]:
            alternate = {
                **request,
                "version": "anonymous-exa-search-v1",
                "origin": "https://mcp.exa.ai",
                "engines": ["exa"],
            }
            try:
                exa, _ = search_query(
                    conn,
                    store,
                    root,
                    binary,
                    environment,
                    folder,
                    alternate,
                    business_id,
                    budget,
                    "directory-countersearch-exa",
                )
            except (OSError, AcquisitionReportUnavailable):
                pass
            else:
                if exa.get("status") == "captured" and exa.get("unresponsive_engines") == []:
                    return [
                        {"request": request, "report": report},
                        {"request": alternate, "report": exa},
                    ]
                if exa.get("status") == "deferred":
                    until = min(
                        until, datetime.fromisoformat(exa["available_at"].replace("Z", "+00:00"))
                    )
        JobQueue(conn).fail(
            claim.job_id,
            claim.lease_token,
            kind="search_egress_cooldown",
            retryable=True,
            available_at=until,
        )
        return {"outcome": "deferred", "available_at": until.isoformat()}
    return [{"request": request, "report": report}, {"request": selected, "report": supplemental}]


def identity_search(
    conn,
    store,
    root,
    binary,
    environment,
    folder,
    request,
    business_id,
    budget,
    *,
    allow_exa=False,
    label="search",
):
    """Find sites through a ready provider without weakening negative evidence.

    Every dispatched request still uses Go admission, accounting and immutable
    cache replay. Presence qualification independently requires the full pair.
    """

    def search(selected, label):
        return search_query(
            conn, store, root, binary, environment, folder, selected, business_id, budget, label
        )

    report, cached = search(request, label)
    if report.get("status") != "deferred" or request["engines"] != ["brave", "duckduckgo"]:
        return report, cached, request
    deadlines = [datetime.fromisoformat(report["available_at"].replace("Z", "+00:00"))]
    for engine in ("duckduckgo", "brave"):
        selected = dict(request, engines=[engine])
        fallback, cached = search(selected, label + "-" + engine)
        if fallback.get("status") == "captured":
            return fallback, cached, selected
        if fallback.get("status") == "deferred":
            deadlines.append(
                datetime.fromisoformat(fallback["available_at"].replace("Z", "+00:00"))
            )
    if allow_exa:
        selected = {
            **request,
            "version": "anonymous-exa-search-v1",
            "origin": "https://mcp.exa.ai",
            "engines": ["exa"],
        }
        try:
            fallback, cached = search(selected, label + "-exa")
        except (OSError, AcquisitionReportUnavailable):
            # A failed optional provider does not erase existing host deadlines.
            pass
        else:
            if fallback.get("status") == "captured":
                return fallback, cached, selected
            if fallback.get("status") == "deferred":
                deadlines.append(
                    datetime.fromisoformat(fallback["available_at"].replace("Z", "+00:00"))
                )
    # This schedules another discovery attempt when either provider may work.
    # The original Go reports and all actual host deadlines remain unchanged.
    return {**report, "available_at": min(deadlines).isoformat()}, False, request


def research_once(dsn, root, binary, environment, store, budget, recipe_sha256):
    store.check_capacity(max_bytes=8 << 20)
    with connect(dsn) as conn:
        queue = JobQueue(conn)
        claim = queue.claim("identity-research", lease_seconds=180, job_types=["identity_resolve"])
        if claim is None:
            return None
        try:
            packet = IdentityInput.model_validate_json(
                store.read(claim.payload_ref.removeprefix("urn:sha256:"), max_bytes=64 << 10)
            )
            if packet.business_id != claim.entity_id:
                raise ValueError("identity entity changed")
            expected = job_fingerprint(
                "identity_resolve",
                claim.payload_ref,
                claim.payload_ref.removeprefix("urn:sha256:"),
                packet.recipe_sha256,
                entity_id=claim.entity_id,
            )
            if expected != claim.input_fingerprint:
                raise ValueError("identity job fingerprint mismatch")
            if packet.recipe_sha256 != recipe_sha256:
                queue.fail(
                    claim.job_id,
                    claim.lease_token,
                    kind="identity_recipe_superseded",
                    retryable=False,
                    available_at=datetime.now(UTC),
                )
                return {"outcome": "superseded", "business_id": str(claim.entity_id)}
            row = registry_record(conn, packet.source_record_id)
            if (
                row["business_id"] != packet.business_id
                or row["identity_revision"] != packet.business_identity_revision
                or hashlib.sha256(canonical(row["fields"])).hexdigest()
                != packet.source_fields_sha256
            ):
                raise ValueError("identity source snapshot changed")
            fields = row["fields"]["normalized"]
            registry_id = UUID(row["fields"]["evidence_artifact_id"])
            store.read(row["fields"]["raw_artifact_sha256"], max_bytes=8 << 20)
            reused = reuse_identity(conn, store, claim, packet)
            if reused is not None:
                return reused
            registry_website = fields.get("website")
            if (
                normalized_phone(fields.get("business_phone", ""), row["country"]) is None
                and not registry_website
            ):
                return publish_identity(
                    conn,
                    store,
                    claim,
                    packet,
                    row,
                    {
                        "version": "identity-research-result-v1",
                        "outcome": "unresolved",
                        "business_id": str(packet.business_id),
                        "canonical_name": row["canonical_name"],
                        "identity": None,
                        "reasons": ["registry_phone_missing_or_unsupported"],
                    },
                    [],
                )
            folder = store_path(environment).parent / "research" / str(claim.job_id)
            folder.mkdir(parents=True, mode=0o700, exist_ok=True)
            aliases = research_names(row["canonical_name"])
            if not aliases:
                return publish_identity(
                    conn,
                    store,
                    claim,
                    packet,
                    row,
                    {
                        "version": "identity-research-result-v1",
                        "outcome": "unresolved",
                        "business_id": str(packet.business_id),
                        "canonical_name": row["canonical_name"],
                        "identity": None,
                        "reasons": ["registry_name_not_searchable"],
                    },
                    [],
                )
            alias = aliases[-1]
            from bizdar.discovery.presence import evaluate as evaluate_presence
            from bizdar.discovery.presence import queries

            presence_queries = queries(row)
            query = (
                presence_queries[0]
                if presence_queries
                else f'"{alias.replace(chr(34), " ")[:350]}" {row["country"]}'
            )
            path = folder / "search-input.json"
            search_request = {
                "version": "local-business-search-v1",
                "origin": environment["BIZDAR_SEARCH_ORIGIN"],
                "query": query,
                "engines": ["brave", "duckduckgo"],
            }
            path.write_bytes(canonical(search_request))
            path.chmod(0o600)
            artifacts = []
            checks = []
            captures = []
            with _LeaseRenewal(dsn, claim, 180) as renewal:
                listing_hint = None
                if packet.directory_hint is not None and not registry_website:
                    from bizdar.discovery.gap_candidates import resolve_hint

                    listing_hint = resolve_hint(
                        conn,
                        store,
                        root,
                        binary,
                        store_path(environment),
                        folder,
                        row,
                        packet.directory_hint,
                    )
                if registry_website:
                    searched = {"candidates": [{"url": registry_website}]}
                    cache_hit = False
                else:
                    searched, cache_hit, search_request = identity_search(
                        conn,
                        store,
                        root,
                        binary,
                        environment,
                        folder,
                        search_request,
                        packet.business_id,
                        budget,
                        allow_exa=True,
                    )
                    if searched.get("status") == "deferred":
                        until = datetime.fromisoformat(
                            searched["available_at"].replace("Z", "+00:00")
                        )
                        queue.fail(
                            claim.job_id,
                            claim.lease_token,
                            kind="search_egress_cooldown",
                            retryable=True,
                            available_at=until,
                        )
                        return {"outcome": "deferred", "available_at": until.isoformat()}
                presence_searches = []
                candidates = list(searched.get("candidates", []))
                website_links = []
                capture_results = []
                trusted_urls = {registry_website} if registry_website else set()
                directory_artifact = None
                declared = None
                if presence_queries and not registry_website:
                    from bizdar.discovery.directory_presence import capture_listing
                    from bizdar.discovery.site_hints import website_hints

                    capture_results = search_results(store, searched)
                    website_links = website_hints(row, capture_results)
                    trusted_urls.update(link["url"] for link in website_links)
                    candidates = [*website_links, *candidates]
                    directory_capture = None
                    if not website_links:
                        directory_artifact, declared, directory_capture = capture_listing(
                            conn,
                            store,
                            root,
                            binary,
                            environment,
                            folder,
                            budget,
                            row,
                            search_request,
                            searched,
                            listing_hint=listing_hint,
                        )
                    if directory_capture is not None:
                        captures.append(directory_capture)
                    if directory_artifact is not None:
                        artifacts.append(directory_artifact)
                    if declared and declared["state"] == "website":
                        candidates.insert(0, {"url": declared["url"]})
                        trusted_urls.add(declared["url"])
                    presence_searches.append({"request": search_request, "report": searched})
                    if (
                        not (declared and declared["state"] in {"missing", "website"})
                        and not website_links
                        and candidates
                        and searched.get("unresponsive_engines") == []
                        and search_request["engines"] != ["exa"]
                        and all(
                            not discovery_site(candidate["url"], title=candidate.get("title", ""))
                            for candidate in candidates
                        )
                    ):
                        phone_request = dict(search_request, query=presence_queries[1])
                        phone_search, _ = search_query(
                            conn,
                            store,
                            root,
                            binary,
                            environment,
                            folder,
                            phone_request,
                            packet.business_id,
                            budget,
                            "phone-search",
                        )
                        if phone_search.get("status") == "deferred":
                            until = datetime.fromisoformat(
                                phone_search["available_at"].replace("Z", "+00:00")
                            )
                            queue.fail(
                                claim.job_id,
                                claim.lease_token,
                                kind="search_egress_cooldown",
                                retryable=True,
                                available_at=until,
                            )
                            return {"outcome": "deferred", "available_at": until.isoformat()}
                        if phone_search.get("status") == "captured":
                            presence_searches.append(
                                {"request": phone_request, "report": phone_search}
                            )
                            candidates.extend(phone_search.get("candidates", []))
                            capture_results.extend(search_results(store, phone_search))
                        # A secondary search failure never becomes negative evidence.
                seen = set()
                visited_urls = set()
                matched = None
                for candidate in select_captures(
                    row, candidates, capture_results, trusted_urls=trusted_urls
                ):
                    url = candidate["url"]
                    if (
                        not discovery_site(url, title=candidate.get("title", ""))
                        or host(url) in seen
                    ):
                        continue
                    seen.add(host(url))
                    if len(seen) > 3:
                        break
                    pending = [url]
                    for _ in range(3):
                        if not pending:
                            break
                        url = pending.pop(0)
                        if url in visited_urls:
                            continue
                        visited_urls.add(url)
                        require_acquisition_budget(
                            conn, budget, kind="html", requests=1, byte_allowance=(2 << 20) + 1
                        )
                        capture, artifact = capture_site(
                            binary,
                            root,
                            environment,
                            folder,
                            url,
                            budget,
                            store,
                            row["base_url"],
                            len(captures),
                        )
                        captures.append(
                            {
                                "url": url,
                                "status": capture.get("status"),
                                "input_ref": capture.get("input_ref"),
                            }
                        )
                        if artifact is None:
                            continue
                        artifacts.append(artifact)
                        visited_urls.add(str(artifact.source_url))
                        body = store.read(artifact.sha256, max_bytes=2 << 20)
                        check = verify_site_identity(
                            business_id=packet.business_id,
                            source_record_id=packet.source_record_id,
                            registry_artifact_id=registry_id,
                            name=row["canonical_name"],
                            country=row["country"],
                            phone=fields.get("business_phone", ""),
                            artifact=artifact,
                            body=body,
                            registry_website=registry_website,
                        )
                        checks.append(check.model_dump(mode="json"))
                        if check.outcome == "verified":
                            matched = check
                            break
                        if not discovery_site(str(artifact.source_url)) or (
                            candidate["url"] not in trusted_urls
                            and "no_matching_first_party_ownership_declaration" in check.reasons
                        ):
                            # A publisher/unrelated site's Contact page is not
                            # another route to this business's phone. Keep its
                            # search result as counterevidence, but stop crawling.
                            break
                        if len(pending) == 0:
                            pending.extend(
                                link
                                for link in contact_pages(body, str(artifact.source_url))
                                if link not in visited_urls
                            )
                    if matched is not None:
                        break
                directory_searches = None
                if matched is None and declared and declared["state"] == "missing":
                    directory_searches = complete_directory_search(
                        conn,
                        store,
                        root,
                        binary,
                        environment,
                        folder,
                        budget,
                        packet.business_id,
                        claim,
                        directory_artifact,
                        search_request,
                        searched,
                    )
                    if isinstance(directory_searches, dict):
                        return directory_searches
                if renewal.lost.is_set():
                    raise StaleLeaseError("identity lease renewal lost")
                result = {
                    "version": "identity-research-result-v1",
                    "outcome": "verified" if matched else "unresolved",
                    "business_id": str(packet.business_id),
                    "canonical_name": row["canonical_name"],
                    "source_record_id": str(packet.source_record_id),
                    "source_fields_sha256": packet.source_fields_sha256,
                    "business_identity_revision": packet.business_identity_revision,
                    "recipe_sha256": packet.recipe_sha256,
                    "search_ref": searched.get("artifact"),
                    "search_input_ref": searched.get("input_ref"),
                    "search_unresponsive_engines": searched.get("unresponsive_engines"),
                    "search_engines": search_request["engines"],
                    "search_cache_hit": cache_hit,
                    "discovery_method": "registry_website" if registry_website else "search",
                    "captures": captures,
                    "checks": checks,
                    "identity": matched.model_dump(mode="json") if matched else None,
                    "reasons": []
                    if matched
                    else ["no_first_party_registry_phone_and_owned_name_match"],
                    "checked_at": datetime.now(UTC).isoformat(),
                }
                if website_links:
                    result["website_link_hints"] = website_links
                if directory_artifact is not None:
                    result["directory_artifact_id"] = str(directory_artifact.artifact_id)
                if directory_searches is not None:
                    result["directory_searches"] = directory_searches
                proof = None if matched else evaluate_presence(row, presence_searches, store)
                if proof is not None:
                    result.update(presence=proof, presence_searches=presence_searches)
                return publish_identity(
                    conn,
                    store,
                    claim,
                    packet,
                    row,
                    result,
                    artifacts,
                    presence_context=(root, binary, store_path(environment), folder),
                )
        except AcquisitionBudgetHeld as hold:
            queue.fail(
                claim.job_id,
                claim.lease_token,
                kind="acquisition_budget_held",
                retryable=True,
                available_at=hold.available_at,
            )
            return {
                "outcome": "budget_held",
                "available_at": hold.available_at.isoformat(),
                "business_id": str(claim.entity_id),
            }
        except StaleLeaseError:
            raise
        except (ValueError, OSError, psycopg.DatabaseError, AcquisitionReportUnavailable) as error:
            transient = isinstance(
                error, (OSError, psycopg.OperationalError, AcquisitionReportUnavailable)
            )
            queue.fail(
                claim.job_id,
                claim.lease_token,
                kind="identity_transport_unavailable" if transient else "invalid_identity_inputs",
                retryable=transient,
                available_at=datetime.now(UTC) + timedelta(minutes=5),
            )
            return {
                "outcome": "retry" if transient else "rejected",
                "business_id": str(claim.entity_id),
                "error_type": type(error).__name__,
            }


def research(
    root: Path,
    runtime_root: Path,
    *,
    businesses=6,
    wait=True,
    ram_gb=16,
    workers=8,
    io_budget=None,
    on_result=None,
):
    if not 1 <= businesses <= 50:
        raise ValueError("research batch must contain 1..50 businesses")
    parallel_plan(ram_gb, workers)
    root, runtime_root = root.resolve(), runtime_root.resolve()
    config = load_config(root / "config/runtime.toml")
    artifacts = runtime_root / config.data_directory / "artifacts"
    environment = {
        **os.environ,
        **service_environment(runtime_root),
        "BIZDAR_STORAGE_MIN_FREE_BYTES": str(config.storage.min_free_bytes),
        "BIZDAR_STORAGE_MIN_FREE_RATIO": str(config.storage.min_free_ratio),
        "BIZDAR_EGRESS_STATE_DIR": str(runtime_root / config.data_directory / "egress"),
        "BIZDAR_RESEARCH_ARTIFACTS": str(artifacts),
        "BIZDAR_SEARCH_ORIGIN": config.search.base_url.rstrip("/"),
    }
    policy = StoragePolicy(config.storage.min_free_bytes, config.storage.min_free_ratio)
    binary = crawler_binary(root)
    recipe_sha256 = recipe(root, binary)
    mission = strict_json((root / "config/discovery/mission.v1.json").read_text())
    with (
        connect(environment["BIZDAR_DATABASE_URL"]) as conn,
        ArtifactStore(artifacts, storage_policy=policy) as store,
    ):
        store.check_capacity(max_bytes=8 << 20)
        if not conn.execute(
            "SELECT pg_try_advisory_lock(hashtext('bizdar.identity_research'),"
            "hashtext(current_database())) AS acquired"
        ).fetchone()["acquired"]:
            raise RuntimeError("identity research is already active")
        budget = daily_budget(conn, "automatic-discovery", config.limits)
        queue = JobQueue(conn)
        queue.reap_expired()
        from bizdar.discovery.gap_candidates import discover

        gap_folder = runtime_root / config.data_directory / "discovery" / "gap-candidates"
        gap_folder.mkdir(parents=True, exist_ok=True, mode=0o700)
        occupied = conn.execute(
            "SELECT count(*) AS n FROM jobs WHERE job_type='identity_resolve' "
            "AND status IN ('pending','running') AND extensions->>'identity.recipe_sha256'=%s",
            (recipe_sha256,),
        ).fetchone()["n"]
        preferred = discover(
            conn,
            store,
            root,
            binary,
            environment,
            gap_folder,
            budget,
            mission["countries"],
            query_limit=min(2, max(0, businesses * 2 - occupied)),
        )
        ids = enqueue_research(
            conn,
            store,
            recipe_sha256,
            mission["countries"],
            businesses,
            preferred_records=preferred,
            directory_hints=preferred,
            queue_capacity=businesses * 2,
        )
        results = []
        deferred = 0
        superseded = 0
        budget_hold = None
        next_search_at = None

        def work(_):
            # Each thread owns its artifact handle and research_once DB connection.
            with ArtifactStore(artifacts, storage_policy=policy) as worker_store:
                return research_once(
                    environment["BIZDAR_DATABASE_URL"],
                    root,
                    binary,
                    environment,
                    worker_store,
                    budget,
                    recipe_sha256,
                )

        with BoundedPool(ram_gb, workers, io_budget=io_budget) as pool:
            while len(results) < businesses:
                paused = False

                halt = threading.Event()

                outcomes = pool.imap(
                    work, repeat(None), stop=halt.is_set, limit=lambda: businesses - len(results)
                )
                for outcome in outcomes:
                    if outcome is None:
                        halt.set()
                        continue
                    if outcome["outcome"] == "budget_held":
                        budget_hold = outcome["available_at"]
                        halt.set()
                    elif outcome["outcome"] == "superseded":
                        superseded += 1
                        if superseded >= 100:
                            halt.set()
                    elif outcome["outcome"] == "deferred":
                        deferred += 1
                        paused = True
                        # The claim was rescheduled to its real host deadline.
                        # Drain other ready jobs before waiting: one blocked
                        # search must not strand cached/direct-site work.
                        if deferred >= businesses * 3:
                            halt.set()
                        until = datetime.fromisoformat(outcome["available_at"])
                        next_search_at = min(next_search_at, until) if next_search_at else until
                    else:
                        results.append(outcome)
                        if on_result is not None:
                            on_result(outcome)
                        print(
                            f"Research: {len(results)}/{businesses} {outcome['outcome']}",
                            file=sys.stderr,
                            flush=True,
                        )
                if budget_hold or superseded >= 100 or not paused:
                    break
                if not wait or deferred >= businesses * 3:
                    break
                delay = max(0, min(35, (next_search_at - datetime.now(UTC)).total_seconds() + 0.2))
                print(
                    f"Research: shared search cooldown, waiting {delay:.1f}s",
                    file=sys.stderr,
                    flush=True,
                )
                time.sleep(delay)
                next_search_at = None
            resource_plan = pool.report()
        backlog = conn.execute(
            "SELECT count(*) AS n,min(CASE WHEN status='running' THEN lease_until "
            "ELSE available_at END) AS next_at FROM jobs WHERE job_type='identity_resolve' "
            "AND status IN ('pending','running') AND extensions->>'identity.recipe_sha256'=%s",
            (recipe_sha256,),
        ).fetchone()
        return {
            "parallel": resource_plan,
            "enqueued": len(ids),
            "gap_candidates": len(preferred),
            "processed": len(results),
            "superseded_jobs": superseded,
            "budget_held": budget_hold is not None,
            "budget_available_at": budget_hold,
            "deferred_searches": deferred,
            "next_search_at": next_search_at.isoformat() if next_search_at else None,
            "pending_jobs": backlog["n"],
            "next_work_at": backlog["next_at"].isoformat() if backlog["next_at"] else None,
            "search_cache_hits": sum(bool(r.get("search_cache_hit")) for r in results),
            "verified_sites": sum(r["outcome"] == "verified" for r in results),
            "reused_sites": sum(bool(r.get("reused_identity_ref")) for r in results),
            "newly_corroborated_sites": sum(
                r["outcome"] == "verified" and not r.get("reused_identity_ref") for r in results
            ),
            "qualified_businesses": sum(
                bool(r.get("presence") or r.get("directory_website_gap")) for r in results
            ),
            "results": results,
        }
