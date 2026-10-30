"""Actual PostgreSQL verification of A's domain writes and shared lease fences."""

import copy
import csv
import hashlib
import io
import json
import os
import subprocess
import sys
import time
import zipfile
from datetime import UTC, datetime, timedelta
from xml.sax.saxutils import escape

import psycopg
import pytest

from bizdar.discovery.preview import canonical
from bizdar.ingest.prepare import prepare_batches
from bizdar.ingest.worker import enqueue_run, processing_recipe, run_once
from bizdar.ingest.writer import publish
from bizdar.platform.jobs import JobQueue, StaleLeaseError
from tests.support.paths import ROOT

pytestmark = pytest.mark.integration
MISSION = canonical(
    {
        "version": "acquisition-mission-v1",
        "countries": ["CA"],
        "languages": ["en"],
        "services": ["website_creation", "website_repair"],
        "contact_enabled": False,
    }
)


@pytest.fixture
def ingest_snapshot(captured_preview):
    original, policy_bytes, store = captured_preview
    run = copy.deepcopy(original)
    now = datetime.now(UTC)
    policy = json.loads(policy_bytes)
    policy["rules"][0]["valid_until"] = (now + timedelta(days=1)).isoformat()
    policy_bytes = canonical(policy)
    run["policy_sha256"] = hashlib.sha256(policy_bytes).hexdigest()
    run["evaluated_at"] = (now - timedelta(minutes=2)).isoformat()
    for entry in run["results"]:
        entry["admission"]["approval"]["valid_until"] = policy["rules"][0]["valid_until"]
        entry["admission"]["candidate"]["discovered_at"] = (now - timedelta(minutes=3)).isoformat()
        entry["capture"]["captured_at"] = (now - timedelta(minutes=1)).isoformat()
    return run, policy_bytes, store


def queued(database, snapshot):
    run, policy, store = snapshot
    with database.connect() as conn:
        return enqueue_run(conn, store, canonical(run), policy, mission_config=MISSION)


def counts(database):
    tables = [
        "businesses",
        "locations",
        "source_registry",
        "source_releases",
        "source_records",
        "evidence_artifacts",
    ]
    with database.connect() as conn:
        return {
            name: conn.execute("SELECT count(*) AS n FROM " + name).fetchone()["n"]
            for name in tables
        }


def test_york_partitions_publish_separate_current_releases_without_qualifying_leads(
    database, captured_york_preview, tmp_path
):
    run, policy, store = captured_york_preview
    now = datetime.now(UTC)
    run["evaluated_at"] = (now - timedelta(minutes=2)).isoformat()
    for entry in run["results"]:
        entry["admission"]["candidate"]["discovered_at"] = (now - timedelta(minutes=3)).isoformat()
        entry["capture"]["captured_at"] = (now - timedelta(minutes=1)).isoformat()
    ids = queued(database, (run, policy, store))
    results = [run_once(database.dsn, tmp_path / "artifacts", policy) for _ in ids]
    assert sum(result["counts"]["new_businesses"] for result in results) == 2
    with database.connect() as conn:
        rows = conn.execute(
            "SELECT rel.source_id,r.fields FROM source_records r "
            "JOIN source_releases rel ON rel.id=r.source_release_id"
        ).fetchall()
        assert len({row["source_id"] for row in rows}) == 2
        assert all(row["fields"]["identity_state"] == "unresolved" for row in rows)
        assert conn.execute("SELECT count(*) n FROM source_releases").fetchone()["n"] == 2
        assert conn.execute("SELECT count(*) n FROM predictions").fetchone()["n"] == 0
    assert queued(database, (run, policy, store)) == ids
    assert run_once(database.dsn, tmp_path / "artifacts", policy) is None


def test_brampton_partitions_publish_separate_current_releases_without_qualifying_leads(
    database, captured_brampton_preview, tmp_path
):
    run, policy, store = captured_brampton_preview
    now = datetime.now(UTC)
    run["evaluated_at"] = (now - timedelta(minutes=2)).isoformat()
    for entry in run["results"]:
        entry["admission"]["candidate"]["discovered_at"] = (now - timedelta(minutes=3)).isoformat()
        entry["capture"]["captured_at"] = (now - timedelta(minutes=1)).isoformat()
    ids = queued(database, (run, policy, store))
    results = [run_once(database.dsn, tmp_path / "artifacts", policy) for _ in ids]
    assert sum(result["counts"]["new_businesses"] for result in results) == 2
    with database.connect() as conn:
        rows = conn.execute(
            "SELECT rel.source_id,r.fields FROM source_records r "
            "JOIN source_releases rel ON rel.id=r.source_release_id"
        ).fetchall()
        assert len({row["source_id"] for row in rows}) == 2
        assert all(row["fields"]["identity_state"] == "unresolved" for row in rows)
        assert conn.execute("SELECT count(*) n FROM source_releases").fetchone()["n"] == 2
        assert conn.execute("SELECT count(*) n FROM predictions").fetchone()["n"] == 0
    assert queued(database, (run, policy, store)) == ids
    assert run_once(database.dsn, tmp_path / "artifacts", policy) is None


def test_strathcona_partitions_publish_separate_current_releases_without_qualifying_leads(
    database, captured_strathcona_preview, tmp_path
):
    run, policy, store = captured_strathcona_preview
    now = datetime.now(UTC)
    run["evaluated_at"] = (now - timedelta(minutes=2)).isoformat()
    for entry in run["results"]:
        entry["admission"]["candidate"]["discovered_at"] = (now - timedelta(minutes=3)).isoformat()
        entry["capture"]["captured_at"] = (now - timedelta(minutes=1)).isoformat()
    ids = queued(database, (run, policy, store))
    results = [run_once(database.dsn, tmp_path / "artifacts", policy) for _ in ids]
    assert sum(result["counts"]["new_businesses"] for result in results) == 2
    with database.connect() as conn:
        rows = conn.execute(
            "SELECT rel.source_id,r.fields FROM source_records r "
            "JOIN source_releases rel ON rel.id=r.source_release_id"
        ).fetchall()
        assert len({row["source_id"] for row in rows}) == 2
        assert all(row["fields"]["identity_state"] == "unresolved" for row in rows)
        assert conn.execute("SELECT count(*) n FROM source_releases").fetchone()["n"] == 2
        assert conn.execute("SELECT count(*) n FROM predictions").fetchone()["n"] == 0
    assert queued(database, (run, policy, store)) == ids
    assert run_once(database.dsn, tmp_path / "artifacts", policy) is None


def test_actual_worker_replays_without_duplicate_domain_records(
    database, ingest_snapshot, tmp_path
):
    run, policy, store = ingest_snapshot
    ids = queued(database, ingest_snapshot)
    assert queued(database, ingest_snapshot) == ids
    result = run_once(database.dsn, tmp_path / "artifacts", policy)
    assert result["counts"]["new_businesses"] == 2
    assert result["counts"]["source_records"] == 2
    before = counts(database)
    assert before["businesses"] == before["source_records"] == 2
    assert before["source_releases"] == before["evidence_artifacts"] == 1
    with database.connect() as conn:
        job = conn.execute("SELECT status,result_ref FROM jobs WHERE id=%s", (ids[0],)).fetchone()
        records = conn.execute("SELECT fields FROM source_records ORDER BY external_id").fetchall()
        assert all(row["fields"]["identity_state"] == "unresolved" for row in records)
        assert records[0]["fields"]["normalized"]["external_id"] == "001"
    assert job["status"] == "succeeded"
    saved = json.loads(store.read(job["result_ref"].removeprefix("urn:sha256:"), max_bytes=4 << 20))
    assert saved == result
    assert queued(database, ingest_snapshot) == ids
    assert run_once(database.dsn, tmp_path / "artifacts", policy) is None
    assert counts(database) == before


def test_bilingual_plant_registry_ingests_only_supported_country_rows(
    database, ingest_snapshot, tmp_path
):
    run, policy_bytes, store = ingest_snapshot
    policy = json.loads(policy_bytes)
    policy["rules"][0]["legacy_text_encoding"] = "cp1252"
    policy_bytes = canonical(policy)
    run["policy_sha256"] = hashlib.sha256(policy_bytes).hexdigest()
    raw = (ROOT / "tests/fixtures/registry-plants.csv").read_text().encode("cp1252")
    artifact = store.put(io.BytesIO(raw), max_bytes=4096)
    entry = run["results"][0]
    entry["capture"]["artifact"] = {"sha256": artifact.sha256, "byte_count": artifact.byte_count}
    entry["capture"]["hops"][0]["body_bytes"] = artifact.byte_count
    queued(database, (run, policy_bytes, store))
    result = run_once(database.dsn, tmp_path / "artifacts", policy_bytes)
    assert result["counts"]["new_businesses"] == 1
    assert result["counts"]["quarantined_rows"] == 1
    with database.connect() as conn:
        row = conn.execute("SELECT fields FROM source_records").fetchone()["fields"]
        assert row["normalized"]["external_id"] == "0012"
        assert row["normalized"]["country"] == "CA"
        assert row["normalized"]["business_phone"] == "519-217-2389"
        assert "website" not in row["normalized"] and row["identity_state"] == "unresolved"
        assert conn.execute("SELECT count(*) n FROM predictions").fetchone()["n"] == 0


def test_storage_pressure_holds_ingestion_before_claim(
    database, ingest_snapshot, tmp_path, monkeypatch
):
    from bizdar.platform.artifacts import ArtifactStore
    from bizdar.platform.resources import StoragePressure

    _, policy, _ = ingest_snapshot
    ids = queued(database, ingest_snapshot)
    original = ArtifactStore.check_capacity

    def held(*args, **kwargs):
        raise StoragePressure("synthetic pressure")

    monkeypatch.setattr(ArtifactStore, "check_capacity", held)
    for _ in range(4):
        assert run_once(database.dsn, tmp_path / "artifacts", policy) is None
    with database.connect() as conn:
        row = conn.execute(
            "SELECT status,attempt_count,last_error FROM jobs WHERE id=%s", (ids[0],)
        ).fetchone()
    assert row == {"status": "pending", "attempt_count": 0, "last_error": None}
    assert counts(database)["businesses"] == 0
    monkeypatch.setattr(ArtifactStore, "check_capacity", original)
    assert run_once(database.dsn, tmp_path / "artifacts", policy)["counts"]["new_businesses"] == 2


def test_mid_publication_sql_failure_rolls_back_domains_and_completion(database, ingest_snapshot):
    run, policy, store = ingest_snapshot
    queued(database, ingest_snapshot)
    _, batches, _ = prepare_batches(canonical(run), policy, store, now=datetime.now(UTC))
    with database.connect() as conn:
        job = JobQueue(conn).claim("ingestion-atomicity", job_types=["ingest"])
        conn.execute("""CREATE FUNCTION fail_second_source_record() RETURNS trigger
                        LANGUAGE plpgsql AS $$
                        BEGIN IF NEW.external_id='002' THEN
                        RAISE EXCEPTION 'synthetic write failure';
                        END IF; RETURN NEW; END $$""")
        conn.execute(
            """CREATE TRIGGER fail_second BEFORE INSERT ON source_records
               FOR EACH ROW EXECUTE FUNCTION fail_second_source_record()"""
        )
        with pytest.raises(psycopg.errors.RaiseException, match="synthetic write failure"):
            publish(
                conn,
                store,
                job,
                batches,
                processing_recipe_sha256=hashlib.sha256(processing_recipe()).hexdigest(),
                mission_bytes=MISSION,
            )
        assert all(value == 0 for value in counts(database).values())
        assert (
            conn.execute("SELECT status FROM jobs WHERE id=%s", (job.job_id,)).fetchone()["status"]
            == "running"
        )
        conn.execute("DROP TRIGGER fail_second ON source_records")
        result = publish(
            conn,
            store,
            job,
            batches,
            processing_recipe_sha256=hashlib.sha256(processing_recipe()).hexdigest(),
            mission_bytes=MISSION,
        )
        assert len(result["business_ids"]) == 2


def test_stale_worker_cannot_publish_before_or_after_a_new_claim(database, ingest_snapshot):
    run, policy, store = ingest_snapshot
    queued(database, ingest_snapshot)
    _, batches, _ = prepare_batches(canonical(run), policy, store, now=datetime.now(UTC))
    recipe = hashlib.sha256(processing_recipe()).hexdigest()
    with database.connect() as conn:
        queue = JobQueue(conn)
        stale = queue.claim("old-worker", job_types=["ingest"])
        conn.execute(
            "UPDATE jobs SET lease_until=clock_timestamp()-interval '1 second' WHERE id=%s",
            (stale.job_id,),
        )
        with pytest.raises(StaleLeaseError):
            publish(
                conn, store, stale, batches, processing_recipe_sha256=recipe, mission_bytes=MISSION
            )
        assert counts(database)["businesses"] == 0
        assert queue.reap_expired() == 1
        current = queue.claim("new-worker", job_types=["ingest"])
        assert current.lease_token != stale.lease_token
        with pytest.raises(StaleLeaseError):
            publish(
                conn, store, stale, batches, processing_recipe_sha256=recipe, mission_bytes=MISSION
            )
        assert (
            len(
                publish(
                    conn,
                    store,
                    current,
                    batches,
                    processing_recipe_sha256=recipe,
                    mission_bytes=MISSION,
                )["business_ids"]
            )
            == 2
        )


def refreshed(run):
    new = copy.deepcopy(run)
    new["results"][0]["capture"]["captured_at"] = (
        datetime.now(UTC) - timedelta(seconds=10)
    ).isoformat()
    return new


def test_reimport_preserves_business_suppression_and_source_denial(
    database, ingest_snapshot, tmp_path
):
    run, policy, store = ingest_snapshot
    queued(database, ingest_snapshot)
    initial = run_once(database.dsn, tmp_path / "artifacts", policy)
    suppressed = initial["business_ids"][0]
    with database.connect() as conn:
        conn.execute(
            """INSERT INTO suppressions(id,scope,target_key,reason,effective_at)
                       VALUES (gen_random_uuid(),'business',%s,
                               'synthetic opt-out',clock_timestamp())""",
            (suppressed,),
        )
    next_run = refreshed(run)
    queued(database, (next_run, policy, store))
    second = run_once(database.dsn, tmp_path / "artifacts", policy)
    assert second["counts"]["suppressed_rows"] == 1
    assert suppressed not in second["business_ids"]
    assert counts(database)["businesses"] == 2
    with database.connect() as conn:
        conn.execute("UPDATE source_registry SET policy_status='denied'")
    prior = counts(database)
    queued(database, (refreshed(run), policy, store))
    denied = run_once(database.dsn, tmp_path / "artifacts", policy)
    assert denied["counts"]["source_policy_blocked"] == 1
    assert counts(database) == prior
    with database.connect() as conn:
        assert (
            conn.execute("SELECT policy_status FROM source_registry").fetchone()["policy_status"]
            == "denied"
        )
        assert conn.execute("SELECT bizdar_is_suppressed(%s) AS blocked", (suppressed,)).fetchone()[
            "blocked"
        ]


def test_missing_artifact_retries_then_resumes_without_partial_records(
    database, ingest_snapshot, tmp_path
):
    run, policy, store = ingest_snapshot
    ids = queued(database, ingest_snapshot)
    digest = run["results"][0]["capture"]["artifact"]["sha256"]
    path = tmp_path / "artifacts" / "sha256" / digest[:2] / digest
    held = path.with_name(digest + ".held")
    path.rename(held)
    with pytest.raises(FileNotFoundError):
        run_once(database.dsn, tmp_path / "artifacts", policy)
    assert counts(database)["businesses"] == 0
    held.rename(path)
    with database.connect() as conn:
        state = conn.execute(
            "SELECT status,attempt_count FROM jobs WHERE id=%s", (ids[0],)
        ).fetchone()
        assert state == {"status": "pending", "attempt_count": 1}
        conn.execute("UPDATE jobs SET available_at=clock_timestamp() WHERE id=%s", (ids[0],))
    assert len(run_once(database.dsn, tmp_path / "artifacts", policy)["business_ids"]) == 2
    assert counts(database)["source_records"] == 2


def test_mutating_mission_cannot_expand_already_queued_acquisition_scope(
    database, ingest_snapshot, tmp_path
):
    run, policy, _ = ingest_snapshot
    ids = queued(database, ingest_snapshot)
    with database.connect() as conn:
        conn.execute(
            """UPDATE discovery_missions
               SET config=jsonb_set(config,'{countries}','["CA","ZZ"]') WHERE id=%s""",
            (run["mission_id"],),
        )
    with pytest.raises(ValueError, match="frozen_mission"):
        run_once(database.dsn, tmp_path / "artifacts", policy)
    assert counts(database)["businesses"] == 0
    with database.connect() as conn:
        assert (
            conn.execute("SELECT status FROM jobs WHERE id=%s", (ids[0],)).fetchone()["status"]
            == "dead"
        )


def test_changed_registry_identity_preserves_old_business_and_records_conflict(
    database, ingest_snapshot, tmp_path
):
    run, policy, store = ingest_snapshot
    queued(database, ingest_snapshot)
    initial = run_once(database.dsn, tmp_path / "artifacts", policy)
    changed = refreshed(run)
    raw = (
        b"business_name,business_id,country_code,website\n"
        b"Different Synthetic Owner,001,CA,https://cafe.example.com/\n"
        b"Synthetic Shop,002,CA,\n"
    )
    artifact = store.put(io.BytesIO(raw), max_bytes=8 << 20)
    capture = changed["results"][0]["capture"]
    capture["artifact"] = {"sha256": artifact.sha256, "byte_count": artifact.byte_count}
    capture["hops"][0]["body_bytes"] = artifact.byte_count
    queued(database, (changed, policy, store))
    result = run_once(database.dsn, tmp_path / "artifacts", policy)
    assert result["counts"]["identity_conflicts"] == 1
    assert len(result["business_ids"]) == 1
    assert counts(database)["businesses"] == 2
    assert counts(database)["source_records"] == 4
    with database.connect() as conn:
        assert {
            row["canonical_name"] for row in conn.execute("SELECT canonical_name FROM businesses")
        } == {"Synthetic Cafe", "Synthetic Shop"}
        conflicts = conn.execute(
            """SELECT business_id,fields FROM source_records
               WHERE fields->>'identity_state'='contradicted'"""
        ).fetchall()
        assert len(conflicts) == 1 and conflicts[0]["business_id"] is None
        assert conflicts[0]["fields"]["normalized"]["name"] == "Different Synthetic Owner"
        assert len(initial["business_ids"]) == 2


def test_process_death_mid_write_rolls_back_then_reaper_and_new_worker_resume(
    database, ingest_snapshot, tmp_path
):
    run, policy, store = ingest_snapshot
    ids = queued(database, ingest_snapshot)
    policy_path = tmp_path / "policy.json"
    policy_path.write_bytes(policy)
    with database.connect() as conn:
        conn.execute("""CREATE FUNCTION block_ingestion_write() RETURNS trigger
                       LANGUAGE plpgsql AS $$ BEGIN PERFORM pg_sleep(5); RETURN NEW; END $$""")
        conn.execute("""CREATE TRIGGER block_ingestion BEFORE INSERT ON source_records
                       FOR EACH ROW EXECUTE FUNCTION block_ingestion_write()""")
    env = os.environ.copy()
    env["BIZDAR_DATABASE_URL"] = database.dsn
    process = subprocess.Popen(
        [
            sys.executable,
            "-m",
            "bizdar.ingest",
            "work",
            "--jobs",
            "1",
            "--artifacts",
            str(tmp_path / "artifacts"),
            "--source-policy",
            str(policy_path),
        ],
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    try:
        deadline = time.monotonic() + 10
        sleeping = False
        while time.monotonic() < deadline and process.poll() is None:
            with database.connect() as conn:
                sleeping = conn.execute("""SELECT EXISTS(
                    SELECT 1 FROM pg_stat_activity WHERE wait_event='PgSleep'
                    AND query LIKE 'INSERT INTO source_records%') AS waiting""").fetchone()[
                    "waiting"
                ]
            if sleeping:
                break
            time.sleep(0.02)
        assert sleeping, "worker never reached the controlled mid-publication wait"
        process.kill()
        process.communicate(timeout=10)
        assert counts(database)["businesses"] == 0
        with database.connect() as conn:
            conn.execute("DROP TRIGGER block_ingestion ON source_records")
            conn.execute(
                "UPDATE jobs SET lease_until=clock_timestamp()-interval '1 second' WHERE id=%s",
                (ids[0],),
            )
            assert JobQueue(conn).reap_expired() == 1
        result = run_once(database.dsn, tmp_path / "artifacts", policy)
        assert len(result["business_ids"]) == 2
        assert counts(database)["source_records"] == 2
    finally:
        if process.poll() is None:
            process.kill()
            process.communicate(timeout=10)


def test_publisher_rechecks_claim_and_frozen_mission_under_transaction_lock(
    database, ingest_snapshot
):
    run, policy, store = ingest_snapshot
    queued(database, ingest_snapshot)
    _, batches, _ = prepare_batches(canonical(run), policy, store, now=datetime.now(UTC))
    recipe = hashlib.sha256(processing_recipe()).hexdigest()
    with database.connect() as conn:
        job = JobQueue(conn).claim("claim-validation", job_types=["ingest"])
        changed = job.model_copy(update={"payload_ref": "urn:sha256:" + "0" * 64})
        with pytest.raises(ValueError, match="claim_metadata"):
            publish(
                conn,
                store,
                changed,
                batches,
                processing_recipe_sha256=recipe,
                mission_bytes=MISSION,
            )
        assert counts(database)["businesses"] == 0
        wrong_mission = canonical({**json.loads(MISSION), "countries": ["CA", "US"]})
        with pytest.raises(ValueError, match="frozen_mission"):
            publish(
                conn,
                store,
                job,
                batches,
                processing_recipe_sha256=recipe,
                mission_bytes=wrong_mission,
            )
        assert counts(database)["businesses"] == 0
        assert (
            len(
                publish(
                    conn,
                    store,
                    job,
                    batches,
                    processing_recipe_sha256=recipe,
                    mission_bytes=MISSION,
                )["business_ids"]
            )
            == 2
        )


def test_rdf_captured_metadata_ingests_and_replays_without_duplicate_records(
    database, captured_rdf_preview, tmp_path
):
    run, policy_bytes, store = captured_rdf_preview
    now = datetime.now(UTC)
    policy = json.loads(policy_bytes)
    policy["rules"][0]["valid_until"] = (now + timedelta(days=1)).isoformat()
    policy_bytes = canonical(policy)
    run["policy_sha256"] = hashlib.sha256(policy_bytes).hexdigest()
    run["evaluated_at"] = (now - timedelta(minutes=2)).isoformat()
    entry = run["results"][0]
    entry["admission"]["approval"]["valid_until"] = policy["rules"][0]["valid_until"]
    entry["admission"]["candidate"]["discovered_at"] = (now - timedelta(minutes=3)).isoformat()
    entry["capture"]["captured_at"] = (now - timedelta(minutes=1)).isoformat()
    snapshot = (run, policy_bytes, store)
    ids = queued(database, snapshot)
    result = run_once(database.dsn, tmp_path / "artifacts", policy_bytes)
    assert result["counts"] == {"new_businesses": 2, "source_records": 2}
    before = counts(database)
    assert before["businesses"] == before["locations"] == before["source_records"] == 2
    assert before["source_releases"] == before["evidence_artifacts"] == 1
    assert queued(database, snapshot) == ids
    assert run_once(database.dsn, tmp_path / "artifacts", policy_bytes) is None
    assert counts(database) == before
    with database.connect() as conn:
        records = conn.execute("SELECT fields FROM source_records").fetchall()
        assert all(r["fields"]["identity_state"] == "unresolved" for r in records)
        assert len(records) == 2
    recipe = json.loads(processing_recipe())
    assert (
        recipe["components"]["discovery/rdf.py"]
        == hashlib.sha256((ROOT / "src/bizdar/discovery/rdf.py").read_bytes()).hexdigest()
    )


@pytest.fixture
def ingest_xlsx_snapshot(ingest_snapshot):
    """Marked synthetic stored-cell workbook through actual durable ingestion."""
    run, policy, store = ingest_snapshot
    rows = [
        [
            "Organization Names (Legal and Operating)",
            "MSB Registration Number",
            "Business Address",
            "MSB Registration Status",
            "Foreign MSB Indicator",
            "Website",
        ],
        [
            "Synthetic\nFirst",
            "001",
            "Example ON K1A 0B1",
            "Registered",
            "No",
            "https://first.example.com/",
        ],
        [
            "Synthetic Expired",
            "002",
            "Example ON K1A 0B1",
            "Expired",
            "No",
            "https://expired.example.com/",
        ],
        ["Synthetic Foreign", "003", "Example ON K1A 0B1", "Registered", "Yes", ""],
        [
            "Synthetic Invalid Site",
            "004",
            "Example ON K1A 0B1",
            "Registered",
            "No",
            "unvalidated.example.com",
        ],
        ["Synthetic Fifth", "005", "Example ON K1A 0B1", "Registered", "no", ""],
        ["Synthetic Revoked", "006", "Example ON K1A 0B1", "Revoked", "No", ""],
    ]
    main = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
    office = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
    xml_rows = []
    for n, row in enumerate(rows, 1):
        cells = "".join(
            f'<c r="{chr(65 + i)}{n}" t="inlineStr"><is><t>{escape(v)}</t></is></c>'
            for i, v in enumerate(row)
        )
        xml_rows.append(f'<row r="{n}">{cells}</row>')
    files = {
        "[Content_Types].xml": (
            '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
            '<Override PartName="/xl/workbook.xml" ContentType="application/vnd.'
            'openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/></Types>'
        ),
        "xl/workbook.xml": (
            f'<workbook xmlns="{main}" xmlns:r="{office}"><sheets>'
            '<sheet name="Synthetic" sheetId="1" r:id="rId1"/></sheets></workbook>'
        ),
        "xl/_rels/workbook.xml.rels": (
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            f'<Relationship Id="rId1" Type="{office}/worksheet" '
            'Target="worksheets/sheet1.xml"/></Relationships>'
        ),
        "xl/worksheets/sheet1.xml": (
            f'<worksheet xmlns="{main}"><sheetData>'
            + "".join(xml_rows)
            + "</sheetData></worksheet>"
        ),
    }
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for name, body in files.items():
            archive.writestr(name, body)
    artifact = store.put(io.BytesIO(buffer.getvalue()), max_bytes=8 << 20)
    entry = run["results"][0]
    url = "https://files.example.com/establishments.xlsx"
    candidate = entry["admission"]["candidate"]
    metadata = json.loads(store.read(candidate["metadata_hash"], max_bytes=8 << 20))
    metadata["result"]["results"][0]["resources"] = [{"url": url}]
    meta = store.put(io.BytesIO(canonical(metadata)), max_bytes=8 << 20)
    candidate["metadata_hash"] = meta.sha256
    candidate["distribution_url"] = url
    ref = f"urn:sha256:{meta.sha256}#dataset=source-one"
    candidate["license_evidence_ref"] = entry["admission"]["approval"]["evidence_ref"] = ref
    entry["admission"]["format"] = entry["admission"]["approval"]["format"] = "xlsx"
    capture = entry["capture"]
    capture["source_url"] = capture["requested_url"] = capture["hops"][0]["url"] = url
    capture["mime_type"] = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    capture["artifact"] = {"sha256": artifact.sha256, "byte_count": artifact.byte_count}
    capture["hops"][0]["body_bytes"] = artifact.byte_count
    return run, policy, store


def test_xlsx_ingestion_preserves_status_gates_provenance_and_replay(
    database, ingest_xlsx_snapshot, tmp_path
):
    run, policy, store = ingest_xlsx_snapshot
    jobs = queued(database, ingest_xlsx_snapshot)
    result = run_once(database.dsn, tmp_path / "artifacts", policy)
    assert result["counts"].get("new_businesses") == 2, result
    assert result["counts"]["source_records"] == 2
    assert result["counts"]["quarantined_rows"] == 4
    with database.connect() as conn:
        records = conn.execute(
            "SELECT external_id,fields FROM source_records ORDER BY external_id"
        ).fetchall()
        assert [r["external_id"] for r in records] == ["001", "005"]
        for record in records:
            fields = record["fields"]
            assert fields["identity_state"] == "unresolved"
            assert fields["source_assertions"]["registration_status"] == "Registered"
            assert fields["source_assertions"]["foreign_msb_indicator"].lower() == "no"
            assert (
                fields["raw_artifact_sha256"] == run["results"][0]["capture"]["artifact"]["sha256"]
            )
        assert (
            conn.execute(
                "SELECT count(*) AS n FROM businesses WHERE operating_state <> 'unknown'"
            ).fetchone()["n"]
            == 0
        )
        assert all("official_url" not in r["fields"]["normalized"] for r in records)
    before = counts(database)
    assert queued(database, ingest_xlsx_snapshot) == jobs
    assert run_once(database.dsn, tmp_path / "artifacts", policy) is None
    assert counts(database) == before


def test_business_licence_ingestion_preserves_missingness_filters_expiry_and_replays(
    database, ingest_snapshot, tmp_path
):
    run, policy, store = ingest_snapshot
    entry = run["results"][0]
    captured = datetime.fromisoformat(entry["capture"]["captured_at"])
    future, expired = captured + timedelta(days=365), captured - timedelta(days=2)
    headers = [
        "Legal Name",
        "Operating name",
        "Address",
        "City",
        "Province",
        "Postal code",
        "Country",
        "Telephone",
        "Website",
        "Email",
        "Licence type",
        "Licence number",
        "Licence status",
        "Expiry date",
    ]
    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow(headers)
    for number, status, expiry, site, country in [
        ("001", "Issued", future.strftime("%m/%d/%Y"), "N/A", "Canada"),
        ("002", "Issued", expired.strftime("%m/%d/%Y"), "N/A", "Canada"),
        ("003", "Revoked", future.strftime("%m/%d/%Y"), "N/A", "Canada"),
        ("004", "Issued", "N/A", "N/A", "Canada"),
        ("005", "Appointed (Bailiff)", "N/A", "https://synthetic.example.com/", "Canada"),
        ("006", "Issued", future.strftime("%m/%d/%Y"), "N/A", "US"),
        ("007", "Issued", future.strftime("%m/%d/%Y"), "WWW.EXAMPLE.COM", "Canada"),
    ]:
        writer.writerow(
            [
                "Synthetic Legal " + number,
                "Synthetic Trading " + number,
                "Example Street",
                "Toronto",
                "ON",
                "M5C 1C4",
                country,
                "416-555-0101",
                site,
                "N/A",
                "Collection Agency",
                number,
                status,
                expiry,
            ]
        )
    artifact = store.put(io.BytesIO(output.getvalue().encode()), max_bytes=8 << 20)
    entry["capture"]["artifact"] = {"sha256": artifact.sha256, "byte_count": artifact.byte_count}
    entry["capture"]["hops"][0]["body_bytes"] = artifact.byte_count
    jobs = queued(database, ingest_snapshot)
    result = run_once(database.dsn, tmp_path / "artifacts", policy)
    assert result["counts"]["new_businesses"] == 3, result
    assert result["counts"]["source_records"] == 3
    assert result["counts"]["quarantined_rows"] == 4
    with database.connect() as conn:
        records = conn.execute(
            "SELECT external_id,fields FROM source_records ORDER BY external_id"
        ).fetchall()
        assert [r["external_id"] for r in records] == ["001", "005", "007"]
        first = records[0]["fields"]
        assert first["identity_state"] == "unresolved"
        assert first["normalized"]["business_phone"] == "416-555-0101"
        assert "website" not in first["normalized"]
        assert first["source_assertions"]["website_declaration"] == "N/A"
        assert first["source_assertions"]["licence_evaluated_on"] == captured.date().isoformat()
        assert first["raw_artifact_sha256"] == artifact.sha256
        assert (
            first["normalized"]["name"]
            == "Legal Name: Synthetic Legal 001, Operating Name: Synthetic Trading 001"
        )
        assert records[1]["fields"]["normalized"]["website"] == "https://synthetic.example.com/"
        assert records[2]["fields"]["normalized"]["website"] == "https://www.example.com/"
        assert records[2]["fields"]["source_assertions"]["website_declaration"] == "WWW.EXAMPLE.COM"
        manifest = json.loads(
            store.read(first["source_manifest_ref"].removeprefix("urn:sha256:"), max_bytes=2 << 20)
        )
        assert manifest["mapping"]["version"] == "declarative-mapping-v4"
        assert manifest["mapping"]["source_row_gate"]["evaluated_on"] == captured.date().isoformat()
    before = counts(database)
    assert queued(database, ingest_snapshot) == jobs
    assert run_once(database.dsn, tmp_path / "artifacts", policy) is None
    assert counts(database) == before
