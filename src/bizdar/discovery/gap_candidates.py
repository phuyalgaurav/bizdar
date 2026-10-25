"""Prioritize registry businesses suggested by retained explicit-gap searches.

Search snippets only choose what to research next. They never qualify a lead.
The ordinary identity worker still captures the directory's scoped website field
and replays the same complete business-specific counter-search before admission.
"""

import hashlib
import re
from urllib.parse import urlsplit
from uuid import uuid5

from bizdar.discovery.identity import host, name_matches, normalized_phone
from bizdar.discovery.pipeline import NAMESPACE, _audit
from bizdar.discovery.preview import canonical, strict_json

POLICY = "explicit-gap-candidate-discovery-v1"
QUERIES = (
    'site:ibegin.com/directory/ca/ontario "well drilling" "Website URL" "n/a"',
    'site:ibegin.com/directory/ca/ontario plumbing "Website URL" "n/a"',
)
MISSING_WEBSITE = re.compile(
    r"\bwebsite\s+url\s*:\s*(?:n\s*/\s*a|none|no website)(?=\s|$|[·,;])", re.I
)
PHONE = re.compile(r"(?<!\d)\+?\d[\d .()/-]{7,}\d(?!\d)")


def match_candidates(records, results):
    """Only unambiguous registry name/full-phone matches receive priority."""
    preferred = {}
    for hit in results[:1000]:
        url, title, content = (hit.get(k, "") for k in ("url", "title", "content"))
        if not all(isinstance(value, str) for value in (url, title, content)):
            continue
        try:
            parts = urlsplit(url)
        except ValueError:
            continue
        if (
            host(url) != "ibegin.com"
            or parts.scheme != "https"
            or parts.username is not None
            or parts.password is not None
            or parts.query
            or parts.fragment
            or not parts.path.startswith("/directory/ca/")
            or not MISSING_WEBSITE.search(content)
        ):
            continue
        phones = {normalized_phone(m[0], "CA") for m in PHONE.finditer(title + " " + content)} - {
            None
        }
        matches = [
            row
            for row in records
            if row["country"] == "CA"
            and not row["fields"]["normalized"].get("website")
            and normalized_phone(row["fields"]["normalized"].get("business_phone", ""), "CA")
            in phones
            and name_matches(row["canonical_name"], title.replace("&", " and "))
        ]
        if len(matches) == 1:
            preferred[matches[0]["record_id"]] = url
    return preferred


def discover(conn, store, root, binary, environment, folder, budget, countries):
    from bizdar.discovery.research import search_query

    if "CA" not in countries:
        return []
    records = conn.execute(
        "WITH releases AS (SELECT DISTINCT ON(source_id) id FROM source_releases "
        "ORDER BY source_id,captured_at DESC,id DESC) "
        "SELECT r.id AS record_id,b.id AS business_id,b.canonical_name,b.country,r.fields "
        "FROM source_records r JOIN releases l ON l.id=r.source_release_id "
        "JOIN source_releases rel ON rel.id=r.source_release_id "
        "JOIN source_registry s ON s.id=rel.source_id JOIN businesses b ON b.id=r.business_id "
        "WHERE b.country='CA' AND b.operating_state NOT IN ('closed','disputed') "
        "AND s.policy_status='allowed' AND (s.policy_valid_until IS NULL OR "
        "s.policy_valid_until>clock_timestamp()) "
        "AND r.fields->'normalized'->>'business_phone' IS NOT NULL "
        "AND NOT (r.fields->'normalized' ? 'website') "
        "AND COALESCE((SELECT a.payload->>'outcome' FROM audit_events a "
        "WHERE a.entity_id=b.id AND a.action='discovery.identity_checked' "
        "AND a.recorded_at>clock_timestamp()-interval '1 day' "
        "ORDER BY a.recorded_at DESC,a.id DESC LIMIT 1),'')<>'verified' "
        "ORDER BY b.id LIMIT 5000"
    ).fetchall()
    if not records:
        return []
    preferred = set()
    for query in QUERIES:
        request = {
            "version": "local-business-search-v1",
            "origin": environment["BIZDAR_SEARCH_ORIGIN"],
            "query": query,
            "engines": ["brave", "duckduckgo"],
        }
        key = uuid5(NAMESPACE, POLICY + ":" + query)
        try:
            report, _ = search_query(
                conn,
                store,
                root,
                binary,
                environment,
                folder,
                request,
                key,
                budget,
                "gap-discovery",
            )
        except (OSError, ValueError, RuntimeError) as error:
            _audit(
                conn,
                key,
                "discovery.gap_search_held",
                {
                    "version": POLICY,
                    "error_type": type(error).__name__,
                    "scope": "research_priority_only",
                },
            )
            continue
        if report.get("status") != "captured":
            continue
        raw = report["artifact"]
        document = strict_json(store.read(raw["sha256"], max_bytes=2 << 20).decode())
        matches = match_candidates(records, document.get("results", []))
        preferred.update(matches)
        snapshot = {
            "version": POLICY,
            "input_ref": report["input_ref"],
            "artifact": raw,
            "record_ids": sorted(map(str, matches)),
            "scope": "research_priority_only",
        }
        digest = hashlib.sha256(canonical(snapshot)).hexdigest()
        if not conn.execute(
            "SELECT 1 FROM audit_events WHERE entity_id=%s AND "
            "action='discovery.gap_candidates_found' AND payload->>'snapshot_sha256'=%s LIMIT 1",
            (key, digest),
        ).fetchone():
            _audit(
                conn, key, "discovery.gap_candidates_found", {**snapshot, "snapshot_sha256": digest}
            )
    return sorted(preferred)
