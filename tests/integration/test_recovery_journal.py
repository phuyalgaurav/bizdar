"""Restore an old rank, then replay later opt-outs and expiration/deletion holds."""

import io
import os
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from psycopg import sql
from test_rank_publication import cohort as cohort
from test_recovery_snapshots import fresh_database as fresh_database
from test_recovery_snapshots import tools as tools
from test_workflow import workflow as workflow

from bizdar.contracts.api import SuppressionCommand
from bizdar.platform.database import connect
from bizdar.platform.exports import preview_export, reviewed_csv
from bizdar.platform.suppressions import suppress
from bizdar.platform.workflow import EligibilityError, action_eligibility, record_workflow
from bizdar.recovery.journal import export_journal, read_journal, replay_journal
from bizdar.recovery.sealed import publish_sealed
from bizdar.recovery.snapshots import create_backup, file_hash, restore_backup

pytestmark = pytest.mark.integration


def test_old_backup_replays_all_suppression_scopes_and_expired_capture_deletion(
    workflow, fresh_database, tools, tmp_path
):
    tmp_path.chmod(0o700)
    source = workflow["roles"].database.dsn
    conn = workflow["cohort"][0]
    review, key = workflow["review"], os.urandom(32)
    with workflow["roles"].connect("operator") as operator:
        record_workflow(operator, review, actor=workflow["actor"])
        preview = preview_export(operator, workflow["snapshot"].run_id, [review.id])
        reviewed_csv(
            operator,
            export_id=uuid4(),
            run_id=workflow["snapshot"].run_id,
            review_ids=[review.id],
            expected_fingerprint=preview["fingerprint"],
            actor=workflow["actor"],
        )
    backup, journal = tmp_path / "before.sealed", tmp_path / "latest.sealed"
    create_backup(source, tmp_path / "artifacts", backup, key, tools)
    late_child = uuid4()
    conn.execute(
        "INSERT INTO businesses(id,canonical_name,country,parent_id) "
        "VALUES (%s,'Synthetic post-backup branch','US',%s)",
        (late_child, review.business_id),
    )
    contact = conn.execute(
        "SELECT target_hash FROM contact_routes WHERE id=%s", (review.route_id,)
    ).fetchone()["target_hash"]
    for scope, target in (
        ("business", str(review.business_id)),
        ("account", str(review.business_id)),
        ("campaign", str(review.campaign_id)),
        ("domain", "example.org"),
        ("contact", contact),
    ):
        suppress(
            conn,
            SuppressionCommand(
                schema_version="1.0",
                suppression_id=uuid4(),
                scope=scope,
                target_key=target,
                reason="Synthetic post-backup opt-out",
                effective_at=datetime.now(UTC),
            ),
            actor="synthetic_operator",
        )
    conn.execute("UPDATE evidence_artifacts SET expires_at=clock_timestamp()-interval '1 second'")
    conn.execute("UPDATE contact_routes SET status='deleted' WHERE id=%s", (review.route_id,))
    exported = export_journal(source, journal, key)
    restored = restore_backup(backup, fresh_database, tmp_path / "restored", key, tools)
    with connect(fresh_database) as target_conn:
        before = action_eligibility(target_conn, review)
        assert before["eligible"] is False
        assert "source_not_currently_admitted" in before["reasons"]
    receipt = replay_journal(
        journal,
        fresh_database,
        tmp_path / "restored",
        key,
        restore_receipt=restored,
        expected_sha256=exported["journal_sha256"],
    )
    assert receipt["quarantined"] and receipt["expired_captures_removed"] == 1
    assert receipt["suppression_commands"] == 6
    assert receipt["deleted_routes_held"] == 1
    capture = workflow["cohort"][4][0].packet.captures[0]
    assert not (tmp_path / "restored" / capture.path).exists()
    with connect(fresh_database) as target_conn:
        after = action_eligibility(target_conn, review)
        assert after["eligible"] is False and "suppressed" in after["reasons"]
        assert (
            target_conn.execute(
                "SELECT status FROM contact_routes WHERE id=%s", (review.route_id,)
            ).fetchone()["status"]
            == "deleted"
        )
        assert target_conn.execute("SELECT count(*) AS n FROM suppressions").fetchone()["n"] == 6
        with pytest.raises(EligibilityError):
            reviewed_csv(
                target_conn,
                export_id=uuid4(),
                run_id=workflow["snapshot"].run_id,
                review_ids=[review.id],
                expected_fingerprint=preview["fingerprint"],
                actor="synthetic_operator",
            )
        # A branch first discovered after the backup remains suppressed on reimport,
        # even if its old parent link is absent in the new import.
        target_conn.execute(
            "INSERT INTO businesses(id,canonical_name,country) "
            "VALUES (%s,'Synthetic imported branch','US')",
            (late_child,),
        )
        assert target_conn.execute(
            "SELECT bizdar_is_suppressed(%s) AS held", (late_child,)
        ).fetchone()["held"]
        before = target_conn.execute("SELECT count(*) AS n FROM suppression_commands").fetchone()[
            "n"
        ]
    # A second replay preserves the same suppression commands, even after the file is gone.
    replay_journal(
        journal,
        fresh_database,
        tmp_path / "restored",
        key,
        restore_receipt=restored,
        expected_sha256=exported["journal_sha256"],
    )
    with connect(fresh_database) as target_conn:
        assert (
            target_conn.execute("SELECT count(*) AS n FROM suppression_commands").fetchone()["n"]
            == before
        )


def test_journal_requires_current_hash_freshness_source_target_and_quarantine(
    workflow, fresh_database, tools, tmp_path
):
    tmp_path.chmod(0o700)
    key = os.urandom(32)
    backup, journal = tmp_path / "backup.sealed", tmp_path / "journal.sealed"
    source = workflow["roles"].database.dsn
    create_backup(source, tmp_path / "artifacts", backup, key, tools)
    export_journal(source, journal, key)
    restored = restore_backup(backup, fresh_database, tmp_path / "restored", key, tools)

    def replay(path, receipt=restored, expected=None):
        return replay_journal(
            path,
            fresh_database,
            tmp_path / "restored",
            key,
            restore_receipt=receipt,
            expected_sha256=expected or file_hash(path),
        )

    with pytest.raises(ValueError, match="current generation"):
        replay(journal, expected="a" * 64)
    body = read_journal(journal, key)
    changes = [
        (
            "foreign",
            {"source": body.source.model_copy(update={"database": "other"})},
            "different source",
        ),
        (
            "before",
            {"captured_at": datetime.fromisoformat(restored["snapshot_at"]) - timedelta(seconds=1)},
            "older than",
        ),
        (
            "future",
            {"captured_at": datetime.now(UTC) + timedelta(hours=1)},
            "stale or in the future",
        ),
    ]
    for name, change, message in changes:
        path = tmp_path / (name + ".sealed")
        publish_sealed(
            io.BytesIO(body.model_copy(update=change).model_dump_json(by_alias=True).encode()),
            path,
            key,
        )
        with pytest.raises(ValueError, match=message):
            replay(path)
    with pytest.raises(ValueError, match="artifacts do not match"):
        replay(journal, receipt={**restored, "artifact_root": str(tmp_path / "wrong")})
    different = {**restored, "target": {**restored["target"], "database": "other"}}
    with pytest.raises(ValueError, match="target does not match"):
        replay(journal, receipt=different)
    with connect(fresh_database) as conn:
        conn.execute(
            sql.SQL("GRANT CONNECT ON DATABASE {} TO PUBLIC").format(
                sql.Identifier(conn.info.dbname)
            )
        )
    with pytest.raises(ValueError, match="administrator-only"):
        replay(journal)
