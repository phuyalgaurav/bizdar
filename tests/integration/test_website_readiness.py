"""Real SQL proof replay keeps website build reviews separate from repair/model ranks."""

import io
from datetime import UTC, datetime
from uuid import uuid4

import pytest
from test_identity_research import identity_candidate as identity_candidate
from test_identity_research import ingest_snapshot as ingest_snapshot

from bizdar.api.data import WorkbenchData
from bizdar.contracts.acquisition import EvidenceArtifact
from bizdar.discovery.identity import verify_site_identity
from bizdar.discovery.research import publish_identity

pytestmark = pytest.mark.integration


@pytest.mark.parametrize("held", [None, "source", "domain", "expired", "revision"])
def test_prelaunch_review_is_replayed_and_excluded_when_held(
    database, identity_candidate, tmp_path, held
):
    store, claim, packet, row, _, _ = identity_candidate
    body = (
        b'<meta property="og:site_name" content="Synthetic Cafe"><h1>Coming Soon</h1>'
        b"<p>Synthetic Cafe, 519-217-2389. A new website is taking shape.</p>"
    )
    saved = store.put(io.BytesIO(body), max_bytes=4096)
    site = EvidenceArtifact(
        artifact_id=uuid4(),
        sha256=saved.sha256,
        path=saved.path,
        source_url="https://example.com/",
        captured_at=datetime.now(UTC),
        mime_type="text/html",
        byte_count=saved.byte_count,
    )
    check = verify_site_identity(
        business_id=packet.business_id,
        source_record_id=packet.source_record_id,
        registry_artifact_id=row["fields"]["evidence_artifact_id"],
        name=row["canonical_name"],
        country=row["country"],
        phone="5192172389",
        artifact=site,
        body=body,
    )
    assert check.outcome == "verified"
    with database.connect() as conn:
        publish_identity(
            conn,
            store,
            claim,
            packet,
            row,
            {"outcome": "verified", "identity": check.model_dump(mode="json")},
            [site],
        )
        if held == "source":
            conn.execute(
                "UPDATE source_registry SET policy_status='denied' WHERE id=%s", (row["source_id"],)
            )
        if held == "domain":
            conn.execute(
                "INSERT INTO suppressions(id,scope,target_key,reason,effective_at) "
                "VALUES (%s,'domain','example.com','test',clock_timestamp())",
                (uuid4(),),
            )
        if held == "expired":
            conn.execute(
                "UPDATE evidence_artifacts SET expires_at=clock_timestamp()-interval '1 second' "
                "WHERE id=%s",
                (site.artifact_id,),
            )
        if held == "revision":
            conn.execute(
                "UPDATE businesses SET canonical_name='Changed business name' WHERE id=%s",
                (packet.business_id,),
            )
    data = WorkbenchData(database.dsn, database.dsn, tmp_path / "artifacts").discovery()
    assert data["website_build_review_count"] == int(held is None)
    assert data["confirmed_repair_count"] == 0
    if held is None:
        assert data["prospects"][0]["kind"] == "website_build_review"
        assert data["prospects"][0]["quote"] == "Coming Soon"
        assert not data["daily_deliveries"]
