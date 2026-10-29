"""Explicit missing website fields, corroborated against registry and retained search.

A directory listing is not first-party site identity. Its explicit missing-field
claim is retained and labelled as such, with the original one-day evidence age.
"""

import hashlib
import io
import re
import tempfile
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import UUID

from bs4 import BeautifulSoup

from bizdar.contracts.acquisition import EvidenceArtifact
from bizdar.discovery.identity import host, name_matches, normalized_phone, trading_names
from bizdar.discovery.name_formatting import research_name_matches, research_names
from bizdar.discovery.pipeline import _audit
from bizdar.discovery.presence import LEGACY_POLICY as LEGACY_SEARCH_POLICY
from bizdar.discovery.presence import POLICY as SEARCH_POLICY
from bizdar.discovery.presence import queries, review_searches
from bizdar.discovery.preview import canonical, strict_json

POLICY = "explicit-directory-website-gap-v7"
LEGACY_POLICY = "explicit-directory-website-gap-v1"
SEARCH_POLICIES = {
    LEGACY_POLICY: LEGACY_SEARCH_POLICY,
    "explicit-directory-website-gap-v2": "bounded-website-presence-v5",
    "explicit-directory-website-gap-v3": "bounded-website-presence-v6",
    "explicit-directory-website-gap-v4": "bounded-website-presence-v7",
    "explicit-directory-website-gap-v5": "bounded-website-presence-v8",
    "explicit-directory-website-gap-v6": "bounded-website-presence-v9",
    POLICY: SEARCH_POLICY,
}
DIRECTORY_HOST = "ibegin.com"


@dataclass(frozen=True)
class DirectorySnapshot:
    business_id: UUID
    row: dict
    proof: dict
    proof_ref: str
    artifact: EvidenceArtifact
    body: bytes
    recorded_at: datetime


def current_snapshot(conn, store, root, artifact_root, business_id, *, expected_ref=None):
    """Replay one current finding. Business corroboration does not verify a website."""
    try:
        return _current_snapshot(conn, store, root, artifact_root, business_id, expected_ref)
    except (KeyError, TypeError) as error:
        raise ValueError("directory finding context is incomplete or malformed") from error


def _current_snapshot(conn, store, root, artifact_root, business_id, expected_ref):
    from bizdar.discovery.pipeline import crawler_binary
    from bizdar.discovery.research import registry_record

    event = conn.execute(
        "SELECT payload,recorded_at FROM audit_events WHERE entity_id=%s "
        "AND action='discovery.directory_presence_checked' "
        "ORDER BY recorded_at DESC,id DESC LIMIT 1",
        (business_id,),
    ).fetchone()
    if (
        event is None
        or event["payload"].get("version") not in SEARCH_POLICIES
        or event["payload"].get("outcome") != "no_website_listed"
        or (expected_ref is not None and event["payload"].get("proof_ref") != expected_ref)
    ):
        raise ValueError("current explicit directory finding is unavailable")
    payload = event["payload"]
    current = head(conn, business_id)
    if current is None or current["payload"].get("result_ref") != payload["identity_ref"]:
        raise ValueError("directory finding identity changed")
    proof_ref = payload["proof_ref"]
    if not proof_ref.startswith("urn:sha256:"):
        raise ValueError("directory proof is not content addressed")
    proof = strict_json(store.read(proof_ref[11:], max_bytes=256 << 10).decode())
    if proof.get("version") != payload["version"] or datetime.fromisoformat(
        proof["valid_until"]
    ) <= datetime.now(UTC):
        raise ValueError("directory proof is expired or differs")
    with tempfile.TemporaryDirectory(prefix="bizdar-directory-replay-") as temporary:
        replay = derive(
            conn,
            store,
            root,
            crawler_binary(root),
            artifact_root,
            Path(temporary),
            current,
            policy_version=proof["version"],
        )
    if replay != proof:
        raise ValueError("directory evidence no longer reproduces its finding")
    source = registry_record(conn, proof["source_record_id"])
    artifact = artifact_row(conn, proof["source_artifact_id"])
    if artifact is None:
        raise ValueError("directory capture is no longer current")
    return DirectorySnapshot(
        UUID(str(business_id)),
        source,
        proof,
        proof_ref,
        artifact,
        store.read(artifact.sha256, max_bytes=2 << 20),
        event["recorded_at"],
    )


def listing(row, artifact, body, *, now=None, policy_version=POLICY):
    now = now or datetime.now(UTC)
    if (
        host(str(artifact.source_url)) != DIRECTORY_HOST
        or not str(artifact.source_url).startswith("https://www.ibegin.com/directory/ca/")
        or row["country"] != "CA"
        or artifact.mime_type != "text/html"
        or not now - timedelta(days=1) < artifact.captured_at <= now + timedelta(seconds=60)
    ):
        return None
    if len(body) != artifact.byte_count or hashlib.sha256(body).hexdigest() != artifact.sha256:
        raise ValueError("directory capture checksum differs")
    soup = BeautifulSoup(body, "html.parser")
    for node in soup.select("script,style,noscript"):
        node.decompose()
    matches = []
    for section in soup.select("dl.vcard")[:10]:
        if any(
            node.has_attr("hidden") or node.get("aria-hidden") == "true"
            for node in [section, *section.parents]
        ) or section.select("[hidden],[aria-hidden='true']"):
            continue
        fields = {}
        duplicate = False
        for label in section.find_all("dt", recursive=False):
            key = re.sub(r"\s+", " ", label.get_text(" ", strip=True)).rstrip(":").casefold()
            value = label.find_next_sibling()
            if key in fields or value is None or value.name != "dd":
                duplicate = True
                break
            fields[key] = value
        if duplicate or not {"name", "telephone", "website url", "province"} <= fields.keys():
            continue
        name = fields["name"].get_text(" ", strip=True)
        country = fields["province"].select_one(".country-name")
        phone = normalized_phone(row["fields"]["normalized"].get("business_phone", ""), "CA")
        values = [fields["telephone"].get_text(" ", strip=True)]
        values.extend(n.get("title", "") for n in fields["telephone"].select("abbr[title]"))
        if (
            not phone
            or not (
                research_name_matches
                if policy_version
                in {
                    POLICY,
                    "explicit-directory-website-gap-v5",
                    "explicit-directory-website-gap-v6",
                }
                else name_matches
            )(row["canonical_name"], name.replace("&", " and "))
            or country is None
            or country.get("title", "").casefold() != "canada"
            or not any(normalized_phone(value, "CA") == phone for value in values)
        ):
            continue
        website = fields["website url"]
        value = website.get_text(" ", strip=True)
        links = [a.get("href", "") for a in website.find_all("a", href=True)]
        if value.casefold() in {"n/a", "none", "no website"} and not links:
            matches.append({"state": "missing", "quote": f"Website URL: {value}", "name": name})
        elif len(links) == 1 and links[0].startswith(("http://", "https://")):
            matches.append({"state": "website", "url": links[0], "name": name})
        else:
            matches.append({"state": "unknown", "name": name})
    return matches[0] if len(matches) == 1 else None


def artifact_row(conn, artifact_id):
    row = conn.execute(
        "SELECT id AS artifact_id,sha256,path,source_url,mime_type,byte_count,captured_at "
        "FROM evidence_artifacts WHERE id=%s AND expires_at>clock_timestamp()",
        (artifact_id,),
    ).fetchone()
    if row is None:
        return None
    newest = conn.execute(
        "SELECT id FROM evidence_artifacts WHERE source_url=%s "
        "ORDER BY captured_at DESC,id DESC LIMIT 1",
        (row["source_url"],),
    ).fetchone()
    if newest["id"] != UUID(str(artifact_id)):
        return None
    return EvidenceArtifact.model_validate(row)


def capture_listing(
    conn,
    store,
    root,
    binary,
    environment,
    folder,
    budget,
    row,
    request,
    report,
    *,
    listing_hint=None,
):
    from bizdar.discovery.budget_gate import require_acquisition_budget
    from bizdar.discovery.research import capture_site, store_path
    from bizdar.discovery.search_cache import validate_report

    expected = queries(row)
    if not expected or request.get("query") != expected[0] or report.get("status") != "captured":
        return None, None, None
    # Research admission is separate from absence qualification. A partial
    # search or an unknown company site can still disclose a useful listing,
    # including its positive Website URL. Replay its original funding and bytes
    # before following anything; derive still requires complete countersearch.
    raw = report["artifact"]
    document = strict_json(store.read(raw["sha256"], max_bytes=2 << 20).decode())
    candidates = document["results"]
    if listing_hint is not None:
        # Validated discovery material chooses a capture only. Admission still
        # replays the independent business query and the captured vcard in derive.
        candidates = [{"url": listing_hint, "title": row["canonical_name"]}, *candidates]
    for candidate in candidates:
        if not isinstance(candidate, dict):
            continue
        url, title = candidate.get("url"), candidate.get("title", "")
        if (
            not isinstance(url, str)
            or not url.startswith("https://www.ibegin.com/directory/ca/")
            or host(url) != DIRECTORY_HOST
            or not isinstance(title, str)
            or not research_name_matches(row["canonical_name"], title.replace("&", " and "))
        ):
            continue
        validate_report(conn, store, root, binary, store_path(environment), folder, request, report)
        cached = conn.execute(
            "SELECT id FROM evidence_artifacts WHERE source_url=%s AND "
            "captured_at>clock_timestamp()-interval '1 day' AND expires_at>clock_timestamp() "
            "ORDER BY captured_at DESC,id DESC LIMIT 1",
            (url,),
        ).fetchone()
        artifact = artifact_row(conn, cached["id"]) if cached else None
        capture = {"url": url, "status": "reused", "purpose": "business_directory"}
        if artifact is None:
            require_acquisition_budget(
                conn, budget, kind="html", requests=1, byte_allowance=(2 << 20) + 1
            )
            result, artifact = capture_site(
                binary, root, environment, folder, url, budget, store, row["base_url"], 0
            )
            capture.update(status=result.get("status"), input_ref=result.get("input_ref"))
        declared = (
            listing(row, artifact, store.read(artifact.sha256, max_bytes=2 << 20))
            if artifact
            else None
        )
        return artifact, declared, capture
    return None, None, None


def head(conn, business_id):
    return conn.execute(
        "SELECT entity_id,payload,recorded_at FROM audit_events "
        "WHERE action='discovery.identity_checked' AND entity_id=%s "
        "ORDER BY recorded_at DESC,id DESC LIMIT 1",
        (business_id,),
    ).fetchone()


def derive(conn, store, root, binary, artifact_root, folder, current, *, policy_version=POLICY):
    from bizdar.discovery.research import registry_record
    from bizdar.discovery.search_cache import validate_report

    payload = current["payload"]
    if policy_version not in SEARCH_POLICIES:
        raise ValueError("unsupported explicit-directory policy")
    row = registry_record(conn, payload["source_record_id"])
    expected = queries(row, policy_version=SEARCH_POLICIES[policy_version])
    if (
        not expected
        or row["business_id"] != current["entity_id"]
        or row["identity_revision"] != payload["business_identity_revision"]
        or hashlib.sha256(canonical(row["fields"])).hexdigest() != payload["source_fields_sha256"]
    ):
        return None
    store.read(row["fields"]["raw_artifact_sha256"], max_bytes=8 << 20)
    result = strict_json(store.read(payload["result_ref"][11:], max_bytes=256 << 10).decode())
    if result.get("outcome") != "unresolved" or not result.get("search_input_ref"):
        return None
    request = strict_json(store.read(result["search_input_ref"][11:], max_bytes=1 << 20).decode())
    if request.get("query") != expected[0]:
        return None
    reports = conn.execute(
        "SELECT payload->>'report_ref' AS ref FROM audit_events WHERE "
        "action='discovery.search_retained' AND payload->>'input_ref'=%s "
        "ORDER BY recorded_at DESC,id DESC LIMIT 8",
        (result["search_input_ref"],),
    ).fetchall()
    search, search_ref = None, None
    additional_searches = []
    for event in reports:
        report = strict_json(store.read(event["ref"][11:], max_bytes=64 << 10).decode())
        at = datetime.fromisoformat(report["captured_at"].replace("Z", "+00:00"))
        if report.get("artifact") != result.get("search_ref") or at > current[
            "recorded_at"
        ] + timedelta(seconds=60):
            continue
        validate_report(conn, store, root, binary, artifact_root, folder, request, report)
        searches = [{"request": request, "report": report}]
        if (
            policy_version
            in {
                POLICY,
                "explicit-directory-website-gap-v4",
                "explicit-directory-website-gap-v5",
                "explicit-directory-website-gap-v6",
            }
            and result.get("directory_searches") is not None
        ):
            searches = result["directory_searches"]
            if (
                not isinstance(searches, list)
                or len(searches) != 2
                or searches[0] != {"request": request, "report": report}
            ):
                return None
            other = searches[1]
            validate_report(
                conn, store, root, binary, artifact_root, folder, other["request"], other["report"]
            )
            other_report = other["report"]
            if datetime.fromisoformat(other_report["captured_at"].replace("Z", "+00:00")) > (
                current["recorded_at"] + timedelta(seconds=60)
            ):
                return None
            encoded = canonical(other_report)
            ref = "urn:sha256:" + hashlib.sha256(encoded).hexdigest()
            if store.read(ref[11:], max_bytes=64 << 10) != encoded:
                raise ValueError("directory supplemental report differs from retained bytes")
            digest = other_report["artifact"]["sha256"]
            additional_searches = [
                {"search_report_ref": ref, "search_body_path": f"sha256/{digest[:2]}/{digest}"}
            ]
        search = review_searches(
            row,
            searches,
            store,
            expected[:1],
            policy_version=SEARCH_POLICIES[policy_version],
        )
        search_ref = event["ref"]
        break
    if search is None:
        return None
    identifiers = [result.get("directory_artifact_id")]
    identifiers.extend(check.get("site_artifact_id") for check in result.get("checks", []))
    for identifier in dict.fromkeys(i for i in identifiers if i):
        artifact = artifact_row(conn, identifier)
        if artifact is None or host(str(artifact.source_url)) != DIRECTORY_HOST:
            continue
        declared = listing(
            row,
            artifact,
            store.read(artifact.sha256, max_bytes=2 << 20),
            policy_version=policy_version,
        )
        if declared is None or declared["state"] != "missing":
            continue
        expiry = min(
            datetime.fromisoformat(search["valid_until"]), artifact.captured_at + timedelta(days=1)
        )
        proof = dict(
            search,
            version=policy_version,
            problem="no_website_listed",
            label="No website listed",
            identity_ref=payload["result_ref"],
            search_report_ref=search_ref,
            search_body_path=f"sha256/{report['artifact']['sha256'][:2]}/{report['artifact']['sha256']}",
            source_record_id=str(row["source_record_id"]),
            source_fields_sha256=payload["source_fields_sha256"],
            business_identity_revision=row["identity_revision"],
            source_artifact_id=str(artifact.artifact_id),
            source_capture_path=artifact.path,
            listing_url=str(artifact.source_url),
            quote=declared["quote"],
            captured_at=artifact.captured_at.isoformat(),
            checked_at=max(
                datetime.fromisoformat(search["checked_at"]), artifact.captured_at
            ).isoformat(),
            valid_until=expiry.isoformat(),
        )
        if additional_searches:
            proof["additional_searches"] = additional_searches
        return proof
    return None


def record(conn, store, root, binary, artifact_root, folder, business_id, expected_ref):
    with conn.transaction():
        conn.execute(
            "SELECT pg_advisory_xact_lock(hashtext(current_database()),hashtext("
            "(SELECT n.nspname FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace "
            "WHERE c.oid='businesses'::regclass)||':business-ancestry'))"
        )
        current = head(conn, business_id)
        if current is None or current["payload"].get("result_ref") != expected_ref:
            return False
        if conn.execute(
            "SELECT 1 FROM audit_events WHERE entity_id=%s "
            "AND action='discovery.directory_presence_checked' "
            "AND payload->>'version'=%s AND payload->>'identity_ref'=%s LIMIT 1",
            (business_id, POLICY, expected_ref),
        ).fetchone():
            return False
        try:
            from bizdar.discovery.research import registry_record

            source = registry_record(conn, current["payload"]["source_record_id"])
            conn.execute(
                "SELECT id FROM source_registry WHERE id=%s FOR SHARE", (source["source_id"],)
            )
            conn.execute("SELECT id FROM businesses WHERE id=%s FOR SHARE", (business_id,))
            proof = derive(conn, store, root, binary, artifact_root, folder, current)
        except (ValueError, OSError, KeyError, TypeError, RuntimeError):
            proof = None
        payload = {"version": POLICY, "identity_ref": expected_ref, "outcome": "no_supported_gap"}
        if proof is not None:
            saved = store.put(io.BytesIO(canonical(proof)), max_bytes=256 << 10)
            payload.update(outcome="no_website_listed", proof_ref=saved.ref)
        _audit(
            conn,
            business_id,
            "discovery.directory_presence_checked",
            payload,
            reason="Explicit missing website field, registry phone and complete counter-search",
        )
        return proof is not None


def review_records(conn, store, root, binary, artifact_root, *, limit=50):
    rows = conn.execute(
        "WITH latest AS(SELECT DISTINCT ON(entity_id) entity_id,payload,recorded_at "
        "FROM audit_events "
        "WHERE action='discovery.identity_checked' "
        "ORDER BY entity_id,recorded_at DESC,id DESC) "
        "SELECT a.entity_id,a.payload FROM latest a JOIN source_records r "
        "ON r.id::text=a.payload->>'source_record_id' WHERE a.payload->>'outcome'='unresolved' "
        "AND r.fields->'normalized'->>'business_phone' IS NOT NULL AND NOT EXISTS("
        "SELECT 1 FROM audit_events p WHERE p.entity_id=a.entity_id "
        "AND p.action='discovery.directory_presence_checked' AND p.payload->>'version'=%s "
        "AND p.payload->>'identity_ref'=a.payload->>'result_ref') "
        "ORDER BY a.recorded_at DESC,a.entity_id LIMIT %s",
        (POLICY, limit),
    ).fetchall()
    found = 0
    with tempfile.TemporaryDirectory(prefix="bizdar-directory-review-") as temporary:
        for row in rows:
            found += record(
                conn,
                store,
                root,
                binary,
                artifact_root,
                Path(temporary),
                row["entity_id"],
                row["payload"]["result_ref"],
            )
    return {"processed": len(rows), "new_findings": found}


def current_reviews(conn, store, root, artifact_root):
    rows = conn.execute(
        "SELECT DISTINCT entity_id FROM audit_events "
        "WHERE action='discovery.directory_presence_checked' "
        "AND payload->>'version'=ANY(%s::text[]) "
        "AND payload->>'outcome'='no_website_listed'",
        (sorted(SEARCH_POLICIES),),
    ).fetchall()
    leads = []
    for row in rows:
        try:
            snapshot = current_snapshot(conn, store, root, artifact_root, row["entity_id"])
            source = snapshot.row
            leads.append(
                dict(
                    snapshot.proof,
                    kind="no_website_review",
                    proof_ref=snapshot.proof_ref,
                    business_id=str(snapshot.business_id),
                    canonical_name=source["canonical_name"],
                    country=source["country"],
                    display_name=(
                        research_names(source["canonical_name"])
                        if snapshot.proof["version"]
                        in {
                            POLICY,
                            "explicit-directory-website-gap-v5",
                            "explicit-directory-website-gap-v6",
                        }
                        else trading_names(source["canonical_name"])
                    )[0],
                    domain=None,
                    summary={"label": snapshot.proof["label"]},
                )
            )
        except (ValueError, OSError, KeyError, TypeError, RuntimeError):
            continue
    return leads
