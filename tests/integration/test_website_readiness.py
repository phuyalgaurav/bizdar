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


@pytest.fixture
def placeholder_identity(database, identity_candidate, request):
    store, claim, packet, row, _, _ = identity_candidate
    params = getattr(request, "param", {})
    functional = params.get("functional", False)
    body = (
        b'<meta property="og:site_name" content="Synthetic Cafe"><h1>Coming Soon</h1>'
        b"<p>Synthetic Cafe, 519-217-2389. A new website is taking shape.</p>"
    )
    if params.get("body_notice"):
        body = (
            b'<meta property="og:site_name" content="Synthetic Cafe"><h1>Synthetic Cafe</h1>'
            b"<div>The website is under construction. Please do visit us later!</div>"
            b"<p>Synthetic Cafe, 519-217-2389.</p>"
        )
    body = (
        b'<html lang="en">'
        + body
        + (b'<a href="/services">Our Services</a>' if functional else b"")
        + b"</html>"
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
    return store, packet, row, site


@pytest.mark.parametrize("held", [None, "source", "domain", "expired", "revision"])
def test_prelaunch_review_is_replayed_and_excluded_when_held(
    database, placeholder_identity, tmp_path, held
):
    store, packet, row, site = placeholder_identity
    with database.connect() as conn:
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
        assert data["review_ranked_count"] == 1
        priority = data["prospects"][0]["review_priority"]
        assert priority["problem"] == "homepage_not_launched" and priority["position"] == 1
        assert priority["proof_ref"].startswith("record:")
    else:
        assert data["review_priority"]["entries"] == []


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


@pytest.mark.parametrize(
    "placeholder_identity,expected",
    [({}, 1), ({"body_notice": True}, 1), ({"functional": True}, 0)],
    indirect=["placeholder_identity"],
)
def test_current_build_gap_enters_correct_service_and_restricted_rank(
    database, runtime_roles, placeholder_identity, tmp_path, expected
):
    from psycopg.conninfo import make_conninfo
    from test_score_worker import BoundaryBackend

    from bizdar.contracts.intelligence import ScoreJobInput
    from bizdar.discovery.intelligence import CAMPAIGN_ID, enqueue_sites, publish_sites
    from bizdar.features.worker import run_once

    store, packet, _, _ = placeholder_identity
    with database.connect() as conn:
        assert enqueue_sites(conn, store, "e" * 64, limit=1)["enqueued"] == 1
        job = conn.execute("SELECT payload_ref FROM jobs WHERE job_type='score'").fetchone()
        request = ScoreJobInput.model_validate_json(
            store.read(job["payload_ref"][11:], max_bytes=256 << 10)
        )
        assert request.service == ("website_creation" if expected else "website_repair")
    worker_dsn = make_conninfo(
        database.dsn, user=runtime_roles.names["worker"], password=runtime_roles.passwords["worker"]
    )
    backend = BoundaryBackend()
    assert run_once(worker_dsn, tmp_path / "artifacts", backend)
    assert backend.calls == 1
    with database.connect() as conn, runtime_roles.connect("worker") as worker:
        report = publish_sites(conn, worker, store, "e" * 64)
        assert report["published"] and report["ranked_entries"] == expected
        assert conn.execute("SELECT count(*) n FROM ranking_entries").fetchone()["n"] == expected
        if expected:
            assert (
                conn.execute(
                    "SELECT service FROM opportunities WHERE business_id=%s", (packet.business_id,)
                ).fetchone()["service"]
                == "website_creation"
            )
            # Current suppression clears the head without removing historical evidence.
            conn.execute(
                "INSERT INTO suppressions(id,scope,target_key,reason,effective_at) "
                "VALUES (%s,'business',%s,'test',clock_timestamp())",
                (uuid4(), str(packet.business_id)),
            )
            assert publish_sites(conn, worker, store, "e" * 64)["ranked_entries"] == 0
            head = conn.execute(
                "SELECT r.snapshot FROM campaign_rank_heads h JOIN ranking_runs r ON r.id=h.run_id "
                "WHERE h.campaign_id=%s",
                (CAMPAIGN_ID,),
            ).fetchone()
            assert head["snapshot"]["entries"] == []


def test_queued_creation_publication_rechecks_capture_expiry(
    database, runtime_roles, placeholder_identity, tmp_path, monkeypatch
):
    from test_score_worker import BoundaryBackend

    from bizdar.discovery import intelligence
    from bizdar.features.worker import run_once

    store, _, _, site = placeholder_identity
    with database.connect() as conn:
        assert intelligence.enqueue_sites(conn, store, "e" * 64, limit=1)["enqueued"] == 1
    assert run_once(database.dsn, tmp_path / "artifacts", BoundaryBackend())
    with database.connect() as conn, runtime_roles.connect("worker") as worker:
        # Simulate interruption after the real publication job has been queued.
        with monkeypatch.context() as pause:
            pause.setattr(intelligence, "publish_pending", lambda *args, **kwargs: None)
            report = intelligence.publish_sites(conn, worker, store, "e" * 64)
            assert not report["published"]
        pending = conn.execute(
            "SELECT id FROM jobs WHERE job_type='rank_refresh' AND status='pending'"
        ).fetchone()
        assert pending is not None
        conn.execute(
            "UPDATE evidence_artifacts SET expires_at=clock_timestamp()-interval '1 second' "
            "WHERE id=%s",
            (site.artifact_id,),
        )
        intelligence.publish_pending(conn, worker, store)
        assert (
            conn.execute("SELECT status FROM jobs WHERE id=%s", (pending["id"],)).fetchone()[
                "status"
            ]
            == "dead"
        )
        assert conn.execute("SELECT count(*) n FROM ranking_runs").fetchone()["n"] == 0
