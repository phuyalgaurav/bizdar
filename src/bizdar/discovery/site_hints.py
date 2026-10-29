"""Website links embedded in directory snippets are candidates, never identity proof."""

import html
import ipaddress
import re
from urllib.parse import urlsplit, urlunsplit

from bizdar.discovery.identity import NON_OFFICIAL_HOSTS, discovery_site, host
from bizdar.discovery.name_formatting import research_name_matches
from bizdar.discovery.profiles import capture_profile_host

SOCIAL = {"facebook.com", "instagram.com", "linkedin.com", "x.com", "twitter.com"}
LINK = re.compile(r"(?i)(?:https?://|\bwww\.)[^\s<>\"']+")
LABELLED = re.compile(
    r"(?i)\bwebsite\b(?:\s+url\b)?\s*[:·|\-]?\s*"
    r"((?:[a-z0-9](?:[a-z0-9-]*[a-z0-9])?\.)+[a-z]{2,63})(?=\s|[/·|,;]|$)"
)


def _website(value):
    value = value.rstrip(".,;:!?)\u2026")
    if not value.lower().startswith(("https://", "http://")):
        value = "https://" + value
    try:
        parsed = urlsplit(value)
        domain = parsed.hostname
        if (
            parsed.scheme not in {"http", "https"}
            or not domain
            or len(value) > 2048
            or parsed.username is not None
            or parsed.password is not None
            or parsed.port not in {None, 80 if parsed.scheme == "http" else 443}
            or not discovery_site(value)
            or domain.endswith((".local", ".localhost", ".internal", ".invalid"))
            or "." not in domain
        ):
            return None
        try:
            ipaddress.ip_address(domain)
            return None
        except ValueError:
            pass
        # Fragments have no role in choosing an initial public capture. The Go
        # transport still resolves DNS and enforces all destination/source gates.
        return urlunsplit(
            (parsed.scheme, parsed.netloc.lower(), parsed.path or "/", parsed.query, "")
        )
    except ValueError:
        return None


def website_hints(row, results):
    """Read the complete bounded result set, including beyond the short candidate list.

    A known directory must name this registered business. Positive website links
    in its text only choose captures; absence from a snippet proves nothing.
    """
    hints, seen = [], set()
    for result in results[:1000]:
        if not isinstance(result, dict):
            continue
        source, title, content = (result.get(key, "") for key in ("url", "title", "content"))
        if not all(isinstance(value, str) for value in (source, title, content)):
            continue
        try:
            origin = urlsplit(source)
            if (
                origin.scheme not in {"http", "https"}
                or origin.username is not None
                or origin.password is not None
                or origin.port not in {None, 80 if origin.scheme == "http" else 443}
            ):
                continue
        except ValueError:
            continue
        domain = host(source)
        profile = capture_profile_host(source, title=title)
        known = (
            profile is not None
            or (domain == "n49.com" and origin.path.startswith("/biz/"))
            or any(domain == d or domain.endswith("." + d) for d in NON_OFFICIAL_HOSTS - SOCIAL)
        )
        # Association directory titles name the publisher; their result snippet
        # may contain several members. Any embedded site in a matching snippet
        # remains counterevidence, even if it later proves to be another member.
        matches = research_name_matches(row["canonical_name"], title.replace("&", " and ")) or (
            profile == "ogwa.ca" and research_name_matches(row["canonical_name"], content)
        )
        if not known or not matches:
            continue
        text = html.unescape(content)
        values = [match[0] for match in LINK.finditer(text)]
        values.extend(match[1] for match in LABELLED.finditer(text))
        for value in values:
            url = _website(value)
            if url is None or url in seen:
                continue
            seen.add(url)
            hints.append({"url": url, "source_url": source, "source_title": title[:500]})
            if len(hints) == 10:
                return hints
    return hints
