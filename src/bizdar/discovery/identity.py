"""Conservative registry-to-first-party website corroboration, never search-snippet identity."""

import hashlib
import json
import re
import unicodedata
from datetime import UTC, datetime, timedelta
from typing import Literal
from urllib.parse import urlsplit
from uuid import UUID

from bizdar.contracts.acquisition import EvidenceArtifact
from bizdar.contracts.common import Record
from bizdar.discovery.profiles import capture_profile_host
from bizdar.evidence.extract import extract_capture

POLICY = "registry-site-identity-v3"
GENERIC = {
    "inc",
    "incorporated",
    "ltd",
    "limited",
    "llc",
    "corp",
    "corporation",
    "company",
    "co",
    "ontario",
    "canada",
    "the",
    "and",
    "s",
    "a",
    "of",
    "plumbing",
    "plumber",
    "water",
    "well",
    "wells",
    "drilling",
    "services",
    "service",
    "solutions",
    "contracting",
    "contractor",
    "pumps",
}
BUSINESS_TYPES = {
    "Organization",
    "Corporation",
    "LocalBusiness",
    "HomeAndConstructionBusiness",
    "ProfessionalService",
    "Plumber",
    "Electrician",
    "GeneralContractor",
    "HVACBusiness",
    "RoofingContractor",
    "AutoRepair",
    "Store",
}
NON_OFFICIAL_HOSTS = {
    "whitepagescanada.ca",
    "ibegin.com",
    "kompass.com",
    "cdncompanies.com",
    "canada-listing.com",
    "zipleaf.ca",
    "dnb.com",
    "infobel.ca",
    "infobel.com",
    "findglocal.com",
    "cybo.com",
    "profilecanada.com",
    "opening-hours.me",
    "yellow.place",
    "placedigger.com",
    "top10place.com",
    "buildzoom.com",
    "nextdoor.com",
    "yahoo.com",
    "welldrillerfinder.com",
    "firmania.ca",
    "allbiz.ca",
    "showmelocal.com",
    "vymaps.com",
    "cylex-canada.ca",
    "tssa.org",
    "411.ca",
    "411directoryassistance.ca",
    "canadianbusinessdirectory.ca",
    "canada247.info",
    "canadaverified.info",
    "facebook.com",
    "instagram.com",
    "linkedin.com",
    "yelp.com",
    "yelp.ca",
    "yellowpages.ca",
    "yellowpages.com",
    "bbb.org",
    "canpages.ca",
    "mapquest.com",
    "chamberofcommerce.com",
    "ontario.ca",
    "data.ontario.ca",
    "canada.ca",
    "open.canada.ca",
    "google.com",
    "bing.com",
}


def host(url: str) -> str:
    try:
        value = urlsplit(url).hostname or ""
    except ValueError:
        return ""
    value = value.lower().rstrip(".")
    return value.removeprefix("www.")


def discovery_site(url: str, *, title="") -> bool:
    domain = host(url)
    if capture_profile_host(url, title=title):
        return False
    if domain == "n49.com" and urlsplit(url).path.startswith("/biz/"):
        return False
    return bool(domain) and not any(
        domain == d or domain.endswith("." + d) for d in NON_OFFICIAL_HOSTS
    )


def _owned_root(url: str, capture_url: str) -> bool:
    try:
        parsed = urlsplit(url)
        port = parsed.port
    except ValueError:
        return False
    return (
        parsed.scheme in {"http", "https"}
        and parsed.username is None
        and parsed.password is None
        and port in {None, 80 if parsed.scheme == "http" else 443}
        and parsed.path in {"", "/"}
        and not parsed.query
        and not parsed.fragment
        and host(url) == host(capture_url)
    )


def _tokens(value):
    return re.findall(r"[^\W_]+", unicodedata.normalize("NFKC", value).casefold())


def trading_names(name: str, *, parse_labels=True) -> list[str]:
    # A numbered legal corporation alone is never used as a website identity.
    labelled = re.fullmatch(r"Legal Name:\s*(.*?)\s*,\s*Operating Name:\s*(.*)", name, re.I | re.S)
    if labelled and parse_labels:
        # FINTRAC explicitly labels legal and operating names in this one field.
        aliases = [labelled[1], *re.split(r"[,;\n]", labelled[2])]
    else:
        aliases = re.split(
            r"\s+(?:o\s*/\s*a|t\s*/\s*a|operating as|trading as)\s+", name, flags=re.I
        )
        if len(aliases) > 1:
            aliases = aliases[1:]
    return [
        a.strip()
        for a in aliases
        if len(a.strip()) >= 3
        and any(t not in GENERIC and len(t) > 1 and not t.isdecimal() for t in _tokens(a))
    ]


def name_matches(source: str, declared: str, *, parse_labels=True) -> bool:
    actual = _tokens(declared)
    for alias in trading_names(source, parse_labels=parse_labels):
        expected = _tokens(alias)
        distinctive = {t for t in expected if t not in GENERIC and len(t) > 1 and not t.isdecimal()}
        if not distinctive:
            continue
        # This covers camel-joined brand names without allowing arbitrary partial
        # matches against a generic service name or a numbered corporation.
        if "".join(expected) == "".join(actual):
            return True
        relevant = {t for t in expected if t not in {"inc", "ltd", "limited", "incorporated", "s"}}
        if (
            len(relevant) >= 2
            and distinctive <= set(actual)
            and len(relevant & set(actual)) / len(relevant) >= 0.8
        ):
            return True
    return False


def normalized_phone(value: str, country: str) -> str | None:
    if not isinstance(value, str):
        return None
    digits = re.sub(r"\D", "", value)
    if country in {"CA", "US"}:
        if len(digits) == 11 and digits.startswith("1"):
            digits = digits[1:]
        return digits if len(digits) == 10 else None
    if country == "GB":
        if digits.startswith("44") and len(digits) in {12, 13}:
            digits = "0" + digits[2:]
        return digits if digits.startswith("0") and len(digits) in {10, 11} else None
    if country == "AU":
        if digits.startswith("61") and len(digits) == 11:
            digits = "0" + digits[2:]
        return digits if digits.startswith("0") and len(digits) == 10 else None
    return None


class IdentityCheck(Record):
    version: Literal[
        "registry-site-identity-v1", "registry-site-identity-v2", "registry-site-identity-v3"
    ] = POLICY
    business_id: UUID
    source_record_id: UUID
    registry_artifact_id: UUID
    site_artifact_id: UUID
    website_url: str
    artifact_sha256: str
    outcome: Literal["verified", "unresolved"]
    reasons: list[str]
    matched_name: str | None = None
    ownership_indicator: str | None = None
    phone_quote: str | None = None
    normalized_text_sha256: str | None = None
    scope: str = (
        "Registry/site identity only; current trading status and contact permission unknown"
    )


def _registry_website_matches(value, source_url):
    if not value:
        return False
    try:
        parsed = urlsplit(value)
        return (
            parsed.scheme in {"http", "https"}
            and not (parsed.username or parsed.password)
            and parsed.port in {None, 443 if parsed.scheme == "https" else 80}
            and discovery_site(value)
            and host(value) == host(source_url)
        )
    except ValueError:
        return False


def _declared_names(soup, url):
    for node in soup.find_all("meta", attrs={"property": "og:site_name"}, limit=10):
        name = node.get("content")
        if isinstance(name, str) and len(name) <= 500:
            yield name, "meta:og:site_name"
    processed = 0
    for script in soup.find_all("script", attrs={"type": "application/ld+json"}, limit=20):
        raw = script.string or script.get_text()
        if len(raw) > 256000:
            continue
        try:
            stack = [json.loads(raw)]
        except (ValueError, RecursionError):
            continue
        while stack and processed < 2000:
            item = stack.pop()
            processed += 1
            if isinstance(item, list):
                stack.extend(item[:2000])
                continue
            if not isinstance(item, dict):
                continue
            kinds = item.get("@type", [])
            if isinstance(kinds, str):
                kinds = [kinds]
            if isinstance(kinds, list) and any(
                isinstance(k, str) and k.rsplit("/", 1)[-1] in BUSINESS_TYPES for k in kinds
            ):
                name, owned = item.get("name"), item.get("url")
                if (
                    isinstance(name, str)
                    and len(name) <= 500
                    and isinstance(owned, str)
                    and _owned_root(owned, url)
                ):
                    yield name, "jsonld:business_name_and_owned_url"
            stack.extend(v for v in item.values() if isinstance(v, (dict, list)))
    # The copyright holder is an ownership declaration, rather than just a
    # listing heading. It still needs a registry name AND full phone match.
    for footer in soup.find_all("footer", limit=10):
        text = footer.get_text(" ", strip=True)
        for match in re.finditer(
            r"(?:©|copyright)\s*(?:\d{4}(?:\s*[-–]\s*\d{4})?)?\s*(.{3,160})", text, re.I
        ):
            yield match.group(1), "footer:copyright_holder"


def verify_site_identity(
    *,
    business_id: UUID,
    source_record_id: UUID,
    registry_artifact_id: UUID,
    name: str,
    country: str,
    phone: str,
    artifact: EvidenceArtifact,
    body: bytes,
    registry_website: str | None = None,
    policy_version: str = POLICY,
    now: datetime | None = None,
) -> IdentityCheck:
    if policy_version not in {"registry-site-identity-v1", "registry-site-identity-v2", POLICY}:
        raise ValueError("unsupported identity policy")
    now = now or datetime.now(UTC)
    if now.tzinfo is None:
        raise ValueError("identity cutoff must be timezone aware")
    if hashlib.sha256(body).hexdigest() != artifact.sha256 or len(body) != artifact.byte_count:
        raise ValueError("identity capture checksum/size mismatch")
    base = dict(
        version=policy_version,
        business_id=business_id,
        source_record_id=source_record_id,
        registry_artifact_id=registry_artifact_id,
        site_artifact_id=artifact.artifact_id,
        website_url=str(artifact.source_url),
        artifact_sha256=artifact.sha256,
        outcome="unresolved",
        reasons=[],
    )
    if not discovery_site(str(artifact.source_url)):
        return IdentityCheck(
            **{**base, "reasons": ["directory_or_search_is_not_first_party_identity"]}
        )
    if artifact.captured_at > now or artifact.captured_at < now - timedelta(days=7):
        return IdentityCheck(**{**base, "reasons": ["identity_capture_not_current"]})
    if artifact.mime_type.split(";", 1)[0].lower() not in {"text/html", "application/xhtml+xml"}:
        return IdentityCheck(**{**base, "reasons": ["identity_requires_captured_html"]})
    from bs4 import BeautifulSoup

    analysis = extract_capture(business_id, artifact, body)
    soup = BeautifulSoup(body, "html.parser")
    names = list(_declared_names(soup, str(artifact.source_url)))
    registry_matches = policy_version != "registry-site-identity-v1" and _registry_website_matches(
        registry_website, str(artifact.source_url)
    )
    if registry_matches:
        for tag in soup.find_all(["title", "h1"], limit=5):
            title = re.split(r"\s+[|–—-]\s+|\|", tag.get_text(" ", strip=True), maxsplit=1)[0]
            names.append((title, "registry_site:" + tag.name))
    from bizdar.discovery.name_formatting import research_name_matches

    declared = next(
        (
            (n, reason)
            for n, reason in names
            if (
                research_name_matches(name, n)
                if policy_version == POLICY
                else name_matches(
                    name, n, parse_labels=policy_version == "registry-site-identity-v2"
                )
            )
        ),
        None,
    )
    text = analysis.document.text
    base["normalized_text_sha256"] = analysis.document.text_sha256
    parked = r"domain (?:is )?for sale|buy this domain|permanently closed"
    if policy_version == "registry-site-identity-v1":
        parked += r"|website coming soon"
    if analysis.document.truncated or re.search(
        parked,
        text,
        re.I,
    ):
        return IdentityCheck(**{**base, "reasons": ["parked_closed_or_incomplete_site"]})
    if registry_matches and declared is not None:
        return IdentityCheck(
            **{
                **base,
                "outcome": "verified",
                "reasons": ["registry_website_and_owned_name_match"],
                "matched_name": declared[0],
                "ownership_indicator": declared[1],
            }
        )
    phone_key = normalized_phone(phone, country)
    if phone_key is None:
        return IdentityCheck(**{**base, "reasons": ["registry_phone_missing_or_unsupported"]})
    quoted = None
    candidates = [m.group(0) for m in re.finditer(r"(?<!\d)(?:\+?\d[\s().-]*){9,15}(?!\d)", text)]
    candidates.extend(
        a.get("href", "")[4:]
        for a in soup.find_all("a", href=re.compile(r"^tel:", re.I), limit=100)
    )
    for value in candidates:
        if normalized_phone(value, country) == phone_key:
            quoted = value[:100]
            break
    reasons = []
    if declared is None:
        reasons.append("no_matching_first_party_ownership_declaration")
    if quoted is None:
        reasons.append("registry_phone_not_corroborated_on_site")
    if reasons:
        return IdentityCheck(**{**base, "reasons": reasons})
    return IdentityCheck(
        **{
            **base,
            "outcome": "verified",
            "reasons": ["registry_name_and_full_phone_match_first_party_site"],
            "matched_name": declared[0],
            "ownership_indicator": declared[1],
            "phone_quote": quoted,
        }
    )
