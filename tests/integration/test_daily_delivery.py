"""Synthetic prospects exercise real qualification, restricted publication and current reads."""

import io
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from uuid import uuid4, uuid5
from zoneinfo import ZoneInfo

import psycopg
import pytest
from psycopg.conninfo import make_conninfo
from psycopg.types.json import Jsonb
from test_acquisition_ingest import ingest_snapshot as ingest_snapshot
from test_acquisition_ingest import queued

from bizdar.api.data import WorkbenchData
from bizdar.contracts.acquisition import EvidenceArtifact
from bizdar.contracts.api import SuppressionCommand
from bizdar.discovery.delivery import publish_qualifications, qualification_order, qualify_repair
from bizdar.discovery.identity import verify_site_identity
from bizdar.discovery.pipeline import NAMESPACE
from bizdar.discovery.preview import canonical
from bizdar.discovery.research import (
    IdentityInput,
    enqueue_research,
    publish_identity,
    registry_record,
)
from bizdar.discovery.site_audit import collect_measurements, current_identity, publish_audit
from bizdar.ingest.worker import run_once
from bizdar.platform.jobs import JobQueue
from bizdar.platform.suppressions import suppress

pytestmark = pytest.mark.integration


@pytest.fixture
def repair_prospects(database, ingest_snapshot, tmp_path, request):
    run, policy, store = ingest_snapshot
    counterevidence = getattr(request, "param", {}).get("counterevidence")
    shared_phone = getattr(request, "param", {}).get("shared_phone", False)
    shared_name = getattr(request, "param", {}).get("shared_name", False)
    record_count = getattr(request, "param", {}).get("record_count", 5)
    raw = b"business_name,business_id,country_code,business_phone\n" + b"".join(
        f"Synthetic Demo Alpha{0 if shared_name else i},{i:03d},CA,"
        f"519-217-238{0 if shared_phone else i}\n".encode()
        for i in range(record_count)
    )
    source = store.put(io.BytesIO(raw), max_bytes=4096)
    run["results"][0]["capture"]["artifact"] = {
        "sha256": source.sha256,
        "byte_count": source.byte_count,
    }
    run["results"][0]["capture"]["hops"][0]["body_bytes"] = source.byte_count
    queued(database, (run, policy, store))
    assert (
        run_once(database.dsn, tmp_path / "artifacts", policy)["counts"]["new_businesses"]
        == record_count
    )
    with database.connect() as conn:
        if getattr(request, "param", {}).get("shared_account"):
            root = conn.execute("SELECT id FROM businesses ORDER BY id LIMIT 1").fetchone()["id"]
            conn.execute("UPDATE businesses SET parent_id=%s WHERE id<>%s", (root, root))
        enqueue_research(conn, store, "a" * 64, ["CA"], min(50, max(10, record_count)))
        budget = conn.execute(
            "INSERT INTO resource_budgets(scope_key,window_start,window_end,"
            "max_requests,max_bytes) "
            "VALUES ('synthetic-deliveries',clock_timestamp()-interval '1 hour',"
            "clock_timestamp()+interval '1 day',1000,8388608) RETURNING id"
        ).fetchone()["id"]
    entries = []
    for index in range(record_count):
        with database.connect() as conn:
            if index and index % 50 == 0:
                enqueue_research(conn, store, "a" * 64, ["CA"], 50)
            claim = JobQueue(conn).claim(
                "synthetic-delivery", lease_seconds=180, job_types=["identity_resolve"]
            )
            packet = IdentityInput.model_validate_json(
                store.read(claim.payload_ref[11:], max_bytes=65536)
            )
            row = registry_record(conn, packet.source_record_id)
            domain_index = 0 if getattr(request, "param", {}).get("shared_domain") else index
            website = f"https://prospect-{domain_index}.example.com/"
            body = (
                f'<meta property="og:site_name" content="{row["canonical_name"]}">'
                f"<p>{row['fields']['normalized']['business_phone']}</p>"
                '<a href="/contact/">Contact us</a>'
            ).encode()
            if language := getattr(request, "param", {}).get("html_language"):
                body = f'<html lang="{language}">'.encode() + body + b"</html>"
            if getattr(request, "param", {}).get("unique_content") or (
                getattr(request, "param", {}).get("unique_first") and index == 0
            ):
                body += f"<p>Location-specific service information {index}</p>".encode()
            if counterevidence == "working_contact":
                body += b'<a href="/real-contact/">Contact our office</a>'
            elif counterevidence == "direct_contact":
                body += b'<a href="mailto:office@example.com">Email us</a>'
            elif counterevidence == "unchecked_contact":
                body += (
                    b'<a href="/contact-two/">Contact the office</a>'
                    b'<a href="/contact-three/">Contact our team</a>'
                )
            elif counterevidence == "unverified_contact":
                body += b'<a href="https://contact.example.net/">Contact us</a>'
            if getattr(request, "param", {}).get("html_padding"):
                body += (
                    "<p>" + " ".join(f"{i:04x} business" for i in range(220)) + "</p>"
                ).encode()
            saved = store.put(io.BytesIO(body), max_bytes=4096)
            artifact = EvidenceArtifact(
                artifact_id=uuid4(),
                sha256=saved.sha256,
                path=saved.path,
                source_url=website,
                mime_type="text/html",
                byte_count=len(body),
                captured_at=datetime.now(UTC) - timedelta(minutes=1),
            )
            identity_check = verify_site_identity(
                business_id=packet.business_id,
                source_record_id=packet.source_record_id,
                registry_artifact_id=row["fields"]["evidence_artifact_id"],
                name=row["canonical_name"],
                country=row["country"],
                phone=row["fields"]["normalized"]["business_phone"],
                artifact=artifact,
                body=body,
            )
            assert identity_check.outcome == "verified"
            publish_identity(
                conn,
                store,
                claim,
                packet,
                row,
                {"outcome": "verified", "identity": identity_check.model_dump(mode="json")},
                [artifact],
            )
            identity = current_identity(conn, store, packet.business_id)
        number = 0

        def capture(url, website=website, body=body):
            nonlocal number
            number += 1
            status = 200 if url == website or url.endswith("/real-contact/") else 404
            data = body if status == 200 else b"Not found"
            reservation = uuid4()
            with database.connect() as conn:
                conn.execute(
                    "SELECT bizdar_reserve_budget(%s,%s,1,%s,'conservative')",
                    (reservation, budget, len(data)),
                )
                conn.execute("SELECT bizdar_settle_budget(%s,1,%s)", (reservation, len(data)))
            request = store.put(io.BytesIO(canonical({"url": url})), max_bytes=4096)
            captured = {
                "requested_url": url,
                "source_url": url,
                "captured_at": (datetime.now(UTC) - timedelta(seconds=30 - number * 3)).isoformat(),
                "hops": [
                    {
                        "url": url,
                        "status": status,
                        "reservation_id": str(reservation),
                        "body_bytes": len(data),
                        "policy_rule": "synthetic-test",
                    }
                ],
            }
            report = {
                "version": "web-capture-run-v2",
                "input_ref": request.ref,
                "status": "captured" if status == 200 else "failed",
                "capture": {"capture": captured},
            }
            if status == 200:
                raw_capture = store.put(io.BytesIO(data), max_bytes=4096)
                captured.update(
                    mime_type="text/html",
                    artifact={
                        "sha256": raw_capture.sha256,
                        "byte_count": raw_capture.byte_count,
                    },
                )
            else:
                report["error"] = "web HTTP status 404"
            return report

        measurements = collect_measurements(store, identity, capture)
        with database.connect() as conn:
            publish_audit(conn, store, identity, measurements, "a" * 64)
            event = conn.execute(
                "SELECT * FROM audit_events WHERE action='discovery.site_audited' "
                "AND entity_id=%s ORDER BY recorded_at DESC,id DESC LIMIT 1",
                (packet.business_id,),
            ).fetchone()
            if counterevidence:
                qualification = None
                context = conn.execute(
                    "SELECT bizdar_repair_proof_context(%s) AS context", (event["id"],)
                ).fetchone()["context"]
                assert context is None
            else:
                qualification, context = qualify_repair(conn, store, event)
        entries.append(
            {
                "qualification": qualification,
                "context": context,
                "identity": identity,
                "measurements": measurements,
                "proof_id": event["id"],
                "event": event,
            }
        )
    return store, entries


@pytest.mark.parametrize(
    "repair_prospects",
    [
        {"counterevidence": value}
        for value in (
            "working_contact",
            "direct_contact",
            "unchecked_contact",
            "unverified_contact",
        )
    ],
    indirect=True,
)
def test_alternatives_block_python_and_sql_target_publication(
    database, runtime_roles, repair_prospects, tmp_path
):
    store, entries = repair_prospects
    entry = entries[0]
    with database.connect() as conn:
        with pytest.raises(ValueError, match="not a target"):
            qualify_repair(conn, store, entry["event"])
    # A caller cannot relabel the fault as a blocked journey at the SQL boundary.
    identity, event = entry["identity"], entry["event"]
    context = {
        "business_id": str(identity.business_id),
        "source_record_id": str(identity.row["source_record_id"]),
        "proof_ref": event["payload"]["result_ref"],
    }
    summary = {
        "policy_version": "measured-repair-qualification-v2",
        "basis": "blocked_customer_journey",
        "service": "website_repair",
        "intent": "unknown",
        "purchase_probability": None,
        "proof_ref": context["proof_ref"],
        "proof_id": str(event["id"]),
        "business_id": context["business_id"],
        "sort_reasons": ["Synthetic claim"],
    }
    with runtime_roles.connect("worker") as conn:
        with pytest.raises(psycopg.errors.InvalidParameterValue, match="no longer current"):
            conn.execute(
                "SELECT bizdar_publish_daily_delivery(%s,%s,%s,%s)",
                (uuid4(), event["id"], Jsonb(context), Jsonb(summary)),
            )
    assert (
        WorkbenchData(database.dsn, database.dsn, tmp_path / "artifacts").discovery()[
            "qualified_count"
        ]
        == 0
    )


def test_legacy_link_fault_proof_is_held_without_erasing_history(
    database, runtime_roles, repair_prospects, tmp_path
):
    store, entries = repair_prospects
    entry = entries[0]
    with runtime_roles.connect("worker") as conn:
        publish(conn, entry)
    legacy = {**entry["measurements"], "version": "customer-path-measurements-v2"}
    with database.connect() as conn:
        result = publish_audit(conn, store, entry["identity"], legacy, "c" * 64)
        assert result["version"] == "customer-path-audit-v1"
        assert conn.execute("SELECT count(*) AS n FROM daily_deliveries").fetchone()["n"] == 1
        assert not conn.execute(
            "SELECT bizdar_daily_delivery_current(id) AS current FROM daily_deliveries"
        ).fetchone()["current"]
    assert (
        WorkbenchData(database.dsn, database.dsn, tmp_path / "artifacts").discovery()[
            "qualified_count"
        ]
        == 0
    )


def publish(conn, entry, *, summary=None):
    q = entry["qualification"]
    return conn.execute(
        "SELECT bizdar_publish_daily_delivery(%s,%s,%s,%s) AS result",
        (
            uuid5(NAMESPACE, "first-daily-delivery:" + str(q.business_id)),
            q.proof_id,
            Jsonb(entry["context"]),
            Jsonb(summary or q.model_dump(mode="json")),
        ),
    ).fetchone()["result"]


def test_concurrent_workers_publish_all_distinct_prospects_without_a_daily_cap(
    database, runtime_roles, repair_prospects, tmp_path
):
    _, entries = repair_prospects

    def deliver(entry):
        with runtime_roles.connect("worker") as conn:
            conn.execute("SET TIME ZONE 'America/Adak'")
            return publish(conn, entry)

    with ThreadPoolExecutor(max_workers=5) as pool:
        results = list(pool.map(deliver, entries))
    assert sum(r["new_delivery"] for r in results) == 5
    assert sum(deliver(e)["new_delivery"] for e in entries) == 0
    reader = make_conninfo(
        database.dsn, user=runtime_roles.names["reader"], password=runtime_roles.passwords["reader"]
    )
    data = WorkbenchData(reader, reader, tmp_path / "artifacts").discovery()
    assert data["qualified_today"] == 5
    assert data["delivery_history_today"] == 5
    assert [d["rank_position"] for d in data["daily_deliveries"]] == [1, 2, 3, 4, 5]
    assert data["review_ranked_count"] == 5
    assert [d["review_priority"]["position"] for d in data["prospects"]] == [1, 2, 3, 4, 5]
    assert all(
        d["review_priority"]["problem"] == "confirmed_customer_path_failure"
        for d in data["prospects"]
    )
    assert all(
        d["delivery_day"] == datetime.now(ZoneInfo("Asia/Kathmandu")).date()
        for d in data["daily_deliveries"]
    )
    assert len({d["domain"] for d in data["daily_deliveries"]}) == 5
    assert all(d["summary"]["purchase_probability"] is None for d in data["daily_deliveries"])
    assert all(d["same_measured_indicators"] for d in data["daily_deliveries"])


def test_current_holds_are_replaced_without_erasing_first_delivery_history(
    database, runtime_roles, repair_prospects, tmp_path
):
    _, entries = repair_prospects
    with runtime_roles.connect("worker") as conn:
        for entry in entries[:3]:
            assert publish(conn, entry)["new_delivery"]
    data = WorkbenchData(database.dsn, database.dsn, tmp_path / "artifacts")
    with runtime_roles.connect("operator") as conn:
        suppress(
            conn,
            SuppressionCommand(
                schema_version="1.0",
                suppression_id=uuid4(),
                scope="domain",
                target_key=entries[0]["context"]["domain"],
                reason="Synthetic opt-out",
                effective_at=datetime.now(UTC),
            ),
        )
    assert data.discovery()["qualified_today"] == 2
    with runtime_roles.connect("worker") as conn:
        assert publish(conn, entries[3])["new_delivery"]
    progress = data.discovery()
    assert progress["qualified_today"] == 3
    assert progress["delivery_history_today"] == 4
    assert progress["held_deliveries_today"] == 1


def test_fresh_proof_updates_the_same_delivery_and_retains_both_evidence_versions(
    database, runtime_roles, repair_prospects, tmp_path
):
    store, entries = repair_prospects
    entry = entries[0]
    with runtime_roles.connect("worker") as conn:
        first = publish(conn, entry)
    with database.connect() as conn:
        publish_audit(conn, store, entry["identity"], entry["measurements"], "b" * 64)
        event = conn.execute(
            "SELECT * FROM audit_events WHERE action='discovery.site_audited' "
            "AND entity_id=%s ORDER BY recorded_at DESC,id DESC LIMIT 1",
            (entry["qualification"].business_id,),
        ).fetchone()
        q, context = qualify_repair(conn, store, event)
    data = WorkbenchData(database.dsn, database.dsn, tmp_path / "artifacts")
    assert data.discovery()["qualified_today"] == 0
    with runtime_roles.connect("worker") as conn:
        refreshed = publish(conn, {"qualification": q, "context": context})
    assert refreshed["delivery_id"] == first["delivery_id"]
    assert not refreshed["new_delivery"]
    assert data.discovery()["qualified_today"] == 1
    with database.connect() as conn:
        assert conn.execute("SELECT count(*) AS n FROM daily_deliveries").fetchone()["n"] == 1
        assert (
            conn.execute(
                "SELECT count(*) AS n FROM audit_events WHERE "
                "action='discovery.daily_delivery_updated'"
            ).fetchone()["n"]
            == 2
        )


def test_roles_and_publication_cannot_promote_fake_buying_probabilities_or_stale_inputs(
    database, runtime_roles, repair_prospects
):
    _, entries = repair_prospects
    entry = entries[0]
    with runtime_roles.connect("reader") as conn:
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            publish(conn, entry)
    with runtime_roles.connect("worker") as conn:
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            conn.execute("DELETE FROM daily_delivery_heads")
        summary = entry["qualification"].model_dump(mode="json")
        summary["purchase_probability"] = 0.9
        with pytest.raises(psycopg.errors.InvalidParameterValue):
            publish(conn, entry, summary=summary)
    with database.connect() as conn:
        conn.execute(
            "UPDATE source_records SET fields=fields||'{\"changed\":true}'::jsonb WHERE id=%s",
            (entry["context"]["source_record_id"],),
        )
    with runtime_roles.connect("worker") as conn:
        with pytest.raises(psycopg.errors.InvalidParameterValue):
            publish(conn, entry)


@pytest.mark.parametrize("repair_prospects", [{"shared_phone": True}], indirect=True)
def test_distinct_names_domains_and_account_roots_do_not_duplicate_one_business_phone(
    runtime_roles, repair_prospects
):
    _, entries = repair_prospects
    with runtime_roles.connect("worker") as conn:
        results = [publish(conn, entry) for entry in entries]
    assert sum(r["new_delivery"] for r in results) == 1
    assert all(r["state"] == "business_phone_already_delivered" for r in results[1:])


def test_qualification_order_is_repeatable_without_inventing_purchase_probabilities(
    repair_prospects,
):
    _, entries = repair_prospects
    cohort = [(e["qualification"], e["context"]) for e in entries]
    expected = [q.business_id for q, _ in sorted(cohort, key=qualification_order)]
    assert expected == [q.business_id for q, _ in sorted(reversed(cohort), key=qualification_order)]
    assert all(q.intent == "unknown" and q.purchase_probability is None for q, _ in cohort)


def test_one_changed_prospect_does_not_abort_other_current_deliveries(
    database, runtime_roles, repair_prospects
):
    _, entries = repair_prospects
    with database.connect() as conn:
        conn.execute(
            "UPDATE source_records SET fields=fields||'{\"changed\":true}'::jsonb WHERE id=%s",
            (entries[0]["context"]["source_record_id"],),
        )
    with runtime_roles.connect("worker") as conn:
        results, changed = publish_qualifications(
            conn, [(e["qualification"], e["context"]) for e in entries[:2]]
        )
    assert len(results) == len(changed) == 1
    assert results[0]["new_delivery"]
    assert changed[0]["business_id"] == str(entries[0]["qualification"].business_id)


@pytest.mark.parametrize(
    "repair_prospects", [{"shared_account": True}, {"shared_domain": True}], indirect=True
)
def test_known_shared_account_or_domain_is_delivered_only_once(runtime_roles, repair_prospects):
    _, entries = repair_prospects
    with runtime_roles.connect("worker") as conn:
        assert sum(publish(conn, entry)["new_delivery"] for entry in entries) == 1


def test_historical_delivery_is_not_counted_as_a_new_business_on_a_later_day(
    database, runtime_roles, repair_prospects, tmp_path
):
    _, entries = repair_prospects
    entry = entries[0]
    q, context = entry["qualification"], entry["context"]
    # A historical database fixture tests duplicate accounting, not backdated
    # external acquisition. Runtime publication exposes no caller-supplied day.
    with database.connect() as conn:
        opportunity = conn.execute(
            "INSERT INTO opportunities(id,business_id,service) "
            "VALUES (%s,%s,'website_repair') RETURNING id",
            (uuid4(), q.business_id),
        ).fetchone()["id"]
        conn.execute(
            "INSERT INTO daily_deliveries(id,business_id,account_id,domain,opportunity_id,"
            "delivery_day,ordinal,delivered_at,initial_snapshot) VALUES (%s,%s,%s,%s,%s,"
            "(clock_timestamp() AT TIME ZONE 'Asia/Kathmandu')::date-1,1,"
            "clock_timestamp()-interval '1 day',%s)",
            (
                uuid4(),
                q.business_id,
                context["account_id"],
                context["domain"],
                opportunity,
                Jsonb({"context": context, "summary": q.model_dump(mode="json")}),
            ),
        )
    with runtime_roles.connect("worker") as conn:
        result = publish(conn, entry)
    assert result["state"] == "refreshed"
    assert not result["new_delivery"]
    assert (
        WorkbenchData(database.dsn, database.dsn, tmp_path / "artifacts").discovery()[
            "qualified_count"
        ]
        == 1
    )
    assert (
        WorkbenchData(database.dsn, database.dsn, tmp_path / "artifacts").discovery()[
            "qualified_today"
        ]
        == 0
    )
