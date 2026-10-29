"""Bounded absence-of-website research, separate from verified site identity.

This records what complete name and phone searches actually returned. It never
turns an empty registry field, failed search, or failed HTTP capture into a lead.
"""

import hashlib
import re
import tempfile
from datetime import UTC, datetime, timedelta
from pathlib import Path
from urllib.parse import urlsplit

from bizdar.discovery.identity import (
    NON_OFFICIAL_HOSTS,
    host,
    name_matches,
    normalized_phone,
    trading_names,
)
from bizdar.discovery.name_formatting import research_name_matches, research_names
from bizdar.discovery.preview import canonical, strict_json
from bizdar.discovery.profiles import profile_host, reviewed_profile_host
from bizdar.discovery.site_hints import website_hints
from bizdar.platform.search_limits import EXA_PROFILE, EXA_VERSION

POLICY = "bounded-website-presence-v10"
LEGACY_POLICY = "bounded-website-presence-v3"
SUPPORTED_POLICIES = {
    POLICY,
    LEGACY_POLICY,
    "bounded-website-presence-v4",
    "bounded-website-presence-v5",
    "bounded-website-presence-v6",
    "bounded-website-presence-v7",
    "bounded-website-presence-v8",
    "bounded-website-presence-v9",
}
COUNTRIES = {"CA": "Canada", "US": "United States", "GB": "United Kingdom", "AU": "Australia"}
LISTING_HOSTS = NON_OFFICIAL_HOSTS - {"google.com", "bing.com"}


def queries(row, *, policy_version=POLICY):
    phone = normalized_phone(row["fields"]["normalized"].get("business_phone", ""), row["country"])
    aliases = (
        research_names(row["canonical_name"])
        if policy_version in {POLICY, "bounded-website-presence-v8", "bounded-website-presence-v9"}
        else trading_names(row["canonical_name"])
    )
    if not phone or not aliases or row["fields"]["normalized"].get("website"):
        return []
    # Legal suffixes and exact legal-name quotes can hide the trading name.
    name = re.sub(r"\b(?:incorporated|limited|inc|ltd|llc)\b\.?", "", aliases[-1], flags=re.I)
    name = re.sub(r"\s+", " ", name.replace('"', " ")).strip().lower()[:350]
    formatted = f"{phone[:3]}-{phone[3:6]}-{phone[6:]}" if row["country"] in {"CA", "US"} else phone
    country = COUNTRIES[row["country"]]
    return [f'{name} "{formatted}" {country}', f'"{formatted}" {country}']


def listing_host(url, *, policy_version=POLICY, title=""):
    domain = host(url)
    if policy_version == POLICY and (profile := reviewed_profile_host(url, title=title)):
        return profile
    if policy_version in {
        POLICY,
        "bounded-website-presence-v6",
        "bounded-website-presence-v7",
        "bounded-website-presence-v8",
        "bounded-website-presence-v9",
    } and (profile := profile_host(url, title=title)):
        return profile
    if (
        policy_version != LEGACY_POLICY
        and domain == "n49.com"
        and urlsplit(url).path.startswith("/biz/")
    ):
        return domain
    return next((d for d in sorted(LISTING_HOSTS) if domain == d or domain.endswith("." + d)), None)


def search_coverage(searches, expected, policy_version):
    """Bind each query to both providers without synthesizing a combined report."""
    if not expected or len(set(expected)) != len(expected):
        return None
    if policy_version not in {
        POLICY,
        "bounded-website-presence-v7",
        "bounded-website-presence-v8",
        "bounded-website-presence-v9",
    }:
        if len(searches) != len(expected):
            return None
        return list(zip(expected, searches, strict=True))
    if not len(expected) <= len(searches) <= 2 * len(expected):
        return None
    groups = {query: [] for query in expected}
    covered = {query: set() for query in expected}
    templates = {}
    for item in searches:
        request = item["request"]
        query, engines = request.get("query"), request.get("engines")
        if (
            not isinstance(query, str)
            or query not in groups
            or engines
            not in (
                ["brave"],
                ["duckduckgo"],
                ["brave", "duckduckgo"],
                *([["exa"]] if policy_version in {POLICY, "bounded-website-presence-v9"} else []),
            )
            or covered[query].intersection(engines)
        ):
            return None
        if policy_version in {POLICY, "bounded-website-presence-v9"} and engines == ["exa"]:
            if (
                set(request) != {"version", "origin", "query", "engines"}
                or request.get("version") != "anonymous-exa-search-v1"
                or request.get("origin") != "https://mcp.exa.ai"
            ):
                return None
        else:
            template = {key: value for key, value in request.items() if key != "engines"}
            if query in templates and templates[query] != template:
                return None
            templates[query] = template
        groups[query].append(item)
        covered[query].update(engines)
    allowed = [{"brave", "duckduckgo"}]
    if policy_version in {POLICY, "bounded-website-presence-v9"}:
        allowed.append({"brave", "exa"})
    if any(engines not in allowed for engines in covered.values()):
        return None
    return [(query, item) for query in expected for item in groups[query]]


def review_searches(row, searches, store, expected, *, now=None, policy_version=POLICY):
    if policy_version not in SUPPORTED_POLICIES:
        raise ValueError("unsupported website-presence policy")
    now = now or datetime.now(UTC)
    coverage = search_coverage(searches, expected, policy_version)
    if coverage is None:
        return None
    listings = {}
    matched_hosts = set()
    phone_corroborated = False
    expected_phone = normalized_phone(row["fields"]["normalized"]["business_phone"], row["country"])
    captured = []
    for expected_query, item in coverage:
        query_matches = 0
        request, report = item["request"], item["report"]
        if (
            request.get("query") != expected_query
            or (
                policy_version
                not in {
                    POLICY,
                    "bounded-website-presence-v7",
                    "bounded-website-presence-v8",
                    "bounded-website-presence-v9",
                }
                and request.get("engines") != ["brave", "duckduckgo"]
            )
            or report.get("status") != "captured"
            or report.get("unresponsive_engines") != []
            or report.get("input_ref")
            != "urn:sha256:" + hashlib.sha256(canonical(request)).hexdigest()
        ):
            return None
        at = datetime.fromisoformat(report["captured_at"].replace("Z", "+00:00"))
        if at.tzinfo is None or not now - timedelta(days=1) < at <= now + timedelta(seconds=60):
            return None
        captured.append(at)
        raw = report["artifact"]
        body = store.read(raw["sha256"], max_bytes=2 << 20)
        if len(body) != raw["byte_count"] or hashlib.sha256(body).hexdigest() != raw["sha256"]:
            raise ValueError("presence search checksum differs")
        response = strict_json(body.decode())
        results = response.get("results")
        if request.get("engines") == ["exa"] and (
            report.get("version") != EXA_VERSION
            or response.get("_bizdar_exa_profile") != EXA_PROFILE
        ):
            return None
        # Inspect ALL raw results, including any omitted by the ten-candidate
        # discovery report. An unknown host is counterevidence even if unfetched.
        if (
            response.get("unresponsive_engines") != []
            or not isinstance(results, list)
            or not results
        ):
            return None
        # A directory result can disclose a company website in its snippet even
        # though the search result URL itself points only to that directory.
        # Apply this counterevidence fence when publishing legacy findings too.
        if website_hints(row, results):
            return None
        for result in results:
            url = result.get("url", "")
            parts = urlsplit(url)
            directory = listing_host(
                url, policy_version=policy_version, title=result.get("title", "")
            )
            if parts.scheme not in {"https", "http"} or parts.username or not directory:
                return None
            title = result.get("title", "")
            if not isinstance(title, str):
                return None
            matcher = (
                research_name_matches
                if policy_version
                in {POLICY, "bounded-website-presence-v8", "bounded-website-presence-v9"}
                else name_matches
            )
            if matcher(row["canonical_name"], title.replace("&", " and ")):
                query_matches += 1
                matched_hosts.add(directory)
                listings.setdefault(directory, {"url": url, "title": title[:500]})
                text = " ".join(str(result.get(field, "")) for field in ("url", "title", "content"))
                if any(
                    normalized_phone(match[0], row["country"]) == expected_phone
                    for match in re.finditer(r"(?<!\d)\+?\d[\d .()/-]{7,}\d(?!\d)", text)
                ):
                    phone_corroborated = True
        if not query_matches:
            return None
    # A single profile or irrelevant directory results do not establish useful
    # coverage. Two distinct listing providers must name this registered business.
    if len(matched_hosts) < 2 or not phone_corroborated:
        return None
    return {
        "checked_at": max(captured).isoformat(),
        "valid_until": (min(captured) + timedelta(days=1)).isoformat(),
        "queries": expected,
        "listings": [listings[k] for k in sorted(listings)],
        "phone": row["fields"]["normalized"]["business_phone"],
    }


def evaluate(row, searches, store, *, now=None, policy_version=POLICY):
    review = review_searches(
        row,
        searches,
        store,
        queries(row, policy_version=policy_version),
        now=now,
        policy_version=policy_version,
    )
    if review is None:
        return None
    return dict(
        version=policy_version,
        problem="no_official_website_found",
        label="No website found",
        **review,
    )


def validate(
    conn, store, row, searches, root, binary, artifact_root, folder, *, policy_version=POLICY
):
    from bizdar.discovery.search_cache import validate_report

    store.read(row["fields"]["raw_artifact_sha256"], max_bytes=8 << 20)
    if (
        search_coverage(searches, queries(row, policy_version=policy_version), policy_version)
        is None
    ):
        return None
    for item in searches:
        validate_report(
            conn, store, root, binary, artifact_root, folder, item["request"], item["report"]
        )
    return evaluate(row, searches, store, policy_version=policy_version)


def current_reviews(conn, store, root, artifact_root):
    from bizdar.discovery.pipeline import crawler_binary
    from bizdar.discovery.research import registry_record

    candidates = conn.execute(
        "WITH latest AS (SELECT DISTINCT ON(entity_id) entity_id,payload FROM audit_events "
        "WHERE action='discovery.identity_checked' ORDER BY entity_id,recorded_at DESC,id DESC) "
        "SELECT entity_id,payload FROM latest WHERE payload->'presence' IS NOT NULL "
        "AND (payload->'presence'->>'valid_until')::timestamptz>clock_timestamp()"
    ).fetchall()
    leads = []
    if not candidates:
        return leads
    binary = crawler_binary(Path(root))
    with tempfile.TemporaryDirectory(prefix="bizdar-presence-replay-") as temporary:
        for candidate in candidates:
            try:
                payload = candidate["payload"]
                row = registry_record(conn, payload["source_record_id"])
                result = strict_json(
                    store.read(payload["result_ref"][11:], max_bytes=256 << 10).decode()
                )
                if (
                    row["business_id"] != candidate["entity_id"]
                    or row["identity_revision"] != payload["business_identity_revision"]
                    or hashlib.sha256(canonical(row["fields"])).hexdigest()
                    != payload["source_fields_sha256"]
                    or result.get("outcome") != "unresolved"
                    or result.get("presence") != payload["presence"]
                ):
                    continue
                proof = validate(
                    conn,
                    store,
                    row,
                    result["presence_searches"],
                    Path(root),
                    binary,
                    artifact_root,
                    Path(temporary),
                    policy_version=payload["presence"]["version"],
                )
                if proof is None or proof != payload["presence"]:
                    continue
                leads.append(
                    dict(
                        proof,
                        kind="no_website_review",
                        proof_ref=payload["result_ref"],
                        business_id=str(row["business_id"]),
                        canonical_name=row["canonical_name"],
                        country=row["country"],
                        display_name=(
                            research_names(row["canonical_name"])
                            if proof["version"]
                            in {
                                POLICY,
                                "bounded-website-presence-v8",
                                "bounded-website-presence-v9",
                            }
                            else trading_names(row["canonical_name"])
                        )[0],
                        domain=None,
                        summary={"label": proof["label"]},
                    )
                )
            except (ValueError, OSError, KeyError, TypeError, RuntimeError):
                continue
    return sorted(leads, key=lambda lead: (lead["canonical_name"], lead["business_id"]))
