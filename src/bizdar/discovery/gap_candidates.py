"""Prioritize registry businesses suggested by retained explicit-gap searches.

Search snippets only choose what to research next. They never qualify a lead.
The ordinary identity worker still captures the directory's scoped website field
and replays the same complete business-specific counter-search before admission.
"""

import hashlib
import re
import unicodedata
from datetime import UTC, datetime, timedelta
from urllib.parse import urlsplit
from uuid import uuid5

from bizdar.discovery.identity import host, name_matches, normalized_phone
from bizdar.discovery.pipeline import NAMESPACE, _audit
from bizdar.discovery.preview import canonical, strict_json

POLICY = "explicit-gap-candidate-discovery-v2"
QUERIES = (
    'site:ibegin.com/directory/ca/ontario "well drilling" "Website URL" "n/a"',
    'site:ibegin.com/directory/ca/ontario plumbing "Website URL" "n/a"',
)
MISSING_WEBSITE = re.compile(
    r"\bwebsite\s+url\s*:\s*(?:n\s*/\s*a|none|no website)(?=\s|$|[·,;])", re.I
)
PHONE = re.compile(r"(?<!\d)\+?\d[\d .()/-]{7,}\d(?!\d)")
ONTARIO_POSTAL = re.compile(r"[KLMNP]\d[A-Z]\s?\d[A-Z]\d", re.I)


def city_hint(row):
    """Use declared Ontario cities or the reviewed comma-separated address shape.

    Address parsing chooses a search scope only. It does not assert a business's
    location or qualify a missing website.
    """
    if row["country"] != "CA":
        return None
    normalized = row["fields"]["normalized"]
    city = normalized.get("city")
    region = normalized.get("region", "")
    if not isinstance(region, str) or (
        region and region.strip().casefold() not in {"on", "ontario"}
    ):
        return None
    if not region:
        address = normalized.get("address", "")
        if not isinstance(address, str):
            return None
        parts = [part.strip() for part in address.split(",")]
        if len(parts) < 3 or ONTARIO_POSTAL.fullmatch(parts[-1]) is None:
            return None
        city = parts[-2]
    if not isinstance(city, str):
        return None
    city = " ".join(unicodedata.normalize("NFKC", city).split())
    if not 2 <= len(city) <= 80 or not all(c.isalpha() or c in " .'-" for c in city):
        return None
    return city.casefold()


def query_pool(records):
    """Keep broad bootstrap queries, then visit registry-derived city scopes."""
    towns = {}
    for row in records:
        city = city_hint(row)
        if city:
            name = row["canonical_name"].casefold()
            category = (
                "well drilling"
                if re.search(r"drill|\bwell\b", name)
                else "plumbing"
                if "plumb" in name
                else ""
            )
            towns.setdefault((city, category), set()).add(str(row["business_id"]))
    return [
        *QUERIES,
        *(
            f'site:ibegin.com/directory/ca/ontario/ "{city}" '
            + (f'"{category}" ' if category else "")
            + '"Website URL" "n/a"'
            for city, category in sorted(
                towns, key=lambda pair: (not bool(pair[1]), -len(towns[pair]), pair)
            )
        ),
    ]


def cohort_hash(records):
    # A new capture of identical registry rows must not restart query rotation.
    return hashlib.sha256(
        canonical(
            sorted(
                (
                    str(row["business_id"]),
                    row["canonical_name"],
                    row["country"],
                    hashlib.sha256(canonical(row["fields"]["normalized"])).hexdigest(),
                )
                for row in records
            )
        )
    ).hexdigest()


def fresh(check, now):
    try:
        until = datetime.fromisoformat(check["valid_until"])
        return now < until <= now + timedelta(days=1, seconds=60)
    except (KeyError, TypeError, ValueError):
        return False


def select_queries(pool, checks, *, now, limit=2):
    eligible = []
    for query in pool:
        previous = checks.get(query)
        if previous and fresh(previous, now):
            continue
        eligible.append(query)
    return eligible[:limit]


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


def discover(conn, store, root, binary, environment, folder, budget, countries, *, query_limit=2):
    from bizdar.discovery.research import search_query

    if "CA" not in countries:
        return []
    records = conn.execute(
        "WITH releases AS (SELECT DISTINCT ON(source_id) id FROM source_releases "
        "ORDER BY source_id,captured_at DESC,id DESC) "
        "SELECT r.id AS record_id,b.id AS business_id,b.canonical_name,b.country,r.fields, "
        "COALESCE((SELECT a.payload->>'outcome' FROM audit_events a "
        "WHERE a.entity_id=b.id AND a.action='discovery.identity_checked' "
        "AND a.recorded_at>clock_timestamp()-interval '1 day' "
        "ORDER BY a.recorded_at DESC,a.id DESC LIMIT 1),'') AS identity_outcome "
        "FROM source_records r JOIN releases l ON l.id=r.source_release_id "
        "JOIN source_releases rel ON rel.id=r.source_release_id "
        "JOIN source_registry s ON s.id=rel.source_id JOIN businesses b ON b.id=r.business_id "
        "WHERE b.country='CA' AND b.operating_state NOT IN ('closed','disputed') "
        "AND s.policy_status='allowed' AND (s.policy_valid_until IS NULL OR "
        "s.policy_valid_until>clock_timestamp()) "
        "AND r.fields->'normalized'->>'business_phone' IS NOT NULL "
        "AND NOT (r.fields->'normalized' ? 'website') "
        "ORDER BY b.id LIMIT 5000"
    ).fetchall()
    if not records:
        return []
    cohort = cohort_hash(records)
    records = [row for row in records if row["identity_outcome"] != "verified"]
    if not records:
        return []
    now = datetime.now(UTC)
    events = conn.execute(
        "SELECT payload FROM audit_events WHERE action='discovery.gap_query_checked' "
        "AND payload->>'version'=%s AND payload->>'cohort_sha256'=%s "
        "AND recorded_at>%s "
        "ORDER BY recorded_at DESC,id DESC LIMIT 10000",
        (POLICY, cohort, now - timedelta(days=1)),
    ).fetchall()
    checks = {}
    for event in events:
        payload = event["payload"]
        checks.setdefault(payload["query"], payload)
    preferred = set()
    # Preserve live hints while the bounded identity queue is occupied. A refresh
    # never renews the original search response's age.
    by_business = {}
    for row in records:
        by_business.setdefault(str(row["business_id"]), []).append(row["record_id"])
    for payload in checks.values():
        if payload.get("outcome") == "captured" and fresh(payload, now):
            for identifier in payload.get("business_ids", []):
                preferred.update(by_business.get(identifier, []))
    for query in select_queries(query_pool(records), checks, now=now, limit=query_limit):
        request = {
            "version": "local-business-search-v1",
            "origin": environment["BIZDAR_SEARCH_ORIGIN"],
            "query": query,
            "engines": ["brave", "duckduckgo"],
        }
        key = uuid5(NAMESPACE, POLICY + ":" + query)
        check = {
            "version": POLICY,
            "query": query,
            "cohort_sha256": cohort,
            "valid_until": (now + timedelta(minutes=5)).isoformat(),
            "outcome": "held",
            "scope": "research_priority_only",
        }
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
            _audit(conn, key, "discovery.gap_query_checked", check)
            continue
        if report.get("status") != "captured":
            _audit(conn, key, "discovery.gap_query_checked", check)
            continue
        captured = datetime.fromisoformat(report["captured_at"].replace("Z", "+00:00"))
        if captured.tzinfo is None or not now - timedelta(days=1) < captured <= now + timedelta(
            seconds=60
        ):
            raise ValueError("gap query response is stale or has an invalid capture time")
        raw = report["artifact"]
        document = strict_json(store.read(raw["sha256"], max_bytes=2 << 20).decode())
        matches = match_candidates(records, document.get("results", []))
        preferred.update(matches)
        ttl = (
            timedelta(minutes=15) if report.get("unresponsive_engines") != [] else timedelta(days=1)
        )
        check.update(
            outcome="captured",
            captured_at=captured.isoformat(),
            valid_until=(captured + ttl).isoformat(),
            input_ref=report["input_ref"],
            business_ids=sorted(
                str(row["business_id"]) for row in records if row["record_id"] in matches
            ),
        )
        _audit(conn, key, "discovery.gap_query_checked", check)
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
