"""Real SQL publication/invalidation for measured customer paths, using synthetic HTTP reports."""

import io
import json
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from psycopg.conninfo import make_conninfo
from test_acquisition_ingest import ingest_snapshot as ingest_snapshot
from test_identity_research import identity_candidate as identity_candidate

from bizdar.api.data import WorkbenchData
from bizdar.contracts.api import SuppressionCommand
from bizdar.discovery.pipeline import _audit
from bizdar.discovery.preview import canonical
from bizdar.discovery.research import publish_identity
from bizdar.discovery.site_audit import (
    audit_candidates,
    collect_measurements,
    current_identity,
    publish_audit,
)
from bizdar.platform.suppressions import suppress

pytestmark = pytest.mark.integration


def test_fresh_identity_is_audited_before_recipe_replays_and_old_work_remains_eligible(database):
    old, fresh, changed, current, unresolved = [uuid4() for _ in range(5)]
    with database.connect() as conn:
        for ident in (old, fresh, changed, current, unresolved):
            _audit(
                conn,
                ident,
                "discovery.identity_checked",
                {
                    "outcome": "unresolved" if ident == unresolved else "verified",
                    "result_ref": f"urn:sha256:{str(ident).replace('-', '') * 2}",
                },
            )
        for ident in (old, changed, current):
            _audit(
                conn,
                ident,
                "discovery.site_audited",
                {
                    "identity_ref": "previous-identity"
                    if ident == changed
                    else f"urn:sha256:{str(ident).replace('-', '') * 2}",
                    "recipe_sha256": "current" if ident == current else "old-recipe",
                },
            )
        # Make the replay backlog's identity newest: novelty must take priority
        # over timestamp ordering alone. A changed identity also needs a check.
        _audit(
            conn,
            old,
            "discovery.identity_checked",
            {"outcome": "verified", "result_ref": f"urn:sha256:{str(old).replace('-', '') * 2}"},
        )
        assert [row["entity_id"] for row in audit_candidates(conn, "current", 1)] == [changed]
        selected = [row["entity_id"] for row in audit_candidates(conn, "current", 5)]
        assert selected == [changed, fresh, old]


@pytest.fixture
def audited_paths(database, identity_candidate):
    store, claim, packet, row, result, artifacts = identity_candidate
    with database.connect() as conn:
        publish_identity(conn, store, claim, packet, row, result, artifacts)
        identity = current_identity(conn, store, packet.business_id)
        budget = conn.execute(
            "INSERT INTO resource_budgets(scope_key,window_start,window_end,"
            "max_requests,max_bytes) "
            "VALUES ('synthetic-site-audit',clock_timestamp()-interval '1 hour',"
            "clock_timestamp()+interval '1 day',1000,8388608) RETURNING id"
        ).fetchone()["id"]
    number = 0

    def capture(url):
        nonlocal number
        number += 1
        status = 200 if url == "https://example.com/" else 404
        raw = b'<a href="/contact/">Contact us</a>'
        reservation = uuid4()
        with database.connect() as conn:
            conn.execute(
                "SELECT bizdar_reserve_budget(%s,%s,1,%s,'conservative')",
                (reservation, budget, len(raw)),
            )
            conn.execute("SELECT bizdar_settle_budget(%s,1,%s)", (reservation, len(raw)))
        request = store.put(io.BytesIO(canonical({"url": url})), max_bytes=4096)
        page = {
            "requested_url": url,
            "source_url": url,
            "captured_at": (
                datetime.now(UTC) - timedelta(minutes=1) + timedelta(seconds=number * 3)
            ).isoformat(),
            "hops": [
                {
                    "url": url,
                    "status": status,
                    "reservation_id": str(reservation),
                    "body_bytes": len(raw),
                    "policy_rule": "synthetic-test",
                }
            ],
        }
        response = {
            "version": "web-capture-run-v2",
            "input_ref": request.ref,
            "status": "captured" if status == 200 else "failed",
            "capture": {"capture": page},
        }
        if status == 200:
            body = store.put(io.BytesIO(raw), max_bytes=4096)
            page.update(
                artifact={"sha256": body.sha256, "byte_count": body.byte_count},
                mime_type="text/html",
            )
        else:
            response["error"] = "web HTTP status 404"
        return response

    return store, identity, collect_measurements(store, identity, capture)


def test_published_fault_is_replayable_and_readable_by_restricted_workbench(
    database, runtime_roles, audited_paths, tmp_path
):
    store, identity, measurements = audited_paths
    with database.connect() as conn:
        result = publish_audit(conn, store, identity, measurements, "a" * 64)
        saved = conn.execute(
            "SELECT payload FROM audit_events WHERE action='discovery.site_audited'"
        ).fetchone()["payload"]
        assert result["confirmed_faults"] == 1
        assert store.read(saved["result_ref"][11:], max_bytes=256 << 10)
        assert store.read(saved["measurements_ref"][11:], max_bytes=65536)
    reader = make_conninfo(
        database.dsn, user=runtime_roles.names["reader"], password=runtime_roles.passwords["reader"]
    )
    data = WorkbenchData(reader, reader, tmp_path / "artifacts").discovery()
    assert data["corroborated_sites"] == 1
    assert data["audited_sites"] == 1
    assert data["confirmed_site_faults"] == 1
    assert data["qualified_today"] == 0
    assert data["site_audits"][0]["intent"] == "unknown"


def test_replayed_audit_does_not_outlive_the_underlying_transport_reports(
    database, audited_paths, tmp_path
):
    store, identity, measurements = audited_paths
    with database.connect() as conn:
        result = publish_audit(conn, store, identity, measurements, "a" * 64)
        _audit(
            conn,
            identity.business_id,
            "discovery.site_audited",
            {
                **result,
                "valid_until": (datetime.now(UTC) - timedelta(seconds=1)).isoformat(),
            },
        )
    data = WorkbenchData(database.dsn, database.dsn, tmp_path / "artifacts").discovery()
    assert data["corroborated_sites"] == 1
    assert data["audited_sites"] == 0


@pytest.mark.parametrize("kind", ["missing", "uncertain", "wrong_bytes"])
def test_fault_cannot_publish_without_its_completed_request_accounting(
    database, audited_paths, kind
):
    store, identity, measurements = audited_paths
    report = json.loads(
        store.read(measurements["pages"][1]["report_refs"][0][11:], max_bytes=65536)
    )
    reservation = report["capture"]["capture"]["hops"][0]["reservation_id"]
    with database.connect() as conn:
        if kind == "missing":
            conn.execute("DELETE FROM budget_reservations WHERE id=%s", (reservation,))
        elif kind == "uncertain":
            conn.execute(
                "UPDATE budget_reservations SET state='held',requests_used=NULL,"
                "bytes_used=NULL,settled_at=NULL WHERE id=%s",
                (reservation,),
            )
        else:
            conn.execute("UPDATE budget_reservations SET bytes_used=0 WHERE id=%s", (reservation,))
        with pytest.raises(ValueError, match="complete shared-ledger accounting"):
            publish_audit(conn, store, identity, measurements, "a" * 64)
        assert (
            conn.execute(
                "SELECT count(*) AS n FROM audit_events WHERE action='discovery.site_audited'"
            ).fetchone()["n"]
            == 0
        )


def hold_identity(conn, identity, kind):
    if kind == "source_hold":
        conn.execute(
            "UPDATE source_registry SET policy_status='denied' WHERE id=%s",
            (identity.row["source_id"],),
        )
    elif kind == "source_changed":
        conn.execute(
            "UPDATE source_records SET fields=fields||'{\"changed\":true}'::jsonb WHERE id=%s",
            (identity.row["source_record_id"],),
        )
    elif kind == "closed":
        conn.execute(
            "UPDATE businesses SET operating_state='closed' WHERE id=%s", (identity.business_id,)
        )
    elif kind == "domain_suppression":
        suppress(
            conn,
            SuppressionCommand(
                schema_version="1.0",
                suppression_id=uuid4(),
                scope="domain",
                target_key="example.com",
                reason="Synthetic opt-out",
                effective_at=datetime.now(UTC),
            ),
        )
    elif kind == "evidence_expired":
        conn.execute(
            "UPDATE evidence_artifacts SET expires_at=clock_timestamp()-interval '1 second' "
            "WHERE id=%s",
            (identity.artifact.artifact_id,),
        )
    else:
        _audit(
            conn,
            identity.business_id,
            "discovery.identity_checked",
            {
                **identity.payload,
                "outcome": "unresolved",
                "identity": None,
            },
        )


@pytest.mark.parametrize(
    "kind",
    [
        "source_hold",
        "source_changed",
        "closed",
        "domain_suppression",
        "evidence_expired",
        "newer_unresolved_identity",
    ],
)
def test_changed_identity_cannot_publish_stale_customer_path_results(database, audited_paths, kind):
    store, identity, measurements = audited_paths
    with database.connect() as conn:
        hold_identity(conn, identity, kind)
        with pytest.raises(ValueError):
            publish_audit(conn, store, identity, measurements, "a" * 64)
        assert (
            conn.execute(
                "SELECT count(*) AS n FROM audit_events WHERE action='discovery.site_audited'"
            ).fetchone()["n"]
            == 0
        )


@pytest.mark.parametrize(
    "kind",
    [
        "source_hold",
        "source_changed",
        "closed",
        "domain_suppression",
        "evidence_expired",
        "newer_unresolved_identity",
    ],
)
def test_workbench_holds_previous_audit_as_soon_as_identity_changes(
    database, audited_paths, kind, tmp_path
):
    store, identity, measurements = audited_paths
    data = WorkbenchData(database.dsn, database.dsn, tmp_path / "artifacts")
    with database.connect() as conn:
        publish_audit(conn, store, identity, measurements, "a" * 64)
    assert data.discovery()["confirmed_site_faults"] == 1
    with database.connect() as conn:
        hold_identity(conn, identity, kind)
    assert data.discovery()["audited_sites"] == 0
    assert data.discovery()["corroborated_sites"] == 0
