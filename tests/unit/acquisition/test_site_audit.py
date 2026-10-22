"""Customer-path faults require repeated observed failures and retained counterevidence."""

import hashlib
import io
import json
from collections import defaultdict
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest

from bizdar.contracts.acquisition import EvidenceArtifact
from bizdar.discovery.preview import canonical
from bizdar.discovery.site_audit import (
    IdentitySnapshot,
    collect_measurements,
    customer_paths,
    evaluate_measurements,
)
from bizdar.platform.artifacts import ArtifactStore

HOME = "https://example.com/"
CONTACT = HOME + "contact/"
QUOTE = HOME + "quote/"
HTML = b'<a href="/contact/">Contact us</a><a href="/quote/">Request a quote</a>'


@pytest.fixture
def audit_source(tmp_path):
    with ArtifactStore(tmp_path / "artifacts") as store:
        captured = store.put(io.BytesIO(HTML), max_bytes=4096)
        artifact = EvidenceArtifact(
            artifact_id=uuid4(),
            sha256=captured.sha256,
            path=captured.path,
            source_url=CONTACT,
            captured_at=datetime.now(UTC) - timedelta(hours=1),
            mime_type="text/html",
            byte_count=len(HTML),
        )
        identity = IdentitySnapshot(
            uuid4(),
            {"result_ref": "urn:sha256:" + "a" * 64, "identity": {"website_url": CONTACT}},
            {"canonical_name": "Synthetic business"},
            artifact,
            HTML,
        )
        yield store, identity


class Transport:
    """Synthetic Go report shapes; no network and no business-quality assertions."""

    def __init__(self, store, responses=None):
        self.store, self.responses = store, responses or {}
        self.calls = defaultdict(int)
        self.number = 0

    def __call__(self, url):
        self.number += 1
        choices = self.responses.get(url, [200])
        status = choices[min(self.calls[url], len(choices) - 1)]
        self.calls[url] += 1
        input_artifact = self.store.put(io.BytesIO(canonical({"url": url})), max_bytes=4096)
        capture = {
            "requested_url": url,
            "source_url": url,
            "captured_at": (
                datetime.now(UTC) - timedelta(minutes=5) + timedelta(seconds=3 * self.number)
            ).isoformat(),
            "hops": [
                {
                    "url": url,
                    "status": status,
                    "reservation_id": str(uuid4()),
                    "body_bytes": len(HTML),
                    "policy_rule": "synthetic-test",
                }
            ],
        }
        report = {
            "version": "web-capture-run-v2",
            "input_ref": input_artifact.ref,
            "status": "captured" if status == 200 else "failed",
            "capture": {"capture": capture},
        }
        if status == 200:
            body = self.store.put(io.BytesIO(HTML), max_bytes=4096)
            capture.update(
                mime_type="text/html",
                artifact={
                    "sha256": body.sha256,
                    "byte_count": body.byte_count,
                },
            )
        else:
            report["error"] = f"web HTTP status {status}"
        return report


def test_repeated_not_found_qualifies_a_measured_fault_with_working_counterevidence(audit_source):
    store, identity = audit_source
    transport = Transport(store, {CONTACT: [404, 410]})
    measurements = collect_measurements(store, identity, transport)
    result, _ = evaluate_measurements(store, identity, measurements)
    assert result["outcome"] == "confirmed_fault"
    assert result["confirmed_faults"] == 1
    assert result["intent"] == "unknown"
    assert [p["state"] for p in result["paths"]] == [
        "http_reachable",
        "confirmed_not_found",
        "http_reachable",
    ]
    assert len(result["paths"][1]["observations"]) == 2
    assert transport.calls == {HOME: 1, CONTACT: 2, QUOTE: 1}
    # A working alternative cannot be silently dropped from the report.
    measurements["pages"].pop()
    with pytest.raises(ValueError, match="omit selected paths or counterevidence"):
        evaluate_measurements(store, identity, measurements)


def test_hosted_wix_site_checks_verified_path_without_inventing_an_account_root_fault(audit_source):
    store, original = audit_source
    website = "https://synthetic.wixsite.com/actual-business"
    identity = replace(
        original,
        payload={**original.payload, "identity": {"website_url": website}},
        artifact=original.artifact.model_copy(update={"source_url": website}),
    )
    transport = Transport(store, {"https://synthetic.wixsite.com/": [404]})
    measurements = collect_measurements(store, identity, transport)
    result, _ = evaluate_measurements(store, identity, measurements)
    assert measurements["version"] == "customer-path-measurements-v2"
    assert result["paths"][0]["target_url"] == website
    assert result["paths"][0]["label"] == "Verified site page"
    assert result["outcome"] == "no_confirmed_fault"
    assert "https://synthetic.wixsite.com/" not in transport.calls


def test_legacy_root_based_manifest_still_replays_exactly(audit_source):
    store, original = audit_source
    identity = replace(
        original,
        payload={
            **original.payload,
            "identity": {"website_url": "https://synthetic.wixsite.com/actual-business"},
        },
    )
    root_identity = replace(
        identity,
        payload={**identity.payload, "identity": {"website_url": "https://synthetic.wixsite.com/"}},
    )
    measurements = collect_measurements(store, root_identity, Transport(store))
    measurements["version"] = "customer-path-measurements-v1"
    result, _ = evaluate_measurements(store, identity, measurements)
    assert result["paths"][0]["target_url"] == "https://synthetic.wixsite.com/"
    assert result["paths"][0]["label"] == "Website home"


@pytest.mark.parametrize("status", [0, 401, 403, 429, 500, 503])
def test_denials_transport_errors_and_server_failures_are_not_confirmed_faults(
    audit_source, status
):
    store, identity = audit_source
    transport = Transport(store, {CONTACT: [status]})
    result, _ = evaluate_measurements(
        store, identity, collect_measurements(store, identity, transport)
    )
    assert result["confirmed_faults"] == 0
    assert result["outcome"] == "inconclusive"
    assert transport.calls[CONTACT] == 1


def test_recovery_on_second_request_is_retained_and_abstains(audit_source):
    store, identity = audit_source
    result, _ = evaluate_measurements(
        store,
        identity,
        collect_measurements(
            store,
            identity,
            Transport(store, {CONTACT: [404, 200]}),
        ),
    )
    assert result["confirmed_faults"] == 0
    assert result["outcome"] == "inconclusive"
    assert [o["http_status"] for o in result["paths"][1]["observations"]] == [404, 200]


def test_reachable_pages_do_not_invent_a_need_or_buying_probability(audit_source):
    store, identity = audit_source
    result, _ = evaluate_measurements(
        store,
        identity,
        collect_measurements(
            store,
            identity,
            Transport(store),
        ),
    )
    assert result["outcome"] == "no_confirmed_fault"
    assert result["confirmed_faults"] == 0
    assert result["intent"] == "unknown"
    assert "probability" not in result


def test_fresh_transport_reports_replay_without_repeating_network_work(audit_source):
    store, identity = audit_source
    transport = Transport(store, {CONTACT: [404]})
    measurements = collect_measurements(store, identity, transport)
    original = evaluate_measurements(store, identity, measurements)[0]

    def unexpected_network(url):
        raise AssertionError("fresh captured endpoints should be replayed")

    replayed = collect_measurements(store, identity, unexpected_network, cached=measurements)
    result, _ = evaluate_measurements(store, identity, replayed)
    assert result["confirmed_faults"] == original["confirmed_faults"] == 1
    assert result["paths"] == original["paths"]
    # Replaying old responses must not extend their evidence lifetime.
    assert result["valid_until"] == original["valid_until"]


def test_collector_separates_recorded_responses_before_confirming_a_fault(audit_source):
    store, identity = audit_source
    transport = Transport(store, {CONTACT: [404]})
    first = None

    def capture(url):
        nonlocal first
        if url == CONTACT and first is not None:
            assert (datetime.now(UTC) - first).total_seconds() >= 2
        report = transport(url)
        now = datetime.now(UTC)
        report["capture"]["capture"]["captured_at"] = now.isoformat()
        if url == CONTACT and first is None:
            first = now
        return report

    result, _ = evaluate_measurements(
        store, identity, collect_measurements(store, identity, capture)
    )
    assert result["confirmed_faults"] == 1


def test_cached_repeats_below_the_time_requirement_are_probed_again(audit_source):
    store, identity = audit_source
    measurements = collect_measurements(store, identity, Transport(store, {CONTACT: [404]}))
    page = measurements["pages"][1]
    first = json.loads(store.read(page["report_refs"][0][11:], max_bytes=65536))
    second = json.loads(store.read(page["report_refs"][1][11:], max_bytes=65536))
    second["capture"]["capture"]["captured_at"] = (
        datetime.fromisoformat(first["capture"]["capture"]["captured_at"])
        + timedelta(milliseconds=1900)
    ).isoformat()
    page["report_refs"][1] = store.put(io.BytesIO(canonical(second)), max_bytes=65536).ref
    assert evaluate_measurements(store, identity, measurements)[0]["confirmed_faults"] == 0
    fresh = Transport(store, {CONTACT: [404]})
    replay = collect_measurements(store, identity, fresh, cached=measurements)
    assert fresh.calls == {CONTACT: 2}
    assert evaluate_measurements(store, identity, replay)[0]["confirmed_faults"] == 1


def test_inconclusive_reports_are_retried_instead_of_cached_as_a_fault(audit_source):
    store, identity = audit_source
    measurements = collect_measurements(store, identity, Transport(store, {CONTACT: [503]}))
    recovered = Transport(store)
    fresh = collect_measurements(store, identity, recovered, cached=measurements)
    result, _ = evaluate_measurements(store, identity, fresh)
    assert recovered.calls == {CONTACT: 1}
    assert result["outcome"] == "no_confirmed_fault"


def test_old_cached_reports_require_new_transport_observations(audit_source):
    store, identity = audit_source
    measurements = collect_measurements(store, identity, Transport(store))
    for page in measurements["pages"]:
        report = json.loads(store.read(page["report_refs"][0][11:], max_bytes=65536))
        report["capture"]["capture"]["captured_at"] = (
            datetime.now(UTC) - timedelta(days=2)
        ).isoformat()
        page["report_refs"] = [store.put(io.BytesIO(canonical(report)), max_bytes=65536).ref]
    fresh = Transport(store)
    result, _ = evaluate_measurements(
        store,
        identity,
        collect_measurements(
            store,
            identity,
            fresh,
            cached=measurements,
        ),
    )
    assert fresh.calls == {HOME: 1, CONTACT: 1, QUOTE: 1}
    assert result["outcome"] == "no_confirmed_fault"


def test_unlinked_targets_and_duplicate_reports_cannot_become_evidence(audit_source):
    store, identity = audit_source
    measurements = collect_measurements(store, identity, Transport(store, {CONTACT: [404]}))
    page = measurements["pages"][1]
    page["report_refs"][1] = page["report_refs"][0]
    with pytest.raises(ValueError, match="distinct transport reports"):
        evaluate_measurements(store, identity, measurements)
    page["link"]["target_url"] = HOME + "invented-missing-page"
    with pytest.raises(ValueError, match="not offered"):
        evaluate_measurements(store, identity, measurements)


def test_replaying_one_reservation_or_immediate_repeat_does_not_confirm_fault(audit_source):
    store, identity = audit_source
    measurements = collect_measurements(store, identity, Transport(store, {CONTACT: [404]}))
    page = measurements["pages"][1]
    reports = [json.loads(store.read(ref[11:], max_bytes=65536)) for ref in page["report_refs"]]
    capture = reports[1]["capture"]["capture"]
    original = reports[0]["capture"]["capture"]
    capture["hops"][0]["reservation_id"] = original["hops"][0]["reservation_id"]
    capture["captured_at"] = original["captured_at"]
    page["report_refs"][1] = store.put(io.BytesIO(canonical(reports[1])), max_bytes=65536).ref
    # If the entire second report was identical, duplicate refs are rejected first.
    if page["report_refs"][0] == page["report_refs"][1]:
        with pytest.raises(ValueError, match="distinct"):
            evaluate_measurements(store, identity, measurements)
    else:
        assert evaluate_measurements(store, identity, measurements)[0]["confirmed_faults"] == 0


def test_only_offered_safe_same_site_actions_are_selected(audit_source):
    _, identity = audit_source
    body = b"""<a href="https://[invalid">Contact</a>
    <a href="https://foreign.example.com/">Contact</a>
    <a href="//user:password@example.com/contact">Contact</a>
    <a href="/reset-account">Contact</a><a href="/%72eset-account">Contact</a>
    <a href="/contact?delete=1">Contact</a><a href="/contact#delete">Contact</a>
    <a href="/contact" hidden>Contact</a>
    <div aria-hidden="true"><a href="/quote">Get a quote</a></div>
    <a href="/directory" download>Contact</a><a href="/contact">Home</a>
    <a href="/safe-contact/">Contact us</a>"""
    artifact = identity.artifact.model_copy(
        update={
            "sha256": hashlib.sha256(body).hexdigest(),
            "byte_count": len(body),
        }
    )
    assert [p["target_url"] for p in customer_paths(artifact, body, HOME)] == [
        HOME + "safe-contact/"
    ]


def test_foreign_base_does_not_relabel_relative_links_as_first_party(audit_source):
    _, identity = audit_source
    body = b'<base href="https://foreign.example/"><a href="contact">Contact</a>'
    artifact = identity.artifact.model_copy(
        update={
            "sha256": hashlib.sha256(body).hexdigest(),
            "byte_count": len(body),
        }
    )
    assert customer_paths(artifact, body, HOME) == []
