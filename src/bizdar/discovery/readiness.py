"""Explicit pre-launch homepages are website-build review leads, not repair faults.

A small page must declare a site-wide placeholder in its title/main headings and
offer no substantive website or external product route. A short, explicit
website-construction notice also qualifies when ordinary body markup carries it.
Identity remains governed by the existing registry/capture policy. This does not
establish buying intent.
"""

import hashlib
import re
from datetime import UTC, datetime, timedelta
from urllib.parse import urljoin, urlsplit

from bs4 import BeautifulSoup

from bizdar.discovery.identity import host, trading_names
from bizdar.discovery.pipeline import _audit

POLICY = "website-readiness-review-v3"
PLACEHOLDER = re.compile(r"\b(?:coming soon|under construction|launching soon)\b", re.I)
BODY_NOTICE = re.compile(
    r"^(?:(?:the|our|this)\s+)?(?:website|web site|site)\s+(?:is\s+)?"
    r"(?:currently\s+)?under construction(?:[.!,:;]\s*.{0,100})?$",
    re.I,
)
CONSTRUCTION_ONLY = re.compile(r"^under construction[.!]?$", re.I)
RETURN_NOTICE = re.compile(r"check back soon for (?:the )?(?:latest )?updates", re.I)
SOCIAL = {"facebook.com", "instagram.com", "linkedin.com", "x.com", "twitter.com"}


def evaluate(artifact, body):
    if len(body) != artifact.byte_count or hashlib.sha256(body).hexdigest() != artifact.sha256:
        raise ValueError("readiness capture checksum differs")
    url = str(artifact.source_url)
    parts = urlsplit(url)
    if parts.path not in {"", "/"} or parts.query or artifact.mime_type != "text/html":
        return None
    soup = BeautifulSoup(body, "html.parser")
    # An embedded product, app control or form can provide an operating service
    # despite a pre-launch heading. Keep these cases out of automatic leads.
    if soup.find(["form", "button", "iframe"]) or soup.select("[onclick],[role='button']"):
        return None
    offered_links = [a.get("href") for a in soup.find_all("a", href=True)]
    for node in soup.select("script,style,noscript,[hidden],[aria-hidden='true']"):
        node.decompose()
    text = re.sub(r"\s+", " ", soup.get_text(" ", strip=True))
    if not 20 <= len(text) <= 1200:
        return None
    headings = [re.sub(r"\s+", " ", n.get_text(" ", strip=True)) for n in soup.select("title,h1")]
    signals = [h for h in headings if len(h) <= 180 and PLACEHOLDER.search(h)]
    if not signals and len(text) <= 300:
        # This fallback needs an explicit website declaration or the complete
        # apology/return notice of a placeholder. Generic feature announcements,
        # project construction captions and body-only "coming soon" are not enough.
        returning = "sorry for the inconvenience" in text.casefold() and RETURN_NOTICE.search(text)
        for node in soup.select("p,div,span"):
            notice = re.sub(r"\s+", " ", node.get_text(" ", strip=True))
            if len(notice) <= 180 and (
                BODY_NOTICE.fullmatch(notice) or returning and CONSTRUCTION_ONLY.fullmatch(notice)
            ):
                signals.append(notice)
                break
    if not signals:
        return None
    # Feature announcements and temporary banners on an operating product site
    # cannot qualify. Retain phone/email as ways to review the business.
    for href in offered_links:
        try:
            target = urlsplit(urljoin(url, href))
        except (ValueError, TypeError):
            return None
        if target.scheme in {"tel", "mailto"}:
            continue
        if target.scheme not in {"http", "https"} or target.fragment:
            return None
        if host(target.geturl()) != host(url):
            if not any(
                host(target.geturl()) == d or host(target.geturl()).endswith("." + d)
                for d in SOCIAL
            ):
                return None
        elif target.query or target.path.rstrip("/").lower() not in {
            "",
            "/privacy",
            "/privacy-policy",
            "/terms",
            "/contact",
            "/contact-us",
        }:
            return None
    return {
        "version": POLICY,
        "label": "Placeholder homepage",
        "problem": "homepage_not_launched",
        "quote": signals[0],
        "site_artifact_id": str(artifact.artifact_id),
        "website_url": url,
        "captured_at": artifact.captured_at.isoformat(),
        "valid_until": (artifact.captured_at + timedelta(days=1)).isoformat(),
    }


def record(conn, store, business_id, identity_ref, artifact):
    result = evaluate(artifact, store.read(artifact.sha256, max_bytes=2 << 20))
    result = dict(
        result or {"version": POLICY}, outcome="pre_launch" if result else "no_supported_gap"
    )
    if conn.execute(
        "SELECT 1 FROM audit_events WHERE entity_id=%s AND "
        "action='discovery.website_readiness_checked' AND payload->>'identity_ref'=%s "
        "AND payload->>'version'=%s LIMIT 1",
        (business_id, identity_ref, POLICY),
    ).fetchone():
        return
    _audit(
        conn,
        business_id,
        "discovery.website_readiness_checked",
        dict(result, identity_ref=identity_ref),
        reason="Explicit pre-launch homepage; website build review only; buying intent unknown",
    )


def review_sites(conn, store, *, limit=50):
    from bizdar.discovery.site_audit import current_identity

    rows = conn.execute(
        "WITH latest AS (SELECT DISTINCT ON (entity_id) entity_id,payload "
        "FROM audit_events WHERE action='discovery.identity_checked' "
        "ORDER BY entity_id,recorded_at DESC,id DESC) SELECT a.entity_id FROM latest a "
        "JOIN evidence_artifacts e ON e.id::text=a.payload->'identity'->>'site_artifact_id' "
        "WHERE a.payload->>'outcome'='verified' AND e.expires_at>clock_timestamp() "
        "AND e.captured_at>clock_timestamp()-interval '1 day' "
        "AND NOT EXISTS (SELECT 1 FROM audit_events r "
        "WHERE r.entity_id=a.entity_id AND r.action='discovery.website_readiness_checked' "
        "AND r.payload->>'version'=%s AND r.payload->>'identity_ref'=a.payload->>'result_ref') "
        "ORDER BY e.byte_count,a.entity_id LIMIT %s",
        (POLICY, limit * 4),
    ).fetchall()
    processed = 0
    for row in rows:
        if processed >= limit:
            break
        try:
            with conn.transaction():
                identity = current_identity(conn, store, row["entity_id"])
                record(
                    conn,
                    store,
                    identity.business_id,
                    identity.payload["result_ref"],
                    identity.artifact,
                )
                processed += 1
        except (ValueError, OSError):
            continue
    return {"processed": processed}


def current_reviews(conn, store):
    from bizdar.discovery.site_audit import current_identity

    rows = conn.execute(
        "SELECT DISTINCT ON (entity_id) id,entity_id,payload FROM audit_events "
        "WHERE action='discovery.website_readiness_checked' AND payload->>'outcome'='pre_launch' "
        "AND recorded_at>clock_timestamp()-interval '1 day' "
        "ORDER BY entity_id,recorded_at DESC,id DESC"
    ).fetchall()
    leads = []
    for row in rows:
        try:
            proof = row["payload"]
            if datetime.fromisoformat(proof["valid_until"]) <= datetime.now(UTC):
                continue
            # The workbench's identity diagnostics are a bounded sample. Replay
            # the actual lead directly so a valid result cannot disappear when
            # newer checks fill that sample.
            identity = current_identity(
                conn, store, row["entity_id"], expected_ref=proof["identity_ref"]
            )
            replayed = evaluate(
                identity.artifact, store.read(identity.artifact.sha256, max_bytes=2 << 20)
            )
            if (
                replayed is None
                or dict(replayed, outcome="pre_launch", identity_ref=proof["identity_ref"]) != proof
            ):
                continue
            leads.append(
                {
                    "kind": "website_build_review",
                    "proof_ref": "record:" + str(row["id"]),
                    "business_id": str(identity.business_id),
                    "canonical_name": identity.row["canonical_name"],
                    "display_name": (
                        trading_names(identity.row["canonical_name"])
                        or [identity.row["canonical_name"]]
                    )[0],
                    "country": identity.row["country"],
                    "domain": host(proof["website_url"]),
                    "website_url": proof["website_url"],
                    "quote": proof["quote"],
                    "problem": proof["problem"],
                    "source_artifact_id": proof["site_artifact_id"],
                    "checked_at": proof["captured_at"],
                    "valid_until": proof["valid_until"],
                    "summary": {"label": proof["label"]},
                }
            )
        except (ValueError, OSError, KeyError, TypeError):
            continue
    return sorted(leads, key=lambda lead: (lead["canonical_name"], lead["business_id"]))
