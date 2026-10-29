"""Reviewed business schema and complete API partitions, not lead labels."""

import copy
import io
import json
from datetime import UTC, datetime

import pytest

from bizdar.discovery.inspect import inspect_run
from bizdar.discovery.preview import PreviewError, canonical, parse_preview
from bizdar.ingest.prepare import prepare_batches
from bizdar.mapping.recipes import apply_mapping, propose_mapping


def document():
    return {
        "type": "FeatureCollection",
        "features": [
            {
                "type": "Feature",
                "geometry": None,
                "properties": {
                    "BUSINESSID": 123,
                    "NAME": "Synthetic Business",
                    "COUNTRY": "Canada",
                    "PHONE_NO": "202-555-0100",
                    "WEBSITE": "https://synthetic.example/",
                    "PROVINCE": "Ontario",
                    "MUNICIPALITY": "Richmond Hill",
                    "POST_CODE": "L4B 1A1",
                },
            }
        ],
    }


def test_reviewed_schema_uses_explicit_country_business_key_and_general_contact():
    preview = parse_preview(canonical(document()), fmt="geojson")
    proposal = propose_mapping(preview, source_countries=["CA"])
    assert proposal.status == "ready" and proposal.recipe.version == "declarative-mapping-v6"
    row = apply_mapping(preview, proposal.recipe)[0]
    assert row.status == "staged" and row.fields["country"] == "CA"
    assert row.fields["external_id"] == "123" and not row.derived_fields
    with pytest.raises(ValueError):
        apply_mapping(
            preview, proposal.recipe.model_copy(update={"version": "declarative-mapping-v3"})
        )


def test_generic_name_is_not_a_new_global_alias_and_country_is_not_guessed():
    data = document()
    del data["features"][0]["properties"]["COUNTRY"]
    assert (
        propose_mapping(
            parse_preview(canonical(data), fmt="geojson"), source_countries=["CA"]
        ).status
        == "mapping_pending"
    )


@pytest.mark.parametrize("flag", [True, "false", 0, 1])
@pytest.mark.parametrize("nested", [True, False])
def test_api_transfer_limit_never_becomes_a_complete_prefix(flag, nested):
    data = copy.deepcopy(document())
    (data.setdefault("properties", {}) if nested else data)["exceededTransferLimit"] = flag
    with pytest.raises(PreviewError, match="incomplete_geojson_transfer"):
        parse_preview(canonical(data), fmt="geojson")


def test_partitions_keep_distinct_sources_and_declared_host_is_only_a_candidate(
    captured_york_preview,
):
    run, policy, store = captured_york_preview
    _, batches, inspected = prepare_batches(
        canonical(run), policy, store, now=datetime(2026, 10, 20, 12, tzinfo=UTC)
    )
    assert len(batches) == 2 and len({b.source_id for b in batches}) == 2
    for result in inspected["results"]:
        assert result["status"] == "preview_validated"
        row = result["records"][0]
        assert row["fields"]["website"] == "https://www.synthetic.example/"
        assert row["identity_state"] == "unresolved"
        assert row["derived_fields"]


@pytest.mark.parametrize(
    "attack", ["owner", "licenseInfo", "url", "partition", "dataset", "title", "countries"]
)
def test_consumer_independently_rejects_changed_metadata_and_partition(
    captured_york_preview, attack
):
    run, policy, store = captured_york_preview
    candidate = run["results"][0]["admission"]["candidate"]
    if attack in {"owner", "licenseInfo", "url"}:
        raw = json.loads(store.read(candidate["metadata_hash"], max_bytes=4096))
        raw[attack] = "unreviewed"
        artifact = store.put(io.BytesIO(canonical(raw)), max_bytes=4096)
        candidate["metadata_hash"] = artifact.sha256
        dataset = candidate["extensions"]["acquisition.dataset_id"]
        ref = f"urn:sha256:{artifact.sha256}#dataset={dataset}"
        candidate["license_evidence_ref"] = ref
        run["results"][0]["admission"]["approval"]["evidence_ref"] = ref
    elif attack == "partition":
        candidate["distribution_url"] += "&outFields=*"
    elif attack == "dataset":
        candidate["extensions"]["acquisition.dataset_id"] = "york-business-2024-mod64-1"
    elif attack == "countries":
        candidate["countries"] = ["US"]
    else:
        candidate["title"] = "unreviewed"
    results = inspect_run(
        canonical(run), policy, store, now=datetime(2026, 10, 20, 12, tzinfo=UTC)
    )["results"]
    assert results[0]["status"] == "quarantined" and not results[0]["records"]
    assert results[1]["status"] == "preview_validated"
