"""Synthetic schema regressions, never live lead-quality evidence."""

import json
from datetime import date

import pytest

from bizdar.discovery.preview import digest, parse_preview
from bizdar.mapping.recipes import MappingRecipe, apply_mapping, propose_mapping, refresh_mapping


def source(**changes):
    row = {
        "Legal Name": "1234567 Ontario Inc.",
        "Operating name": "Synthetic Collections",
        "Address": "1 Example Street",
        "City": "Toronto",
        "Province": "ON",
        "Postal code": "M5C 1C4",
        "Country": "Canada",
        "Telephone": "416-555-0101",
        "Website": "N/A",
        "Email": "N/A",
        "Licence type": "Collection Agency",
        "Licence number": "001",
        "Licence status": "Issued",
        "Expiry date": "12/31/2026",
    }
    row.update(changes)
    return parse_preview(json.dumps([row]).encode(), fmt="json")


def recipe(preview):
    return propose_mapping(preview, source_countries=["CA"], evaluated_on=date(2026, 10, 25)).recipe


def test_missing_website_retains_phone_and_legal_operating_names_without_a_gap_claim():
    preview = source()
    bound = recipe(preview)
    assert bound.version == "declarative-mapping-v4"
    row = apply_mapping(preview, bound)[0]
    assert row.status == "staged"
    assert (
        row.fields["name"]
        == "Legal Name: 1234567 Ontario Inc., Operating Name: Synthetic Collections"
    )
    assert row.fields["business_phone"] == "416-555-0101"
    assert row.fields["external_id"] == "001"
    assert "website" not in row.fields
    assert row.missing_fields == ["website"]
    assert row.source_assertions["website_declaration"] == "N/A"
    assert row.source_assertions["licence_expiry_date"] == "2026-12-31"
    assert "official_url" not in row.fields
    restored = MappingRecipe.model_validate_json(bound.model_dump_json())
    assert restored.sha256 == bound.sha256
    assert apply_mapping(preview, restored) == [row]
    assert refresh_mapping(preview, restored).recipe == restored


@pytest.mark.parametrize(
    "changes,reason",
    [
        ({"Expiry date": "1/1/2020"}, "source_row_gate:licence_expiry"),
        ({"Expiry date": "N/A"}, "source_row_gate:licence_expiry"),
        ({"Expiry date": "2026-12-31"}, "source_row_gate:licence_expiry"),
        ({"Expiry date": "2/30/2027"}, "source_row_gate:licence_expiry"),
        ({"Licence status": "Revoked"}, "source_row_gate:licence_status"),
        ({"Licence status": "Unknown"}, "source_row_gate:licence_status"),
        ({"Website": "javascript:alert(1)"}, "invalid_value:website"),
        ({"Country": "US"}, "country_outside_source_coverage"),
    ],
)
def test_expired_unknown_malformed_or_out_of_scope_rows_stay_quarantined(changes, reason):
    preview = source(**changes)
    row = apply_mapping(preview, recipe(preview))[0]
    assert row.status == "quarantined" and not row.fields and not row.source_assertions
    assert reason in row.reasons


def test_appointment_with_explicit_no_expiry_preserves_the_declaration():
    preview = source(**{"Licence status": "Appointed (Bailiff)", "Expiry date": "N/A"})
    row = apply_mapping(preview, recipe(preview))[0]
    assert row.status == "staged"
    assert row.source_assertions["licence_expiry_declaration"] == "N/A"
    assert "licence_expiry_date" not in row.source_assertions


def test_capture_date_and_full_schema_are_required_and_old_semantics_cannot_inherit_profile():
    preview = source()
    assert propose_mapping(preview, source_countries=["CA"]).reasons == [
        "licence_gate_requires_capture_date"
    ]
    bound = recipe(preview)
    with pytest.raises(ValueError, match="source_row_gate_mismatch"):
        apply_mapping(preview, bound.model_copy(update={"version": "declarative-mapping-v3"}))
    incomplete = parse_preview(
        json.dumps(
            [
                {
                    "business_name": "Synthetic",
                    "business_id": "1",
                    "country": "CA",
                    "Telephone": "416-555-0101",
                    "Website": "N/A",
                }
            ]
        ).encode(),
        fmt="json",
    )
    ordinary = propose_mapping(incomplete).recipe
    row = apply_mapping(incomplete, ordinary)[0]
    assert "invalid_value:website" in row.reasons
    assert "business_phone" not in [b.target_field for b in ordinary.bindings]


def test_v3_serialized_recipe_and_missing_value_semantics_stay_exact():
    preview = parse_preview(
        b'[{"legal_name":"Synthetic","licence_number":"01","country":"CA","website":"N/A"}]',
        fmt="json",
    )
    old = propose_mapping(preview).recipe
    snapshot = old.model_dump(mode="json")
    assert snapshot["version"] == "declarative-mapping-v3"
    assert old.sha256 == digest(snapshot)
    assert MappingRecipe.model_validate(snapshot).model_dump(mode="json") == snapshot
    assert apply_mapping(preview, old)[0].reasons == ["invalid_value:website"]


def test_real_candidate_website_is_preserved_and_not_replaced_by_missingness():
    preview = source(**{"Website": "https://synthetic.example.com"})
    row = apply_mapping(preview, recipe(preview))[0]
    assert row.fields["website"] == "https://synthetic.example.com/"
    assert "website_declaration" not in row.source_assertions


@pytest.mark.parametrize("value", ["WWW.EXAMPLE.COM", "example.com/contact", "www.example.com/"])
def test_reviewed_registry_hostnames_become_candidates_with_exact_raw_declaration(value):
    preview = source(**{"Website": value})
    bound = recipe(preview)
    row = apply_mapping(preview, bound)[0]
    assert row.status == "staged"
    assert row.fields["website"].startswith("https://")
    assert row.source_assertions["website_declaration"] == value
    assert row.derived_fields["website"] == "https_for_registry_hostname-v1"
    # Existing v4 recipes explicitly bound strict URL validation. Restoring one
    # must not silently enable this source-specific transform.
    legacy = bound.model_copy(deep=True)
    next(
        b for b in legacy.bindings if b.target_field == "website"
    ).transform = "validated-business-field-v2"
    assert apply_mapping(preview, legacy)[0].reasons == ["invalid_value:website"]


@pytest.mark.parametrize(
    "value",
    [
        "127.0.0.1",
        "169.254.169.254",
        "//example.com",
        "javascript:alert(1)",
        "user:secret@example.com",
        "example.com:1234",
        "not a hostname",
        "file:///etc/passwd",
    ],
)
def test_registry_hostname_transform_cannot_admit_private_or_malformed_targets(value):
    preview = source(**{"Website": value})
    row = apply_mapping(preview, recipe(preview))[0]
    assert row.status == "quarantined"
    assert "invalid_value:website" in row.reasons
