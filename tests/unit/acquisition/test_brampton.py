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
                    "GLOBALID": "{A0000000-0000-4000-8000-000000000001}",
                    "COMPANY_NAME": "Synthetic Business",
                    "WEBURL": "www.synthetic.example",
                    "BUSINESS_FULL_ADDRESS": "1 Synthetic Road",
                    "CITY": "Brampton",
                    "PROVINCE": "Ontario",
                    "POSTAL_CODE": "L6V 1A1",
                    "PHONE": "202-555-0100",
                    "OPERATIONAL": "YES",
                },
            }
        ],
    }


def test_reviewed_schema_requires_operational_and_geographic_corroboration():
    preview = parse_preview(canonical(document()), fmt="geojson")
    proposal = propose_mapping(preview, source_countries=["CA"])
    assert proposal.status == "ready" and proposal.recipe.version == "declarative-mapping-v7"
    row = apply_mapping(preview, proposal.recipe)[0]
    assert row.status == "staged" and row.fields["country"] == "CA"
    assert row.fields["external_id"] == "a0000000-0000-4000-8000-000000000001"
    assert row.fields["website"] == "https://www.synthetic.example/"
    assert row.source_assertions["operational_declaration"] == "YES"
    with pytest.raises(ValueError):
        apply_mapping(
            preview, proposal.recipe.model_copy(update={"version": "declarative-mapping-v3"})
        )


@pytest.mark.parametrize(
    "field,value",
    [
        ("OPERATIONAL", "NO"),
        ("OPERATIONAL", None),
        ("CITY", "Toronto"),
        ("POSTAL_CODE", "bad"),
        ("GLOBALID", "not-a-guid"),
    ],
)
def test_invalid_census_rows_cannot_publish(field, value):
    data = document()
    data["features"][0]["properties"][field] = value
    preview = parse_preview(canonical(data), fmt="geojson")
    proposal = propose_mapping(preview, source_countries=["CA"])
    assert proposal.status == "ready"
    assert apply_mapping(preview, proposal.recipe)[0].status == "quarantined"


def test_unreviewed_guid_and_phone_columns_are_not_global_aliases():
    data = document()
    del data["features"][0]["properties"]["OPERATIONAL"]
    preview = parse_preview(canonical(data), fmt="geojson")
    assert propose_mapping(preview, source_countries=["CA"]).status == "mapping_pending"
    assert (
        propose_mapping(
            parse_preview(canonical(document()), fmt="geojson"), source_countries=["US"]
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
    captured_brampton_preview,
):
    run, policy, store = captured_brampton_preview
    _, batches, inspected = prepare_batches(
        canonical(run), policy, store, now=datetime(2026, 10, 20, 12, tzinfo=UTC)
    )
    assert len(batches) == 2 and len({b.source_id for b in batches}) == 2, inspected["results"]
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
    captured_brampton_preview, attack
):
    run, policy, store = captured_brampton_preview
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
        candidate["extensions"]["acquisition.dataset_id"] = "brampton-business-guid16-1"
    elif attack == "countries":
        candidate["countries"] = ["US"]
    else:
        candidate["title"] = "unreviewed"
    results = inspect_run(
        canonical(run), policy, store, now=datetime(2026, 10, 20, 12, tzinfo=UTC)
    )["results"]
    assert results[0]["status"] == "quarantined" and not results[0]["records"]
    assert results[1]["status"] == "preview_validated"
