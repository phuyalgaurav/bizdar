"""Bind third-party website-gap scoring to replayable registered-business evidence."""

from uuid import UUID

from bs4 import BeautifulSoup

from bizdar.contracts.acquisition import BusinessEvidence
from bizdar.discovery.directory_presence import current_snapshot

PROOF_KEY = "bizdar.directory_gap_proof_ref"
SCOPE_KEY = "bizdar.identity_scope"
BUSINESS_SCOPE = "registry_directory_business"


def business_evidence(snapshot):
    return BusinessEvidence(
        schema_version="1.0",
        business_id=snapshot.business_id,
        canonical_name=snapshot.row["canonical_name"],
        country=snapshot.row["country"],
        identity_state="business_verified",
        official_url=None,
        identity_evidence_refs=[
            UUID(snapshot.row["fields"]["evidence_artifact_id"]),
            snapshot.artifact.artifact_id,
        ],
        artifacts=[snapshot.artifact],
        missing_fields=[],
        extensions={
            SCOPE_KEY: BUSINESS_SCOPE,
            "bizdar.identity_valid_until": snapshot.proof["valid_until"],
        },
    )


def language(body):
    html = BeautifulSoup(body, "html.parser").find("html")
    value = (html.get("lang", "und") if html else "und").strip().lower() or "und"
    if not 2 <= len(value) <= 20:
        return "und"
    return "en" if value.split("-", 1)[0] == "en" else value


def validate_input(conn, store, root, artifact_root, payload):
    """Recheck current policy, captures, counter-search and exact admission context."""
    ref = payload.extensions.get(PROOF_KEY)
    if not isinstance(ref, str):
        raise ValueError("directory score is missing its proof reference")
    snapshot = current_snapshot(
        conn, store, root, artifact_root, payload.business.business_id, expected_ref=ref
    )
    if (
        payload.business != business_evidence(snapshot)
        or payload.source_id != snapshot.row["source_id"]
        or payload.service != "website_creation"
        or payload.language != language(snapshot.body)
        or payload.cutoff_at != snapshot.recorded_at
        or payload.extensions.get("identity_ref") != snapshot.proof["identity_ref"]
    ):
        raise ValueError("directory score differs from its corroborated business evidence")
    return snapshot


def requires_replay(payload):
    return (
        PROOF_KEY in payload.extensions
        or SCOPE_KEY in payload.business.extensions
        or payload.business.identity_state == "business_verified"
        or (payload.service == "website_creation" and payload.business.official_url is None)
    )
