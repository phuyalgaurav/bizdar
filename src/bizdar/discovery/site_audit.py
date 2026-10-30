"""Measured customer-path HTTP checks, independent of model purchase predictions.

Only repeated complete 404/410 responses on a retained first-party link (or the
site home) establish a fault. A 200 establishes reachability, not a working form,
rendered experience, lost revenue, buying intent or permission to make contact.
"""

import hashlib
import io
import os
import re
import threading
import time
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from urllib.parse import unquote, urljoin, urlsplit, urlunsplit
from uuid import UUID, uuid4

from bizdar.contracts.acquisition import EvidenceArtifact
from bizdar.discovery.budget_gate import AcquisitionBudgetHeld, require_acquisition_budget
from bizdar.discovery.identity import host, verify_site_identity
from bizdar.discovery.pipeline import (
    AcquisitionReportUnavailable,
    _audit,
    crawler_binary,
    daily_budget,
)
from bizdar.discovery.preview import canonical, strict_json
from bizdar.discovery.research import capture_artifact, capture_site, registry_record
from bizdar.platform.artifacts import ArtifactStore
from bizdar.platform.config import load_config
from bizdar.platform.database import connect
from bizdar.platform.parallel import BoundedPool, parallel_plan
from bizdar.platform.resources import StoragePolicy
from bizdar.platform.services import service_environment

POLICY = "customer-path-audit-v2"
MAX_REPORT = 64 << 10
UNSAFE_PATH = re.compile(
    r"logout|signout|delete|remove|unsubscribe|checkout|payment|reset|admin|wp-login", re.I
)
ACTION = re.compile(
    r"\b(contact|book(?:ing)?|schedule|appointment|reservation|enquir(?:y|ies)|"
    r"inquir(?:y|ies)|request (?:a )?quote|get (?:a )?quote|free (?:estimate|quote))\b",
    re.I,
)


class AuditNotDispatched(RuntimeError):
    pass


class AuditLineageUnavailable(ValueError):
    """An external redirect cannot establish an owned customer-path observation."""


def safe_target(value, website):
    """Do not follow external, credentialled, destructive or parameterized actions."""
    try:
        parts = urlsplit(value)
        return (
            len(value) <= 2048
            and parts.scheme in {"http", "https"}
            and not (parts.username or parts.password or parts.query or parts.fragment)
            and parts.port in {None, 443 if parts.scheme == "https" else 80}
            and host(value) == host(website)
            and "\\" not in unquote(parts.path)
            and not any(p in {".", ".."} for p in unquote(parts.path).split("/"))
            and not UNSAFE_PATH.search(unquote(parts.path))
        )
    except (ValueError, TypeError):
        return False


URL_EDGE_WHITESPACE = "".join(map(chr, range(33)))
URL_IGNORED_WHITESPACE = str.maketrans("", "", "\t\n\r")


def html_link(value):
    """Apply URL Standard input whitespace handling to an HTML link value.

    This does not decode escaped spaces or remove spaces within a path. The
    resolved URL must still pass the ordinary same-origin and action checks.
    """
    return value.strip(URL_EDGE_WHITESPACE).translate(URL_IGNORED_WHITESPACE)


def customer_paths(artifact, body, website):
    from bs4 import BeautifulSoup

    if len(body) != artifact.byte_count or hashlib.sha256(body).hexdigest() != artifact.sha256:
        raise ValueError("customer path source checksum mismatch")
    if artifact.mime_type.split(";", 1)[0].lower() not in {"text/html", "application/xhtml+xml"}:
        return []
    soup = BeautifulSoup(body, "html.parser")
    # Honor a same-site base; a foreign base cannot turn relative links into
    # apparently first-party endpoints. Absolute first-party links remain usable.
    base = str(artifact.source_url)
    declared = soup.find("base", href=True)
    foreign_base = False
    if declared:
        try:
            proposed = urljoin(base, html_link(declared["href"]))
        except ValueError:
            proposed = ""
        if safe_target(proposed, website):
            base = proposed
        else:
            foreign_base = True
    found = {}
    for anchor in soup.find_all("a", href=True, limit=1000):
        if anchor.has_attr("download") or any(
            p.has_attr("hidden") or str(p.get("aria-hidden", "")).lower() == "true"
            for p in [anchor, *anchor.parents]
            if getattr(p, "attrs", None) is not None
        ):
            continue
        href = anchor["href"]
        if not isinstance(href, str):
            continue
        href = html_link(href)
        label = re.sub(r"\s+", " ", anchor.get_text(" ", strip=True)).strip()
        # A path name alone is insufficient: this must be an offered customer action.
        if not ACTION.search(label) or len(label) > 200:
            continue
        try:
            if foreign_base and not urlsplit(href).scheme:
                continue
            target = urljoin(base, href)
        except ValueError:
            continue
        if not safe_target(target, website) or target == website or target in found:
            continue
        found[target] = {
            "target_url": target,
            "label": label,
            "source_artifact_id": str(artifact.artifact_id),
        }
    return list(found.values())


def direct_contact_options(body):
    """Offered phone/email links are counterevidence, not verified deliverability."""
    from bs4 import BeautifulSoup

    options = set()
    for anchor in BeautifulSoup(body, "html.parser").find_all("a", href=True, limit=1000):
        if any(
            p.has_attr("hidden") or str(p.get("aria-hidden", "")).lower() == "true"
            for p in [anchor, *anchor.parents]
            if getattr(p, "attrs", None) is not None
        ):
            continue
        value = str(anchor["href"]).strip()
        if value.lower().startswith("mailto:"):
            address = unquote(value[7:].split("?", 1)[0])
            if re.fullmatch(r"[^\s@,;]+@[^\s@,;]+\.[^\s@,;]+", address):
                options.add("mailto:" + address.lower())
        elif value.lower().startswith("tel:"):
            number = re.sub(r"[\s().+-]", "", unquote(value[4:]))
            if re.fullmatch(r"[0-9]{7,15}", number):
                options.add("tel:" + number)
    return options


def unverified_customer_options(body, website):
    """Unvisited external/interactive routes and forms cannot be declared broken."""
    from bs4 import BeautifulSoup

    soup = BeautifulSoup(body, "html.parser")
    options = set()
    for number, form in enumerate(soup.find_all("form", limit=100)):
        if not form.has_attr("hidden") and form.get("role") != "search":
            options.add(f"form:{number}")
    for anchor in soup.find_all("a", href=True, limit=1000):
        if not ACTION.search(anchor.get_text(" ", strip=True)) or anchor.has_attr("download"):
            continue
        href = html_link(str(anchor["href"]))
        if href.lower().startswith(("mailto:", "tel:")):
            continue
        try:
            target = urljoin(website, href)
        except ValueError:
            target = href
        if target == website or not safe_target(target, website):
            options.add(target)
    return options


def assess_customer_journey(paths, offered, contact_options, unverified_options=()):
    """A minor HTTP fault is not a prospect when alternatives work or are unknown."""
    offered = {link["target_url"] for link in offered}
    checked = {p["target_url"]: p for p in paths if p["source_artifact_id"] is not None}
    working = sum(checked[url]["state"] == "http_reachable" for url in offered & checked.keys())
    unchecked = len(offered - checked.keys())
    blocked = (
        bool(offered)
        and not unchecked
        and all(checked[url]["state"] == "confirmed_not_found" for url in offered)
    )
    state = (
        "working_alternative"
        if working
        else "contact_alternative_offered"
        if contact_options
        else "incomplete_checks"
        if unchecked or unverified_options
        else "blocked_customer_journey"
        if blocked
        else "no_supported_blockage"
    )
    return {
        "policy_version": "customer-journey-v1",
        "state": state,
        "offered_paths": len(offered),
        "checked_paths": len(offered & checked.keys()),
        "unchecked_paths": unchecked,
        "working_paths": working,
        "direct_contact_options": len(contact_options),
        "unverified_alternatives": len(unverified_options),
    }


@dataclass(frozen=True)
class IdentitySnapshot:
    business_id: UUID
    payload: dict
    row: dict
    artifact: EvidenceArtifact
    body: bytes


def current_identity(conn, store, business_id, *, expected_ref=None):
    audit = conn.execute(
        "SELECT payload FROM audit_events WHERE action='discovery.identity_checked' "
        "AND entity_id=%s ORDER BY recorded_at DESC,id DESC LIMIT 1",
        (business_id,),
    ).fetchone()
    payload = (audit or {}).get("payload", {})
    if payload.get("outcome") != "verified" or (
        expected_ref is not None and payload.get("result_ref") != expected_ref
    ):
        raise ValueError("a current corroborated identity is required")
    saved_identity = strict_json(
        store.read(payload["result_ref"][11:], max_bytes=256 << 10).decode()
    )
    if (
        saved_identity.get("outcome") != "verified"
        or saved_identity.get("identity") != payload["identity"]
    ):
        raise ValueError("identity audit differs from its immutable result")
    row = registry_record(conn, payload["source_record_id"])
    if (
        row["business_id"] != business_id
        or row["identity_revision"] != payload.get("business_identity_revision")
        or hashlib.sha256(canonical(row["fields"])).hexdigest()
        != payload.get("source_fields_sha256")
        or conn.execute(
            "SELECT bizdar_is_suppressed(%s,NULL,%s,NULL) AS blocked",
            (business_id, host(payload["identity"]["website_url"])),
        ).fetchone()["blocked"]
    ):
        raise ValueError("corroborated identity is stale or suppressed")
    record = conn.execute(
        "SELECT id AS artifact_id,sha256,path,source_url,captured_at,mime_type,byte_count "
        "FROM evidence_artifacts WHERE id=%s AND expires_at>clock_timestamp()",
        (payload["identity"]["site_artifact_id"],),
    ).fetchone()
    if record is None:
        raise ValueError("identity evidence has expired or is unavailable")
    artifact = EvidenceArtifact.model_validate(record)
    body = store.read(artifact.sha256, max_bytes=2 << 20)
    checked = verify_site_identity(
        business_id=business_id,
        source_record_id=row["source_record_id"],
        registry_artifact_id=row["fields"]["evidence_artifact_id"],
        name=row["canonical_name"],
        country=row["country"],
        phone=row["fields"]["normalized"].get("business_phone", ""),
        artifact=artifact,
        body=body,
        registry_website=row["fields"]["normalized"].get("website"),
        policy_version=payload["identity"].get("version", "registry-site-identity-v1"),
    )
    if checked.outcome != "verified" or checked.model_dump(mode="json") != payload["identity"]:
        raise ValueError("identity no longer replays from captured evidence")
    return IdentitySnapshot(business_id, payload, row, artifact, body)


def read_report(store, ref, target, website, *, now):
    if not isinstance(ref, str) or not re.fullmatch(r"urn:sha256:[a-f0-9]{64}", ref):
        raise ValueError("transport report must be content addressed")
    report = strict_json(store.read(ref[11:], max_bytes=MAX_REPORT).decode())
    if report.get("version") != "web-capture-run-v2":
        raise ValueError("unsupported transport report")
    input_ref = report.get("input_ref", "")
    if not re.fullmatch(r"urn:sha256:[a-f0-9]{64}", input_ref):
        raise ValueError("transport report lacks its immutable request")
    request = strict_json(store.read(input_ref[11:], max_bytes=1 << 20).decode())
    if request.get("url") != target or not safe_target(target, website):
        raise ValueError("transport request differs from offered path")
    capture = report.get("capture", {}).get("capture", {})
    hops = capture.get("hops") or []
    observation = {"report_ref": ref, "state": "inconclusive", "http_status": None}
    if not hops:
        return observation, None, None
    if capture.get("requested_url") != target or not all(
        safe_target(h.get("url"), website) for h in hops
    ):
        raise AuditLineageUnavailable("transport report has foreign or mismatched URL lineage")
    try:
        at = datetime.fromisoformat(capture["captured_at"].replace("Z", "+00:00"))
        reservation = str(UUID(hops[-1]["reservation_id"]))
    except (ValueError, KeyError, TypeError):
        return observation, None, None
    if at.tzinfo is None or not now - timedelta(days=1) <= at <= now + timedelta(seconds=60):
        return observation, None, None
    status = hops[-1].get("status")
    observation.update(
        http_status=status,
        captured_at=at.isoformat(),
        reservation_id=reservation,
        final_url=capture.get("source_url"),
    )
    if capture.get("source_url") != hops[-1]["url"]:
        raise ValueError("transport final URL differs from final response")
    if (
        status in {404, 410}
        and report.get("status") == "failed"
        and report.get("error") == f"web HTTP status {status}"
    ):
        observation["state"] = "http_not_found"
    artifact = capture_artifact(report)
    body = None
    if artifact is not None:
        body = store.read(artifact.sha256, max_bytes=2 << 20)
        if len(body) != artifact.byte_count:
            raise ValueError("transport capture size mismatch")
        if status != 200:
            raise ValueError("successful capture has a non-200 response")
        observation["state"] = "http_reachable"
    return observation, artifact, body


def _confirmed_fault(observations):
    return (
        len(observations) == 2
        and all(o["state"] == "http_not_found" for o in observations)
        and observations[0]["reservation_id"] != observations[1]["reservation_id"]
        and observations[0]["final_url"] == observations[1]["final_url"]
        and (
            datetime.fromisoformat(observations[1]["captured_at"])
            - datetime.fromisoformat(observations[0]["captured_at"])
        ).total_seconds()
        >= 2
    )


def entry_link(identity, version):
    website = identity.payload["identity"]["website_url"]
    parts = urlsplit(website)
    home = urlunsplit((parts.scheme, parts.netloc, "/", "", ""))
    label = "Website home"
    if version in {"customer-path-measurements-v2", "customer-path-measurements-v3"}:
        # A Wix account's / endpoint is not the tenant's website. Its retained
        # verified entry may be /site-name or a page beneath it. Check that exact
        # offered page instead of inventing an unrelated account-root failure.
        if host(website).endswith(".wixsite.com") and parts.path.strip("/"):
            if not safe_target(website, website):
                raise ValueError("verified hosted-site entry cannot be safely checked")
            home, label = website, "Verified site page"
    elif version != "customer-path-measurements-v1":
        raise ValueError("unsupported customer path measurements")
    return {"target_url": home, "label": label, "source_artifact_id": None}


def evaluate_measurements(store, identity, measurements, *, now=None, allow_retained=False):
    now = now or datetime.now(UTC)
    website = identity.payload["identity"]["website_url"]
    entry = entry_link(identity, measurements.get("version"))
    home = entry["target_url"]
    if (
        measurements.get("business_id") != str(identity.business_id)
        or measurements.get("identity_ref") != identity.payload["result_ref"]
        or not 1 <= len(measurements.get("pages", [])) <= 3
    ):
        raise ValueError("customer path measurements differ from current identity")
    checked_at = datetime.fromisoformat(measurements["checked_at"])
    permitted_age = timedelta(days=1) if allow_retained else timedelta(minutes=10)
    if checked_at.tzinfo is None or not now - permitted_age <= checked_at <= now + timedelta(
        seconds=60
    ):
        raise ValueError("customer path measurement time is unavailable or stale")
    pages, captures, expected = (
        [],
        [],
        [entry],
    )
    offered = []
    contact_options = direct_contact_options(identity.body)
    unverified_options = unverified_customer_options(identity.body, home)
    for number, page in enumerate(measurements["pages"]):
        if number >= len(expected) or page.get("link") != expected[number]:
            raise ValueError("measured path was not offered by the retained site")
        refs = page.get("report_refs", [])
        if not 1 <= len(refs) <= 2 or len(set(refs)) != len(refs):
            raise ValueError("path requires one or two distinct transport reports")
        observations = []
        for ref in refs:
            observed, artifact, body = read_report(
                store, ref, page["link"]["target_url"], website, now=now
            )
            observations.append(observed)
            if artifact is not None:
                captures.append(artifact)
                if number == 0 and len(observations) == 1:
                    links = customer_paths(artifact, body, home)
                    links += customer_paths(identity.artifact, identity.body, home)
                    offered = links
                    contact_options |= direct_contact_options(body)
                    unverified_options |= unverified_customer_options(body, home)
                    seen = {home}
                    for link in links:
                        if link["target_url"] not in seen:
                            expected.append(link)
                            seen.add(link["target_url"])
                    expected = expected[:3]
        confirmed = _confirmed_fault(observations)
        state = (
            "confirmed_not_found"
            if confirmed
            else (
                "http_reachable"
                if all(o["state"] == "http_reachable" for o in observations)
                else "inconclusive"
            )
        )
        pages.append({**page["link"], "state": state, "observations": observations})
    if len(pages) != len(expected):
        raise ValueError("customer path measurements omit selected paths or counterevidence")
    # Multiple offered links can redirect to one missing endpoint. Count the
    # endpoint once rather than inflating an indicator with navigation aliases.
    faults = len(
        {p["observations"][0]["final_url"] for p in pages if p["state"] == "confirmed_not_found"}
    )
    expires = [now + timedelta(days=1), identity.artifact.captured_at + timedelta(days=7)]
    if identity.row.get("policy_valid_until") is not None:
        expires.append(identity.row["policy_valid_until"])
    expires.extend(
        datetime.fromisoformat(o["captured_at"]) + timedelta(days=1)
        for p in pages
        for o in p["observations"]
        if o.get("captured_at")
    )
    result = {
        "version": POLICY
        if measurements["version"] == "customer-path-measurements-v3"
        else "customer-path-audit-v1",
        "business_id": str(identity.business_id),
        "canonical_name": identity.row["canonical_name"],
        "identity_ref": identity.payload["result_ref"],
        "website_url": website,
        "confirmed_faults": faults,
        "paths": pages,
        "outcome": "confirmed_fault"
        if faults
        else (
            "inconclusive"
            if any(p["state"] == "inconclusive" for p in pages)
            else "no_confirmed_fault"
        ),
        "intent": "unknown",
        "checked_at": measurements["checked_at"],
        "valid_until": min(expires).isoformat(),
        "scope": "HTTP endpoint checks only; forms, rendering, business impact "
        "and buying intent untested",
    }
    if measurements["version"] == "customer-path-measurements-v3":
        result["target_assessment"] = assess_customer_journey(
            pages, offered, contact_options, unverified_options
        )
    return result, captures


def collect_measurements(store, identity, capture, *, cached=None):
    website = identity.payload["identity"]["website_url"]
    entry = entry_link(identity, "customer-path-measurements-v3")
    home = entry["target_url"]
    pending = [entry]
    cached_pages = (
        {
            p["link"]["target_url"]: p.get("report_refs", [])
            for p in (cached or {}).get("pages", [])
            if isinstance(p, dict)
            and isinstance(p.get("link"), dict)
            and isinstance(p["link"].get("target_url"), str)
        }
        if (cached or {}).get("business_id") == str(identity.business_id)
        else {}
    )
    pages = []
    for number, link in enumerate(pending):
        target = link["target_url"]
        refs = cached_pages.get(target, [])
        try:
            observations = (
                [read_report(store, ref, target, website, now=datetime.now(UTC))[0] for ref in refs]
                if 1 <= len(refs) <= 2 and len(set(refs)) == len(refs)
                else []
            )
        except (ValueError, OSError):
            observations = []
        reusable = (
            len(observations) == 1 and observations[0]["state"] == "http_reachable"
        ) or _confirmed_fault(observations)
        if not reusable:
            report = capture(target)
            refs = [store.put(io.BytesIO(canonical(report)), max_bytes=MAX_REPORT).ref]
        observed, artifact, body = read_report(
            store, refs[0], target, website, now=datetime.now(UTC)
        )
        if not reusable and observed["state"] == "http_not_found":
            elapsed = (
                datetime.now(UTC) - datetime.fromisoformat(observed["captured_at"])
            ).total_seconds()
            delay = max(0, 2.05 - elapsed)
            # Response completion times can be closer than dispatch starts when
            # the first response is slower. Keep the confirmation rule intact.
            # Unexpected clock skew remains inconclusive rather than waiting an
            # unbounded interval or manufacturing timestamp separation.
            if delay <= 3:
                time.sleep(delay)
                repeated = capture(target)
                refs.append(store.put(io.BytesIO(canonical(repeated)), max_bytes=MAX_REPORT).ref)
        pages.append({"link": link, "report_refs": refs})
        if number == 0 and artifact is not None:
            links = customer_paths(artifact, body, home)
            links += customer_paths(identity.artifact, identity.body, home)
            seen = {home}
            for candidate in links:
                if candidate["target_url"] not in seen:
                    pending.append(candidate)
                    seen.add(candidate["target_url"])
            del pending[3:]
    return {
        "version": "customer-path-measurements-v3",
        "business_id": str(identity.business_id),
        "identity_ref": identity.payload["result_ref"],
        "checked_at": datetime.now(UTC).isoformat(),
        "pages": pages,
    }


def validate_accounting(conn, store, result):
    # A confirmed fault must also reconcile to completed shared-ledger requests.
    # A held reservation establishes uncertain spending, never a complete HTTP
    # observation. The private collector remains the authority for URL/status.
    accounted = {}
    for page in result["paths"]:
        if page["state"] != "confirmed_not_found":
            continue
        for observation in page["observations"]:
            report = strict_json(
                store.read(observation["report_ref"][11:], max_bytes=MAX_REPORT).decode()
            )
            for hop in report["capture"]["capture"]["hops"]:
                key = UUID(hop["reservation_id"])
                byte_count = hop["body_bytes"]
                if key in accounted and accounted[key] != byte_count:
                    raise ValueError("conflicting transport accounting")
                accounted[key] = byte_count
    if accounted:
        rows = conn.execute(
            "SELECT id,state,requests_used,bytes_used FROM budget_reservations "
            "WHERE id=ANY(%s::uuid[])",
            (list(accounted),),
        ).fetchall()
        if len(rows) != len(accounted) or any(
            r["state"] != "settled"
            or r["requests_used"] != 1
            or r["bytes_used"] != accounted[r["id"]]
            for r in rows
        ):
            raise ValueError("confirmed path fault lacks complete shared-ledger accounting")


def publish_audit(conn, store, identity, measurements, recipe_sha256):
    result, captures = evaluate_measurements(store, identity, measurements)
    validate_accounting(conn, store, result)
    manifest = store.put(io.BytesIO(canonical(measurements)), max_bytes=MAX_REPORT)
    result["measurements_ref"] = manifest.ref
    result["recipe_sha256"] = recipe_sha256
    saved = store.put(io.BytesIO(canonical(result)), max_bytes=256 << 10)
    with conn.transaction():
        conn.execute(
            "SELECT pg_advisory_xact_lock(hashtext(current_database()),hashtext("
            "(SELECT n.nspname FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace "
            "WHERE c.oid='businesses'::regclass)||':business-ancestry'))"
        )
        conn.execute(
            "SELECT id FROM source_registry WHERE id=%s FOR SHARE", (identity.row["source_id"],)
        )
        conn.execute("SELECT id FROM businesses WHERE id=%s FOR SHARE", (identity.business_id,))
        current_identity(conn, store, identity.business_id, expected_ref=result["identity_ref"])
        for artifact in captures:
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
                    artifact.captured_at + timedelta(days=1),
                ),
            )
        _audit(
            conn,
            identity.business_id,
            "discovery.site_audited",
            {
                **result,
                "result_ref": saved.ref,
            },
            reason="Measured public customer-path endpoints; no purchase or contact claim",
        )
    return result


def _audit_candidate(
    candidate, root, environment, artifacts, policy, binary, budget, recipe_sha256
):
    with (
        connect(environment["BIZDAR_DATABASE_URL"]) as conn,
        ArtifactStore(artifacts, storage_policy=policy) as store,
    ):
        try:
            identity = current_identity(conn, store, candidate["entity_id"])
        except ValueError:
            return {"business_id": str(candidate["entity_id"]), "outcome": "identity_held"}
        folder = artifacts.parent / "site-audits" / str(uuid4())
        folder.mkdir(parents=True, mode=0o700)
        count = 0

        def capture(url, folder=folder, policy_url=identity.row["base_url"]):
            nonlocal count
            require_acquisition_budget(
                conn, budget, kind="html", requests=1, byte_allowance=(2 << 20) + 1
            )
            count += 1
            report = capture_site(
                binary,
                root,
                environment,
                folder,
                url,
                budget,
                store,
                policy_url,
                count,
            )[0]
            if not report.get("capture", {}).get("capture", {}).get("hops"):
                raise AuditNotDispatched("No admitted transport observation")
            return report

        previous = conn.execute(
            "SELECT payload->>'measurements_ref' AS ref FROM audit_events "
            "WHERE action='discovery.site_audited' AND entity_id=%s "
            "ORDER BY recorded_at DESC,id DESC LIMIT 1",
            (identity.business_id,),
        ).fetchone()
        cached = None
        if previous and previous["ref"]:
            try:
                cached = strict_json(
                    store.read(previous["ref"][11:], max_bytes=MAX_REPORT).decode()
                )
            except (ValueError, OSError):
                pass
        try:
            measurements = collect_measurements(store, identity, capture, cached=cached)
        except AcquisitionBudgetHeld as hold:
            _audit(
                conn,
                identity.business_id,
                "discovery.site_audit_held",
                {"state": "budget_held", "available_at": hold.available_at.isoformat()},
                reason="Unfunded capture held before dispatch; no new site observation",
            )
            return {
                "outcome": "budget_held",
                "budget_held": True,
            }
        except AcquisitionReportUnavailable:
            _audit(
                conn,
                identity.business_id,
                "discovery.site_audit_held",
                {"state": "transport_report_unavailable"},
                reason="Capture report unavailable; no new observation or expiry renewal",
            )
            return None
        except AuditLineageUnavailable:
            _audit(
                conn,
                identity.business_id,
                "discovery.site_audit_held",
                {"state": "transport_lineage_unavailable"},
                reason="Redirect lineage is outside the verified site; previous proof retained",
            )
            return None
        except AuditNotDispatched:
            _audit(
                conn,
                identity.business_id,
                "discovery.site_audit_held",
                {"state": "transport_not_dispatched"},
                reason="No admitted observation; previous evidence was not replaced",
            )
            return None
        return publish_audit(conn, store, identity, measurements, recipe_sha256)


def audit_candidates(conn, recipe_sha256, limit):
    """Check new identities before replaying old audits under a changed recipe."""
    return conn.execute(
        "WITH latest AS (SELECT DISTINCT ON (entity_id) entity_id,payload,recorded_at "
        "FROM audit_events WHERE action='discovery.identity_checked' "
        "ORDER BY entity_id,recorded_at DESC,id DESC) SELECT entity_id FROM latest i "
        "WHERE payload->>'outcome'='verified' AND NOT EXISTS (SELECT 1 FROM audit_events a "
        "WHERE a.action='discovery.site_audited' AND a.entity_id=i.entity_id "
        "AND a.payload->>'identity_ref'=i.payload->>'result_ref' "
        "AND a.payload->>'recipe_sha256'=%s "
        "AND a.recorded_at>clock_timestamp()-interval '1 day') "
        "ORDER BY NOT EXISTS (SELECT 1 FROM audit_events a "
        "WHERE a.action='discovery.site_audited' AND a.entity_id=i.entity_id "
        "AND a.payload->>'identity_ref'=i.payload->>'result_ref') DESC,"
        "recorded_at DESC,entity_id LIMIT %s",
        (recipe_sha256, limit),
    ).fetchall()


def audit_sites(
    root: Path, runtime_root: Path, *, businesses=6, ram_gb=16, workers=8, io_budget=None
):
    if not 1 <= businesses <= 50:
        raise ValueError("site audit batch must contain 1..50 businesses")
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
    }
    binary = crawler_binary(root)
    recipe_sha256 = hashlib.sha256(
        canonical(
            {
                "policy": POLICY,
                "code": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
                "crawler": hashlib.sha256(binary.read_bytes()).hexdigest(),
                "runtime": hashlib.sha256((root / "config/runtime.toml").read_bytes()).hexdigest(),
            }
        )
    ).hexdigest()
    results = []
    policy = StoragePolicy(config.storage.min_free_bytes, config.storage.min_free_ratio)
    with connect(environment["BIZDAR_DATABASE_URL"]) as conn:
        if not conn.execute(
            "SELECT pg_try_advisory_lock(hashtext('bizdar.customer_path_audit'),"
            "hashtext(current_database())) AS acquired"
        ).fetchone()["acquired"]:
            raise RuntimeError("customer path auditing is already active")
        budget = daily_budget(conn, "automatic-discovery", config.limits)
        candidates = audit_candidates(conn, recipe_sha256, businesses)

        def work(candidate):
            return _audit_candidate(
                candidate, root, environment, artifacts, policy, binary, budget, recipe_sha256
            )

        held = False
        halt = threading.Event()
        with BoundedPool(ram_gb, workers, io_budget=io_budget) as pool:
            for outcome in pool.imap(work, candidates, stop=halt.is_set):
                if outcome and outcome.get("budget_held"):
                    held = True
                    halt.set()
                elif outcome:
                    results.append(outcome)
            resource_plan = pool.report()
    return {
        "parallel": resource_plan,
        "attempted": resource_plan["submitted_tasks"],
        "budget_held": held,
        "processed": len(results),
        "results": results,
        "confirmed_faults": sum(r.get("confirmed_faults", 0) for r in results),
        "qualified_leads": 0,
    }
