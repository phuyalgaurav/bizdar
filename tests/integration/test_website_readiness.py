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
        # Lead visibility replays its own identity, independent of the bounded
        # diagnostics list used by the workbench.
        from bizdar.discovery.readiness import current_reviews

        assert len(current_reviews(conn, store)) == 1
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


def test_expired_placeholder_capture_is_not_reused_as_a_fresh_lead(database, identity_candidate):
    from datetime import timedelta

    from bizdar.discovery.research import IdentityInput, enqueue_research, reuse_identity
    from bizdar.platform.jobs import JobQueue

    store, claim, packet, row, _, _ = identity_candidate
    body = (
        b'<meta property="og:site_name" content="Synthetic Cafe">'
        b"<h1>Coming Soon</h1><p>519-217-2389</p>"
    )
    saved = store.put(io.BytesIO(body), max_bytes=4096)
    artifact = EvidenceArtifact(
        artifact_id=uuid4(),
        sha256=saved.sha256,
        path=saved.path,
        source_url="https://example.com/",
        captured_at=datetime.now(UTC) - timedelta(days=2),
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
        artifact=artifact,
        body=body,
    )
    with database.connect() as conn:
        publish_identity(
            conn,
            store,
            claim,
            packet,
            row,
            {"outcome": "verified", "identity": check.model_dump(mode="json")},
            [artifact],
        )
        enqueue_research(conn, store, "b" * 64, ["CA"], 1)
        refresh = JobQueue(conn).claim("refresh-test", job_types=["identity_resolve"])
        payload = IdentityInput.model_validate_json(
            store.read(refresh.payload_ref[11:], max_bytes=65536)
        )
        assert reuse_identity(conn, store, refresh, payload) is None
        assert (
            conn.execute("SELECT status FROM jobs WHERE id=%s", (refresh.job_id,)).fetchone()[
                "status"
            ]
            == "running"
        )
        assert store.read(saved.sha256, max_bytes=4096) == body
