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

    def __init__(self, store, responses=None, *, body=HTML):
        self.store, self.responses = store, responses or {}
        self.body = body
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
                    "body_bytes": len(self.body),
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
            body = self.store.put(io.BytesIO(self.body), max_bytes=4096)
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
    assert result["target_assessment"]["state"] == "working_alternative"
    # A working alternative cannot be silently dropped from the report.
    measurements["pages"].pop()
    with pytest.raises(ValueError, match="omit selected paths or counterevidence"):
        evaluate_measurements(store, identity, measurements)


def with_source_html(store, identity, body):
    saved = store.put(io.BytesIO(body), max_bytes=4096)
    return replace(
        identity,
        artifact=identity.artifact.model_copy(
            update={"sha256": saved.sha256, "path": saved.path, "byte_count": len(body)}
        ),
        body=body,
    )


def test_working_main_contact_and_broken_footer_are_not_a_target(audit_source):
    store, identity = audit_source
    # Same structure as the reported live false positive. URL spelling is not
    # evidence of page purpose: the navigation label identifies the Contact route.
    body = (
        b'<nav><a href="/waste-water-systems-1">Contact</a></nav>'
        b'<footer><a href="/contact/">Contact</a></footer>'
    )
    identity = with_source_html(store, identity, body)
    transport = Transport(store, {CONTACT: [404]}, body=body)
    measurements = collect_measurements(store, identity, transport)
    result, _ = evaluate_measurements(store, identity, measurements)
    assert result["outcome"] == "confirmed_fault"  # Keep the literal diagnostic.
    assert result["target_assessment"] == {
        "policy_version": "customer-journey-v1",
        "state": "working_alternative",
        "offered_paths": 2,
        "checked_paths": 2,
        "unchecked_paths": 0,
        "working_paths": 1,
        "direct_contact_options": 0,
        "unverified_alternatives": 0,
    }


def test_all_offered_customer_paths_must_be_missing_to_qualify(audit_source):
    store, identity = audit_source
    transport = Transport(store, {CONTACT: [404], QUOTE: [410]})
    result, _ = evaluate_measurements(
        store, identity, collect_measurements(store, identity, transport)
    )
    assert result["target_assessment"]["state"] == "blocked_customer_journey"
    assert result["target_assessment"]["offered_paths"] == 2
    assert result["target_assessment"]["unchecked_paths"] == 0


def test_unchecked_alternative_outside_capture_limit_holds_target(audit_source):
    store, identity = audit_source
    identity = with_source_html(
        store, identity, HTML + b'<a href="/other-contact">Contact the office</a>'
    )
    transport = Transport(store, {CONTACT: [404], QUOTE: [404]})
    result, _ = evaluate_measurements(
        store, identity, collect_measurements(store, identity, transport)
    )
    assert result["confirmed_faults"] == 2
    assert result["target_assessment"]["state"] == "incomplete_checks"
    assert result["target_assessment"]["unchecked_paths"] == 1


@pytest.mark.parametrize("href", ["tel:+1-519-217-2380", "mailto:office@example.com?subject=Hi"])
def test_offered_phone_or_email_is_counterevidence_to_automatic_target(audit_source, href):
    store, identity = audit_source
    identity = with_source_html(
        store, identity, HTML + f'<a href="{href}">Contact our office</a>'.encode()
    )
    transport = Transport(store, {CONTACT: [404], QUOTE: [404]})
    result, _ = evaluate_measurements(
        store, identity, collect_measurements(store, identity, transport)
    )
    assert result["target_assessment"]["state"] == "contact_alternative_offered"
    assert result["target_assessment"]["direct_contact_options"] == 1


def test_legacy_audit_replays_without_retroactive_qualification(audit_source):
    store, identity = audit_source
    measurements = collect_measurements(store, identity, Transport(store, {CONTACT: [404]}))
    measurements["version"] = "customer-path-measurements-v2"
    result, _ = evaluate_measurements(store, identity, measurements)
    assert result["version"] == "customer-path-audit-v1"
    assert "target_assessment" not in result


@pytest.mark.parametrize(
    "alternative",
    [
        b'<form><textarea name="message"></textarea></form>',
        b'<a href="https://appointments.example.net/">Book an appointment</a>',
        b'<a href="/contact?branch=main">Contact the office</a>',
    ],
)
def test_unverified_forms_and_unvisited_routes_hold_target(audit_source, alternative):
    store, identity = audit_source
    identity = with_source_html(store, identity, HTML + alternative)
    transport = Transport(store, {CONTACT: [404], QUOTE: [404]})
    result, _ = evaluate_measurements(
        store, identity, collect_measurements(store, identity, transport)
    )
    assert result["target_assessment"]["state"] == "incomplete_checks"
    assert result["target_assessment"]["unverified_alternatives"] == 1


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
    assert measurements["version"] == "customer-path-measurements-v3"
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


def test_foreign_redirect_is_specific_inconclusive_lineage_not_a_site_fault(audit_source):
    from bizdar.discovery.site_audit import AuditLineageUnavailable

    store, identity = audit_source
    transport = Transport(store)

    def redirected(url):
        report = transport(url)
        report["capture"]["capture"]["hops"].append(
            {
                "url": "https://unrelated.example.com/contact/",
                "status": 200,
            }
        )
        return report

    with pytest.raises(AuditLineageUnavailable, match="foreign or mismatched URL lineage"):
        collect_measurements(store, identity, redirected)


@pytest.mark.parametrize(
    "href",
    [
        "/contact/ ",
        " /contact/",
        "\t/contact/\n",
        "/con\ttact/",
        "\x1f/contact/\x1f",
    ],
)
def test_customer_paths_follow_browser_url_whitespace_rules(audit_source, href):
    store, identity = audit_source
    body = (f'<a href="{href}">Contact us</a>').encode()
    identity = with_source_html(store, identity, body)
    paths = customer_paths(identity.artifact, body, HOME)
    assert [p["target_url"] for p in paths] == [CONTACT]


@pytest.mark.parametrize(
    "href,expected",
    [
        ("/contact/%20", HOME + "contact/%20"),
        ("/contact/\u00a0", HOME + "contact/\u00a0"),
        ("/contact us/", HOME + "contact us/"),
    ],
)
def test_explicit_encoded_spaces_and_non_ascii_spaces_keep_their_meaning(
    audit_source, href, expected
):
    store, identity = audit_source
    body = (f'<a href="{href}">Contact us</a>').encode()
    identity = with_source_html(store, identity, body)
    assert customer_paths(identity.artifact, body, HOME)[0]["target_url"] == expected


def test_base_and_duplicate_links_share_browser_normalization(audit_source):
    store, identity = audit_source
    body = (
        b'<base href=" /booking/ "><a href="contact/ ">Contact us</a>'
        b'<a href="contact/">Contact us</a>'
    )
    identity = with_source_html(store, identity, body)
    assert [p["target_url"] for p in customer_paths(identity.artifact, body, HOME)] == [
        HOME + "booking/contact/"
    ]


def test_whitespace_does_not_make_foreign_or_destructive_paths_safe(audit_source):
    store, identity = audit_source
    body = (
        b'<a href=" https://foreign.example/contact/ ">Contact us</a>'
        b'<a href=" /account/delete/ ">Contact us</a>'
    )
    identity = with_source_html(store, identity, body)
    assert customer_paths(identity.artifact, body, HOME) == []


def test_audit_dispatches_normalized_offered_path_instead_of_false_404(audit_source):
    store, identity = audit_source
    body = b'<a href="/contact/ ">Contact us</a>'
    identity = with_source_html(store, identity, body)
    transport = Transport(store, {CONTACT + "%20": [404]}, body=body)
    measurements = collect_measurements(store, identity, transport)
    result, _ = evaluate_measurements(store, identity, measurements)
    assert result["outcome"] == "no_confirmed_fault"
    assert transport.calls == {HOME: 1, CONTACT: 1}
