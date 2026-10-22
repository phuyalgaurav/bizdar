import csv
import io
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from uuid import uuid4

import pytest
from psycopg.types.json import Jsonb
from test_rank_publication import cohort as cohort
from test_workflow import workflow as workflow

from bizdar.contracts.api import SalesEvent, SuppressionCommand
from bizdar.platform.exports import preview_export, reviewed_csv
from bizdar.platform.suppressions import suppress
from bizdar.platform.workflow import EligibilityError, record_workflow

pytestmark = pytest.mark.integration


def prepare(workflow):
    with workflow["roles"].connect("operator") as operator:
        record_workflow(operator, workflow["review"], actor=workflow["actor"])
        return preview_export(operator, workflow["snapshot"].run_id, [workflow["review"].id])


def download(operator, workflow, preview, export_id):
    return reviewed_csv(
        operator,
        export_id=export_id,
        run_id=workflow["snapshot"].run_id,
        review_ids=[workflow["review"].id],
        expected_fingerprint=preview["fingerprint"],
        actor=workflow["actor"],
    )


def test_reviewed_export_preserves_rank_provenance_and_retries_once(workflow):
    preview = prepare(workflow)
    assert len(preview["rows"]) == 1 and preview["excluded"] == []
    identifier = uuid4()
    with workflow["roles"].connect("operator") as operator:
        data = download(operator, workflow, preview, identifier)
        assert download(operator, workflow, preview, identifier) == data
        rows = list(csv.DictReader(io.StringIO(data.decode())))
        assert len(rows) == 1 and rows[0]["target"] == "Sales@example.org"
        assert rows[0]["maturity"] == "provisional"
        assert rows[0]["license_evidence_ref"] == "fixture:license"
        assert int(rows[0]["rank_position"]) == preview["rows"][0]["rank_position"]
        assert operator.execute("SELECT count(*) AS n FROM reviewed_exports").fetchone()["n"] == 1
        assert (
            operator.execute(
                "SELECT count(*) AS n FROM audit_events WHERE action='export.reviewed'"
            ).fetchone()["n"]
            == 1
        )


@pytest.mark.parametrize("scope", ["business", "account", "campaign", "domain", "contact"])
def test_new_suppression_blocks_cached_preview_and_repeated_download(workflow, scope):
    preview = prepare(workflow)
    identifier = uuid4()
    with workflow["roles"].connect("operator") as operator:
        download(operator, workflow, preview, identifier)
        review = workflow["review"]
        target = {
            "business": str(review.business_id),
            "account": str(review.business_id),
            "campaign": str(review.campaign_id),
            "domain": "example.org",
            "contact": workflow["route"].contact_hash,
        }[scope]
        suppress(
            operator,
            SuppressionCommand(
                schema_version="1.0",
                suppression_id=uuid4(),
                scope=scope,
                target_key=target,
                reason="Synthetic opt-out",
                effective_at=datetime.now(UTC),
            ),
            actor=workflow["actor"],
        )
        with pytest.raises(EligibilityError):
            download(operator, workflow, preview, identifier)
        with pytest.raises(EligibilityError):
            download(operator, workflow, preview, uuid4())
        new_preview = preview_export(operator, workflow["snapshot"].run_id, [review.id])
        assert new_preview["rows"] == [] and "Sales@example.org" not in str(new_preview)
        data = download(operator, workflow, new_preview, uuid4())
        assert list(csv.DictReader(io.StringIO(data.decode()))) == []


def test_unreviewed_or_out_of_cohort_records_never_leak_contact_details(workflow):
    with workflow["roles"].connect("operator") as operator:
        preview = preview_export(operator, workflow["snapshot"].run_id, [uuid4()])
        assert preview["rows"] == []
        assert preview["excluded"][0]["reasons"] == ["review_not_in_saved_cohort"]


def test_export_waiting_behind_sales_optout_rechecks_after_the_optout_commits(workflow):
    preview = prepare(workflow)
    started = threading.Event()
    backend = []
    now = datetime.now(UTC)
    event = SalesEvent(
        schema_version="1.0",
        event_id=uuid4(),
        business_id=workflow["review"].business_id,
        event_type="opt_out",
        event_at=now,
        recorded_at=now,
        evidence_ref="fixture:optout",
    )

    def export():
        with workflow["roles"].connect("operator") as operator:
            backend.append(operator.info.backend_pid)
            started.set()
            return download(operator, workflow, preview, uuid4())

    with ThreadPoolExecutor(max_workers=1) as pool:
        with workflow["roles"].connect("operator") as operator, operator.transaction():
            operator.execute(
                "SELECT bizdar_record_sales_event(%s,%s)",
                (Jsonb(event.model_dump(mode="json")), workflow["actor"]),
            )
            future = pool.submit(export)
            assert started.wait(2)
            deadline = time.monotonic() + 3
            while (
                not workflow["cohort"][0]
                .execute(
                    "SELECT EXISTS(SELECT 1 FROM pg_locks WHERE pid=%s AND NOT granted) AS waiting",
                    (backend[0],),
                )
                .fetchone()["waiting"]
            ):
                if future.done():
                    future.result()
                    pytest.fail("export bypassed the in-flight opt-out")
                assert time.monotonic() < deadline
                time.sleep(0.01)
        with pytest.raises(EligibilityError):
            future.result(timeout=5)
    assert (
        workflow["cohort"][0].execute("SELECT count(*) AS n FROM reviewed_exports").fetchone()["n"]
        == 0
    )
