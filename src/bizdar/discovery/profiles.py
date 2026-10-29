"""Reviewed third-party URL shapes, separate from business-owned hosted websites.

Membership describes the publisher of a result, never absence of a company site.
Unknown paths, custom subdomains and company website links remain counterevidence.
"""

import re
from urllib.parse import parse_qsl, urlsplit

PROVINCES = r"(?:ab|bc|mb|nb|nl|ns|nt|nu|on|pe|qc|sk|yt)"
PROFILES = {
    "phonepages.ca": rf"/{PROVINCES}/[a-z0-9-]+/[a-z0-9-]+-b[0-9]+/?",
    "canadapages.com": rf"/[a-z0-9-]+-{PROVINCES}-[0-9]{{10}}/",
    "canadaregistry.ca": r"/listing/[a-z0-9-]+\.html",
    "nexdu.com": r"/ca/[a-z0-9-]+/business/[a-z0-9-]+-[0-9]+/?",
    "411reverselookup.ca": r"/(?:people/)?[0-9]{3}-[0-9]{3}-[0-9]{4}/?",
    "kijiji.ca": r"/v-[a-z0-9-]+/[a-z0-9-]+/[a-z0-9-]+/[0-9]+/?",
    "ogwa.ca": r"/wp-content/uploads/[0-9]{4}/[0-9]{2}/OGWA-Directory-[a-z0-9-]+\.pdf",
}
CAPTURE_PROFILES = {
    "canadianbusinessphonebook.com": rf"/{PROVINCES}/[a-z0-9_-]+\.html",
    "thelocalbusinessdirectory.ca": rf"/{PROVINCES}/[a-z0-9_-]+\.html",
    "citybusinesslisting.com": r"/company/[a-z0-9_-]+/?",
}
REGIONAL_INDEX = re.compile(
    r"[a-z0-9-]+\.(?:alberta|british-columbia|manitoba|new-brunswick|newfoundland|"
    r"nova-scotia|ontario|prince-edward-island|quebec|saskatchewan)\.westoba\.ca"
)


def profile_host(url, *, title=""):
    """Recognize only reviewed profile/index paths on exact publisher hosts."""
    return _profile_host(url, title=title, capture=False)


def capture_profile_host(url, *, title=""):
    """Additional reviewed publisher paths choose captures, not absence coverage."""
    return reviewed_profile_host(url, title=title) or _profile_host(url, title=title, capture=True)


def reviewed_profile_host(url, *, title=""):
    """Additional publishers for presence v10; historical coverage stays fixed.

    Classification identifies the publisher, never the truth of its profile's
    contact, company-registration, financial or missing-website claims.
    """
    try:
        parsed = urlsplit(url)
        if (
            parsed.scheme not in {"http", "https"}
            or parsed.username is not None
            or parsed.password is not None
            or parsed.port not in {None, 80 if parsed.scheme == "http" else 443}
            or parsed.fragment
        ):
            return None
        domain = (parsed.hostname or "").lower().removeprefix("www.")
        if (
            domain == "openbiz.ca"
            and not parsed.query
            and re.fullmatch(
                r"/(?:industry|region|general)/[0-9]{1,10}-[a-z0-9-]+/", parsed.path, re.I
            )
            and isinstance(title, str)
            and re.search(r"\bCanadian business list of companies\b", title, re.I)
        ):
            return domain
        if (
            domain in {"canada411.ca", "mobile.canada411.ca", "m.canada411.ca"}
            and re.fullmatch(
                r"/search/si/[1-9][0-9]?/[a-z0-9+%_-]+/[a-z0-9+%_-]+/", parsed.path, re.I
            )
            and not re.search(r"%(?!20)", parsed.path, re.I)
            and (
                not parsed.query
                or parse_qsl(parsed.query, keep_blank_values=True) == [("pgLen", "25")]
            )
        ):
            # Canada411 is a YP search surface, not another independent listing
            # publisher alongside yellowpages.ca. Do not inflate corroboration.
            return "yellowpages.ca"
        return None
    except (TypeError, ValueError):
        return None


def _profile_host(url, *, title, capture):
    try:
        parsed = urlsplit(url)
        if (
            parsed.scheme not in {"http", "https"}
            or parsed.username is not None
            or parsed.password is not None
            or parsed.port not in {None, 80 if parsed.scheme == "http" else 443}
            or parsed.query
            or parsed.fragment
        ):
            return None
        domain = (parsed.hostname or "").lower().removeprefix("www.")
        pattern = PROFILES.get(domain) or (CAPTURE_PROFILES.get(domain) if capture else None)
        if pattern and re.fullmatch(pattern, parsed.path, re.I):
            return domain
        if (
            REGIONAL_INDEX.fullmatch(domain)
            and re.fullmatch(r"/[a-z0-9-]+\.aspx", parsed.path, re.I)
            and isinstance(title, str)
            and re.search(r"\b(?:company|business) directory\b", title, re.I)
        ):
            return "westoba.ca"
        return None
    except (ValueError, TypeError):
        return None
