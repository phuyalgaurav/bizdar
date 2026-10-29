"""Prioritize business-bound captures without removing absence counterevidence."""

import hashlib
import re

from bizdar.discovery.identity import discovery_site, host, normalized_phone
from bizdar.discovery.name_formatting import research_name_matches
from bizdar.discovery.preview import strict_json

PHONE = re.compile(r"(?<!\d)\+?\d[\d .()/-]{7,}\d(?!\d)")


def search_results(store, report):
    raw = report.get("artifact")
    if raw is None:
        return []
    body = store.read(raw["sha256"], max_bytes=2 << 20)
    if len(body) != raw["byte_count"] or hashlib.sha256(body).hexdigest() != raw["sha256"]:
        raise ValueError("capture selection search checksum differs")
    results = strict_json(body.decode()).get("results")
    if not isinstance(results, list) or len(results) > 1000:
        raise ValueError("capture selection search envelope differs")
    return [item for item in results if isinstance(item, dict)]


def select_captures(row, candidates, results, *, trusted_urls=()):
    """Prefer supplied URLs, full phone evidence and matching business titles.

    One unbound host remains a fallback for generic titles. Callers must retain
    every raw search result for qualification, including the unselected URLs.
    """
    trusted = set(trusted_urls)
    phone = normalized_phone(row["fields"]["normalized"].get("business_phone", ""), row["country"])
    evidence = {}
    for result in results:
        if isinstance(result.get("url"), str):
            evidence.setdefault(result["url"], []).append(result)
    ranked = []
    for index, candidate in enumerate(candidates):
        url, title = candidate["url"], candidate.get("title", "")
        if not discovery_site(url, title=title):
            continue
        rank = 0 if url in trusted else 3
        for item in [candidate, *evidence.get(url, [])]:
            label = item.get("title", "")
            if isinstance(label, str) and research_name_matches(
                row["canonical_name"], label.replace("&", " and ")
            ):
                rank = min(rank, 2)
            text = " ".join(str(item.get(key, "")) for key in ("url", "title", "content"))
            if phone and any(
                normalized_phone(match[0], row["country"]) == phone
                for match in PHONE.finditer(text)
            ):
                rank = min(rank, 1)
        ranked.append((rank, index, candidate))
    ranked.sort(key=lambda item: item[:2])
    selected = [candidate for rank, _, candidate in ranked if rank < 3]
    bound_hosts = {host(candidate["url"]) for candidate in selected}
    fallback = next(
        (
            candidate
            for rank, _, candidate in ranked
            if rank == 3 and host(candidate["url"]) not in bound_hosts
        ),
        None,
    )
    if fallback is not None:
        selected.append(fallback)
    return selected
