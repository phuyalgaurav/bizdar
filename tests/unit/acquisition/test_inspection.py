import copy
import hashlib
import json
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest

from bizdar.discovery.inspect import inspect_run
from bizdar.discovery.preview import canonical

NOW = datetime(2026, 10, 20, 12, tzinfo=UTC)


@pytest.mark.parametrize("allowed", [True, False])
def test_scoped_distribution_url_is_rechecked_by_the_consumer(captured_preview, allowed):
    original, policy_bytes, store = captured_preview
    run = copy.deepcopy(original)
    policy = json.loads(policy_bytes)
    source = run["results"][0]["admission"]["candidate"]["distribution_url"]
    policy["rules"][0]["distribution_urls"] = [
        source if allowed else source.replace("establishments", "other")
    ]
    policy_bytes = canonical(policy)
    run["policy_sha256"] = hashlib.sha256(policy_bytes).hexdigest()
    checked = inspect_run(canonical(run), policy_bytes, store, now=NOW)
    assert (checked["results"][0]["status"] == "preview_validated") is allowed


def test_inspection_stages_replayable_sample_records_with_full_lineage(captured_preview):
    run, policy, store = captured_preview
    first = inspect_run(canonical(run), policy, store, now=NOW)
    assert first == inspect_run(canonical(run), policy, store, now=NOW)
    candidate = first["results"][0]
    assert candidate["status"] == "preview_validated"
    records = candidate["records"]
    assert len(records) == 2
    assert records[0]["fields"]["external_id"] == "001"
    assert all(r["identity_state"] == "unresolved" for r in records)
    assert all(
        r["mapping_sha256"] and r["raw_artifact_sha256"] and r["metadata_sha256"] for r in records
    )
    assert records[0]["source_record_id"] != records[1]["source_record_id"]
    assert records[1]["missing_fields"] == ["website"]


@pytest.mark.parametrize(
    "attack",
    [
        "expired",
        "license",
        "dataset_id",
        "distribution",
        "title",
        "publisher",
        "origin",
        "mime",
        "raw_hash",
        "bytes",
        "policy_rule",
        "evidence_ref",
        "future_capture",
        "capture_before_admission",
        "hop_rule",
        "hop_status",
        "hop_body_bytes",
        "no_hops",
    ],
)
def test_saved_capture_or_policy_tampering_cannot_stage_records(captured_preview, attack):
    original, policy, store = captured_preview
    run = copy.deepcopy(original)
    entry = run["results"][0]
    candidate, capture = entry["admission"]["candidate"], entry["capture"]
    now = NOW
    if attack == "expired":
        now += timedelta(days=2)
    elif attack == "license":
        candidate["extensions"]["acquisition.declared_license"] = "unreviewed"
    elif attack == "dataset_id":
        candidate["extensions"]["acquisition.dataset_id"] = "other"
    elif attack == "distribution":
        candidate["distribution_url"] = "https://files.example.com/other.csv"
    elif attack == "title":
        candidate["title"] = "Invented title"
    elif attack == "publisher":
        candidate["publisher"] = "Invented publisher"
    elif attack == "origin":
        capture["hops"][0]["url"] = "https://unapproved.example.com/data.csv"
    elif attack == "mime":
        capture["mime_type"] = "text/html"
    elif attack == "raw_hash":
        capture["artifact"]["sha256"] = "0" * 64
    elif attack == "bytes":
        capture["artifact"]["byte_count"] += 1
    elif attack == "policy_rule":
        candidate["policy_rule"] = "model-says-allowed"
    elif attack == "evidence_ref":
        candidate["license_evidence_ref"] = "made-up"
    elif attack == "future_capture":
        capture["captured_at"] = (now + timedelta(hours=1)).isoformat()
    elif attack == "capture_before_admission":
        capture["captured_at"] = (now - timedelta(hours=2)).isoformat()
    elif attack == "hop_rule":
        capture["hops"][0]["policy_rule"] = "different-rule"
    elif attack == "hop_status":
        capture["hops"][0]["status"] = 403
    elif attack == "hop_body_bytes":
        capture["hops"][0]["body_bytes"] += 1
    elif attack == "no_hops":
        capture["hops"] = []
    checked = inspect_run(canonical(run), policy, store, now=now)
    assert checked["results"][0]["status"] == "quarantined"
    assert not checked["results"][0]["records"]


def test_changed_policy_bytes_or_duplicate_candidates_fail_the_manifest(captured_preview):
    run, policy, store = captured_preview
    with pytest.raises(ValueError, match="policy_hash"):
        inspect_run(canonical(run), policy + b"\n", store, now=NOW)
    run["results"].append(copy.deepcopy(run["results"][0]))
    with pytest.raises(ValueError, match="duplicate_candidate"):
        inspect_run(canonical(run), policy, store, now=NOW)


def test_failed_download_does_not_block_inspection_of_healthy_captures(captured_preview):
    run, policy, store = captured_preview
    failed = copy.deepcopy(run["results"][0])
    failed["admission"]["candidate"]["candidate_id"] = str(uuid4())
    failed.update(
        status="fetch_failed",
        error="synthetic transport failure",
        capture={
            "requested_url": "https://files.example.com/failure.csv",
            "source_url": "",
            "captured_at": "0001-01-01T00:00:00Z",
            "mime_type": "",
            "artifact": {"sha256": "", "byte_count": 0},
            "hops": None,
        },
    )
    run["results"].insert(0, failed)
    result = inspect_run(canonical(run), policy, store, now=NOW)
    assert [r["status"] for r in result["results"]] == ["fetch_failed", "preview_validated"]


@pytest.mark.parametrize(
    "version", ["catalog-parser-v1", "catalog-parser-v2", "catalog-parser-v3", "catalog-parser-v4"]
)
def test_supported_catalog_versions_preserve_json_provenance(captured_preview, version):
    run, policy, store = captured_preview
    run["catalog_parser_version"] = version
    checked = inspect_run(canonical(run), policy, store, now=NOW)
    assert checked["results"][0]["status"] == "preview_validated"


def test_unknown_metadata_family_cannot_use_saved_permission(captured_preview):
    run, policy, store = captured_preview
    run["catalog_parser_version"] = "catalog-parser-v3"
    run["results"][0]["admission"]["candidate"]["extensions"]["acquisition.family"] = (
        "unsupported-rdf-family"
    )
    checked = inspect_run(canonical(run), policy, store, now=NOW)
    result = checked["results"][0]
    assert result["status"] == "quarantined"
    assert result["reasons"] == ["preview_validation:unsupported_metadata_provenance_family"]
    assert not result["records"]
