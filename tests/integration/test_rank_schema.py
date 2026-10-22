"""Synthetic storage invariants; these fixtures establish no model-quality claim."""

import json
from uuid import uuid4

import psycopg
import pytest
from psycopg import sql
from psycopg.types.json import Jsonb

from tests.support.paths import ROOT

pytestmark = pytest.mark.integration


def stored_prediction(conn):
    prediction = json.loads((ROOT / "contracts/fixtures/valid/service-prediction.json").read_text())
    conn.execute(
        "INSERT INTO businesses(id,canonical_name,country) VALUES (%s,'Synthetic business','US')",
        (prediction["business_id"],),
    )
    conn.execute(
        "INSERT INTO opportunities(id,business_id,service) VALUES (%s,%s,%s)",
        (prediction["opportunity_id"], prediction["business_id"], prediction["service"]),
    )
    conn.execute(
        "INSERT INTO feature_snapshots VALUES (%s,%s,%s,%s,%s)",
        (
            prediction["feature_hash"],
            prediction["business_id"],
            prediction["service"],
            prediction["created_at"],
            "urn:sha256:" + prediction["feature_hash"],
        ),
    )
    conn.execute("INSERT INTO predictions(payload) VALUES (%s)", (Jsonb(prediction),))
    return prediction


def building_run(conn):
    stored_prediction(conn)
    snapshot = json.loads((ROOT / "contracts/fixtures/valid/rank-snapshot.json").read_text())
    job_id = uuid4()
    conn.execute(
        "INSERT INTO campaigns(id,name) VALUES (%s,'Synthetic campaign')",
        (snapshot["campaign_id"],),
    )
    conn.execute(
        "INSERT INTO jobs(id,job_type,input_fingerprint,payload_ref) "
        "VALUES (%s,'rank_refresh',%s,%s)",
        (job_id, "b" * 64, "urn:sha256:" + "b" * 64),
    )
    conn.execute(
        "INSERT INTO ranking_runs(id,campaign_id,mode,maturity,cutoff_at,input_hash,"
        "model_revision,snapshot,job_id) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s)",
        (
            snapshot["run_id"],
            snapshot["campaign_id"],
            snapshot["mode"],
            snapshot["maturity"],
            snapshot["cutoff_at"],
            snapshot["input_hash"],
            snapshot["model_revision"],
            Jsonb(snapshot),
            job_id,
        ),
    )
    return snapshot


def insert_entry(conn, snapshot, **changes):
    entry = {**snapshot["entries"][0], **changes}
    conn.execute(
        "INSERT INTO ranking_entries VALUES (%s,%s,%s,%s,%s,%s)",
        (
            snapshot["run_id"],
            entry["rank_position"],
            entry["business_id"],
            entry["opportunity_id"],
            entry["prediction_id"],
            Jsonb(entry["sort_reasons"]),
        ),
    )


def publish(conn, snapshot):
    conn.execute(
        "UPDATE ranking_runs SET status='published',published_at=clock_timestamp() WHERE id=%s",
        (snapshot["run_id"],),
    )


def test_nullable_location_scope_uniqueness_and_ownership(database):
    with database.connect() as conn:
        prediction = stored_prediction(conn)
        with pytest.raises(psycopg.errors.UniqueViolation):
            conn.execute(
                "INSERT INTO opportunities(id,business_id,service) VALUES (%s,%s,%s)",
                (uuid4(), prediction["business_id"], prediction["service"]),
            )
        other = uuid4()
        location = uuid4()
        conn.execute(
            "INSERT INTO businesses(id,canonical_name,country) VALUES (%s,'Other','US')", (other,)
        )
        conn.execute("INSERT INTO locations(id,business_id) VALUES (%s,%s)", (location, other))
        with pytest.raises(psycopg.errors.ForeignKeyViolation):
            conn.execute(
                "INSERT INTO opportunities(id,business_id,location_id,service) "
                "VALUES (%s,%s,%s,'local_search')",
                (uuid4(), prediction["business_id"], location),
            )
        invalid = {**prediction, "prediction_id": str(uuid4()), "business_id": str(other)}
        with pytest.raises(psycopg.errors.ForeignKeyViolation):
            conn.execute("INSERT INTO predictions(payload) VALUES (%s)", (Jsonb(invalid),))


@pytest.mark.parametrize(
    "change",
    [
        {"p_paid_90": 0.4},
        {"maturity": "validated_sales", "p_paid_90": 0.4},
        {"maturity": "validated_sales", "p_paid_90": "NaN", "calibration_revision": "fixture"},
    ],
)
def test_database_rejects_uncalibrated_or_nonfinite_probabilities(database, change):
    with database.connect() as conn:
        original = stored_prediction(conn)
        invalid = {**original, **change, "prediction_id": str(uuid4())}
        with pytest.raises(psycopg.errors.CheckViolation):
            conn.execute("INSERT INTO predictions(payload) VALUES (%s)", (Jsonb(invalid),))


def test_publication_rejects_incomplete_entries_then_freezes_run(database):
    with database.connect() as conn:
        snapshot = building_run(conn)
        with pytest.raises(psycopg.errors.CheckViolation):
            publish(conn, snapshot)
        with pytest.raises(psycopg.errors.CheckViolation):
            conn.execute(
                "INSERT INTO campaign_rank_heads VALUES (%s,'need',%s)",
                (snapshot["campaign_id"], snapshot["run_id"]),
            )
        insert_entry(conn, snapshot)
        publish(conn, snapshot)
        conn.execute(
            "INSERT INTO prediction_assessments VALUES (%s,%s)",
            (snapshot["entries"][0]["prediction_id"], "urn:sha256:" + "c" * 64),
        )
        for query in [
            "UPDATE ranking_runs SET status='building',published_at=NULL",
            "DELETE FROM ranking_runs",
            "UPDATE ranking_entries SET rank_position=2",
            "DELETE FROM ranking_entries",
            "DELETE FROM predictions",
            "UPDATE feature_snapshots SET cutoff_at=clock_timestamp()",
            "TRUNCATE ranking_entries",
            "DELETE FROM prediction_assessments",
            "TRUNCATE prediction_assessments",
        ]:
            with pytest.raises(psycopg.errors.ObjectNotInPrerequisiteState):
                conn.execute(query)
        with pytest.raises(psycopg.errors.ObjectNotInPrerequisiteState):
            insert_entry(conn, snapshot, rank_position=2)


def test_entries_cannot_reference_another_business_or_duplicate_positions(database):
    with database.connect() as conn:
        snapshot = building_run(conn)
        with pytest.raises(psycopg.errors.ForeignKeyViolation):
            insert_entry(conn, snapshot, opportunity_id=str(uuid4()))
        insert_entry(conn, snapshot)
        with pytest.raises(psycopg.errors.UniqueViolation):
            insert_entry(conn, snapshot)


def test_upgrade_from_four_migrations_retains_records_and_checksums(database, tmp_path):
    from bizdar.platform.database import migrate

    for path in sorted((ROOT / "db/migrations").glob("000[1-4]_*.sql")):
        (tmp_path / path.name).write_bytes(path.read_bytes())
    schema = "rank_upgrade_" + uuid4().hex
    with database.connect() as conn:
        conn.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(schema)))
        try:
            conn.execute(sql.SQL("SET search_path TO {},public").format(sql.Identifier(schema)))
            assert len(migrate(conn, tmp_path)) == 4
            business = uuid4()
            conn.execute(
                "INSERT INTO businesses(id,canonical_name,country) VALUES (%s,'Kept','US')",
                (business,),
            )
            previous = conn.execute(
                "SELECT name,sha256 FROM bizdar_schema_migrations ORDER BY name"
            ).fetchall()
            assert migrate(conn, ROOT / "db/migrations") == [
                p.name
                for p in sorted((ROOT / "db/migrations").glob("*.sql"))
                if p.name > "0004_shared_queue_lifecycle.sql"
            ]
            assert conn.execute("SELECT id FROM businesses").fetchone()["id"] == business
            assert (
                conn.execute(
                    "SELECT name,sha256 FROM bizdar_schema_migrations ORDER BY name LIMIT 4"
                ).fetchall()
                == previous
            )
            assert migrate(conn, ROOT / "db/migrations") == []
        finally:
            conn.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(schema)))
