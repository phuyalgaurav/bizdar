import pytest
from test_acquisition_catalogs import acquisition_binary as acquisition_binary
from test_daily_delivery import ingest_snapshot as ingest_snapshot
from test_daily_delivery import publish
from test_daily_delivery import repair_prospects as repair_prospects

from bizdar.discovery import site_audit
from bizdar.discovery.pipeline import AcquisitionReportUnavailable, daily_budget
from bizdar.platform.config import load_config
from tests.support.paths import ROOT

pytestmark = pytest.mark.integration


@pytest.mark.parametrize("case", ["budget_held", "unadmitted", "report_unavailable"])
def test_unfunded_or_unadmitted_audit_cannot_replace_previous_current_proof(
    database,
    runtime_roles,
    repair_prospects,
    acquisition_binary,
    tmp_path,
    monkeypatch,
    case,
):
    budget_held = case == "budget_held"
    store, entries = repair_prospects
    with runtime_roles.connect("worker") as worker:
        for entry in entries[:3]:
            assert publish(worker, entry)["new_delivery"]
    with database.connect() as conn:
        budget = daily_budget(
            conn, "automatic-discovery", load_config(ROOT / "config/runtime.toml").limits
        )
        if budget_held:
            conn.execute("UPDATE resource_budgets SET max_bytes=0 WHERE id=%s", (budget,))
        before = conn.execute(
            "SELECT count(*) AS n FROM audit_events WHERE action='discovery.site_audited'"
        ).fetchone()["n"]

    monkeypatch.setattr(
        site_audit, "service_environment", lambda *args: {"BIZDAR_DATABASE_URL": database.dsn}
    )
    monkeypatch.setattr(site_audit, "crawler_binary", lambda *args: acquisition_binary)
    monkeypatch.setattr(site_audit, "ArtifactStore", lambda *args, **kwargs: store)
    collect = site_audit.collect_measurements
    monkeypatch.setattr(
        site_audit,
        "collect_measurements",
        lambda store, identity, capture, **kwargs: collect(store, identity, capture, cached=None),
    )
    calls = []

    def unfunded(*args, **kwargs):
        calls.append(1)
        if budget_held:
            pytest.fail("budget hold dispatched a request")
        if case == "report_unavailable":
            raise AcquisitionReportUnavailable("web-0 did not return an acquisition report")
        return {"status": "failed", "capture": {"capture": {"hops": []}}}, None

    monkeypatch.setattr(site_audit, "capture_site", unfunded)
    outcome = site_audit.audit_sites(ROOT, tmp_path, businesses=1)
    assert outcome["processed"] == 0
    assert bool(outcome.get("budget_held")) == budget_held
    assert len(calls) == (0 if budget_held else 1)
    with database.connect() as conn:
        assert (
            conn.execute(
                "SELECT count(*) AS n FROM audit_events WHERE action='discovery.site_audited'"
            ).fetchone()["n"]
            == before
        )
        assert (
            conn.execute(
                "SELECT count(*) AS n FROM daily_deliveries WHERE bizdar_daily_delivery_current(id)"
            ).fetchone()["n"]
            == 3
        )
        assert (
            conn.execute(
                "SELECT count(*) AS n FROM audit_events WHERE action='discovery.site_audit_held'"
            ).fetchone()["n"]
            == 1
        )
