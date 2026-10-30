"""Fresh discovery and direct-site work must not starve behind unresolved searches."""

import io
from datetime import UTC, datetime, timedelta

import pytest
from test_acquisition_ingest import ingest_snapshot as ingest_snapshot
from test_acquisition_ingest import queued

from bizdar.discovery.pipeline import _audit
from bizdar.discovery.research import enqueue_research
from bizdar.ingest.worker import run_once
from bizdar.platform.jobs import JobQueue

pytestmark = pytest.mark.integration


@pytest.fixture
def intake(database, ingest_snapshot, tmp_path, request):
    run, policy, store = ingest_snapshot
    count = getattr(request, "param", 8)
    raw = b"business_name,business_id,country_code,business_phone,website\n" + b"".join(
        f"Synthetic {'Site' if i % 2 else 'Phone'} {i},{i:03d},CA,"
        f"519-217-{2380 + i},"
        f"{'https://site-' + str(i) + '.example.com/' if i % 2 else ''}\n".encode()
        for i in range(count)
    )
    source = store.put(io.BytesIO(raw), max_bytes=4096)
    run["results"][0]["capture"]["artifact"] = {
        "sha256": source.sha256,
        "byte_count": source.byte_count,
    }
    run["results"][0]["capture"]["hops"][0]["body_bytes"] = source.byte_count
    queued(database, (run, policy, store))
    assert (
        run_once(database.dsn, tmp_path / "artifacts", policy)["counts"]["new_businesses"] == count
    )
    return store


def admitted(conn, ids):
    return conn.execute(
        "SELECT b.id,b.canonical_name,(r.fields->'normalized' ? 'website') AS site,j.* "
        "FROM jobs j JOIN businesses b ON b.id=j.entity_id JOIN source_records r "
        "ON r.id::text=j.extensions->>'identity.source_record_id' "
        "WHERE j.id=ANY(%s::uuid[]) ORDER BY j.created_at,j.id",
        (ids,),
    ).fetchall()


def test_intake_interleaves_direct_sites_with_search_jobs(database, intake):
    with database.connect() as conn:
        ids = enqueue_research(conn, intake, "a" * 64, ["CA"], 4)
        rows = admitted(conn, ids)
        assert [r["site"] for r in rows] == [False, True, False, True]
        assert enqueue_research(conn, intake, "a" * 64, ["CA"], 4) == []


def test_bounded_buffer_admits_fresh_work_while_old_searches_wait(database, intake):
    with database.connect() as conn:
        old = enqueue_research(conn, intake, "a" * 64, ["CA"], 4)
        queue = JobQueue(conn)
        for _ in old:
            claim = queue.claim("buffer-test", lease_seconds=60, job_types=["identity_resolve"])
            queue.fail(
                claim.job_id,
                claim.lease_token,
                kind="search_egress_cooldown",
                retryable=True,
                available_at=datetime.now(UTC) + timedelta(minutes=30),
            )
        before = conn.execute(
            "SELECT id,attempt_count,available_at FROM jobs WHERE id=ANY(%s::uuid[]) ORDER BY id",
            (old,),
        ).fetchall()
        fresh = enqueue_research(conn, intake, "a" * 64, ["CA"], 4, queue_capacity=8)
        assert len(fresh) == 4
        assert enqueue_research(conn, intake, "a" * 64, ["CA"], 4, queue_capacity=8) == []
        assert queue.claim("new-business", job_types=["identity_resolve"]).job_id in fresh
        assert (
            conn.execute(
                "SELECT id,attempt_count,available_at FROM jobs "
                "WHERE id=ANY(%s::uuid[]) ORDER BY id",
                (old,),
            ).fetchall()
            == before
        )


def test_never_checked_businesses_outrank_repeated_unresolved_work(database, intake):
    with database.connect() as conn:
        previous = conn.execute(
            "SELECT id FROM businesses WHERE canonical_name='Synthetic Phone 0'"
        ).fetchone()["id"]
        # Scheduler history only: this annotation is not a publishable identity proof.
        _audit(
            conn,
            previous,
            "discovery.identity_checked",
            {
                "outcome": "unresolved",
                "captured_site_count": 0,
                "reasons": ["no_first_party_registry_phone_and_owned_name_match"],
            },
        )
        ids = enqueue_research(conn, intake, "a" * 64, ["CA"], 6)
        rows = admitted(conn, ids)
        assert len(rows) == 6 and all(r["entity_id"] != previous for r in rows)


def test_refill_accounts_for_searches_already_waiting_in_the_queue(database, intake):
    with database.connect() as conn:
        assert len(enqueue_research(conn, intake, "a" * 64, ["CA"], 4)) == 4
        queue = JobQueue(conn)
        for _ in range(4):
            claim = queue.claim("intake-test", lease_seconds=60, job_types=["identity_resolve"])
            row = admitted(conn, [claim.job_id])[0]
            if row["site"]:
                # Only queue admission is under test, not an identity publication.
                queue.finish(claim.job_id, claim.lease_token, result_ref=claim.payload_ref)
            else:
                queue.fail(
                    claim.job_id,
                    claim.lease_token,
                    kind="search_egress_cooldown",
                    retryable=True,
                    available_at=datetime.now(UTC) + timedelta(minutes=1),
                )
        refill = enqueue_research(conn, intake, "a" * 64, ["CA"], 4)
        assert len(refill) == 2
        assert all(r["site"] for r in admitted(conn, refill))


def test_expired_concrete_homepage_gap_still_gets_refresh_priority(database, intake):
    with database.connect() as conn:
        business = conn.execute(
            "SELECT id FROM businesses WHERE canonical_name='Synthetic Site 7'"
        ).fetchone()["id"]
        _audit(conn, business, "discovery.identity_checked", {"outcome": "verified"})
        _audit(
            conn,
            business,
            "discovery.website_readiness_checked",
            {
                "outcome": "pre_launch",
                "valid_until": (datetime.now(UTC) - timedelta(days=1)).isoformat(),
            },
        )
        ids = enqueue_research(conn, intake, "a" * 64, ["CA"], 1)
        assert admitted(conn, ids)[0]["entity_id"] == business


def test_full_search_lane_cannot_block_direct_site_admission(database, intake):
    with database.connect() as conn:
        # Fill exactly the search lane using current source records; direct
        # candidates remain unqueued. Keep the claims' real retry deadlines.
        phone_records = conn.execute(
            "SELECT r.id FROM source_records r WHERE NOT (r.fields->'normalized' ? 'website')"
        ).fetchall()
        old = enqueue_research(
            conn,
            intake,
            "a" * 64,
            ["CA"],
            4,
            preferred_records=[r["id"] for r in phone_records],
        )
        assert len(old) == 4 and not any(r["site"] for r in admitted(conn, old))
        queue = JobQueue(conn)
        for _ in old:
            claim = queue.claim("lane-test", lease_seconds=60, job_types=["identity_resolve"])
            queue.fail(
                claim.job_id,
                claim.lease_token,
                kind="search_egress_cooldown",
                retryable=True,
                available_at=datetime.now(UTC) + timedelta(minutes=30),
            )
        before = conn.execute(
            "SELECT id,status,attempt_count,available_at FROM jobs "
            "WHERE id=ANY(%s::uuid[]) ORDER BY id",
            (old,),
        ).fetchall()
        fresh = enqueue_research(conn, intake, "a" * 64, ["CA"], 4, queue_capacity=4)
        assert len(fresh) == 4 and all(r["site"] for r in admitted(conn, fresh))
        assert enqueue_research(conn, intake, "a" * 64, ["CA"], 4, queue_capacity=4) == []
        assert queue.claim("direct-work", job_types=["identity_resolve"]).job_id in fresh
        assert (
            conn.execute(
                "SELECT id,status,attempt_count,available_at FROM jobs "
                "WHERE id=ANY(%s::uuid[]) ORDER BY id",
                (old,),
            ).fetchall()
            == before
        )


@pytest.mark.parametrize("intake", [24], indirect=True)
def test_lane_capacity_is_shared_across_research_priorities(database, intake):
    with database.connect() as conn:
        for row in conn.execute("SELECT id FROM businesses ORDER BY canonical_name LIMIT 4"):
            _audit(conn, row["id"], "discovery.identity_checked", {"outcome": "unresolved"})
        ids = enqueue_research(conn, intake, "a" * 64, ["CA"], 4, queue_capacity=4)
        assert len(ids) == 4
        refill = enqueue_research(conn, intake, "a" * 64, ["CA"], 4, queue_capacity=4)
        rows = admitted(conn, ids + refill)
        assert len(rows) == 8
        assert sum(r["site"] for r in rows) == 4
        assert enqueue_research(conn, intake, "a" * 64, ["CA"], 4, queue_capacity=4) == []
