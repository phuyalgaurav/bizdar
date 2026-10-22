import json
import math

import pytest

from bizdar.discovery.preview import parse_preview
from bizdar.mapping.recipes import (
    apply_mapping,
    map_document,
    propose_mapping,
    refresh_mapping,
    schema_request,
)
from bizdar.models.decisions import DecisionAnswer, DecisionResponse, validate_response
from bizdar.models.schema import decide_schema


def preview(rows=None):
    return parse_preview(
        json.dumps(
            rows
            or [
                {
                    "business_name": "  Synthetic Cafe  ",
                    "business_id": "00019",
                    "country_code": "ca",
                    "website": "https://CAFE.example.com",
                    "business_phone": " 555-0100 ",
                },
                {
                    "business_name": "Synthetic Shop",
                    "business_id": "00020",
                    "country_code": "CA",
                    "website": None,
                    "business_phone": None,
                },
            ]
        ).encode(),
        fmt="json",
    )


def test_declarative_mapping_preserves_ids_and_marks_optional_missingness():
    source = preview()
    proposal = propose_mapping(source)
    assert proposal.status == "ready"
    rows = apply_mapping(source, proposal.recipe)
    assert [row.status for row in rows] == ["staged", "staged"]
    assert rows[0].fields["name"] == "Synthetic Cafe"
    assert rows[0].fields["external_id"] == "00019"
    assert rows[0].fields["website"] == "https://cafe.example.com/"
    assert rows[0].fields["country"] == "CA"
    assert rows[1].missing_fields == ["business_phone", "website"]
    assert proposal.recipe.sha256 == propose_mapping(source).recipe.sha256
    assert "official_url" not in rows[0].fields


@pytest.mark.parametrize(
    "change,reason",
    [
        ({"country_code": "not a country"}, "invalid_value:country"),
        ({"business_id": 12.5}, "invalid_value:external_id"),
        ({"business_id": True}, "invalid_value:external_id"),
        ({"business_id": 10**200}, "invalid_value:external_id"),
        ({"business_id": "0" * 201}, "invalid_value:external_id"),
        ({"business_name": "Total"}, "invalid_value:name"),
        ({"business_name": ""}, "missing_required:name"),
        ({"latitude": "nan", "longitude": "180"}, "invalid_value:latitude"),
        ({"latitude": "91", "longitude": "181"}, "invalid_value:latitude"),
        ({"latitude": "22"}, "unpaired_coordinates"),
        ({"website": "http://169.254.169.254/"}, "invalid_value:website"),
        ({"website": "https://user:pass@example.com/"}, "invalid_value:website"),
        ({"website": "https://example.com:444/"}, "invalid_value:website"),
        ({"website": "javascript:alert(1)"}, "invalid_value:website"),
    ],
)
def test_invalid_business_rows_are_quarantined_with_reasons(change, reason):
    row = {"business_name": "Synthetic Cafe", "business_id": "1", "country_code": "CA"}
    row.update(change)
    source = preview([row])
    mapped = apply_mapping(source, propose_mapping(source).recipe)
    assert mapped[0].status == "quarantined"
    assert reason in mapped[0].reasons
    assert not mapped[0].fields


def test_duplicates_and_aggregate_tables_never_look_like_distinct_businesses():
    source = preview(
        [
            {"business_name": "Synthetic A", "business_id": "same", "country_code": "CA"},
            {"business_name": "Synthetic B", "business_id": "same", "country_code": "CA"},
        ]
    )
    rows = apply_mapping(source, propose_mapping(source).recipe)
    assert all(row.status == "quarantined" for row in rows)
    aggregate = preview(
        [
            {
                "business_name": "Manufacturing",
                "business_id": "2026",
                "country_code": "CA",
                "number_of_businesses": 1000,
            }
        ]
    )
    proposal = propose_mapping(aggregate)
    assert proposal.status == "aggregate_statistics"
    assert proposal.recipe is None


def test_ambiguous_or_missing_fields_stay_pending_and_unsupported_language_abstains():
    source = preview(
        [
            {
                "business_name": "Synthetic",
                "legal_name": "Synthetic Two",
                "business_id": "1",
                "country_code": "CA",
            }
        ]
    )
    proposal = propose_mapping(source)
    assert proposal.status == "mapping_pending"
    assert proposal.reasons == ["ambiguous_target:name"]
    assert propose_mapping(preview(), language="ne").status == "mapping_pending"
    insufficient = preview([{"name": "Unspecified entity", "id": "1"}])
    assert propose_mapping(insufficient).recipe is None
    assert all(c.candidate_fields == ["unknown"] for c in schema_request(insufficient).columns)


def test_schema_changes_need_a_new_recipe_and_optional_additions_can_refresh():
    original = preview()
    recipe = propose_mapping(original).recipe
    rows = [dict(r.values, extra_column="new") for r in original.sample]
    optional = preview(rows)
    with pytest.raises(ValueError, match="schema_drift"):
        apply_mapping(optional, recipe)
    refreshed = refresh_mapping(optional, recipe)
    assert refreshed.status == "ready"
    assert refreshed.recipe.source_schema_hash != recipe.source_schema_hash
    assert len(apply_mapping(optional, refreshed.recipe)) == 2
    changed = preview(
        [{**r.values, "business_id": int(r.values["business_id"])} for r in original.sample]
    )
    assert refresh_mapping(changed, recipe).status == "mapping_pending"
    duplicate_alias = preview([dict(r.values, company_name="Other") for r in original.sample])
    assert refresh_mapping(duplicate_alias, recipe).status == "mapping_pending"


class SyntheticBackend:
    """Wire-validation fixture; never claimed as live model or mapping accuracy."""

    def decide(self, request):
        keys = request.questions["field"].criteria
        selected = next(iter(keys))
        logits = [10.0 if key == selected else 0.0 for key in keys]
        denominator = sum(math.exp(value) for value in logits)
        probabilities = {
            key: math.exp(value) / denominator for key, value in zip(keys, logits, strict=True)
        }
        return validate_response(
            request,
            DecisionResponse(
                model_id="IFM/K2-Type-0.9B",
                model_revision="0648c43e30d20d85b621e3604c397f8af4d5b1de",
                answers={
                    "field": DecisionAnswer(
                        selected=selected,
                        probabilities=probabilities,
                        temperature_scaled_logits=logits,
                    )
                },
                input_tokens=30,
                latency_ms=0,
                device="cpu",
                dtype="fixture",
            ),
        )


def test_model_refinement_requires_exact_request_and_validated_raw_traces():
    source = preview()
    request = schema_request(source)
    result = decide_schema(request, SyntheticBackend())
    assert propose_mapping(source, decision=result).status == "ready"
    changed = result.model_copy(deep=True)
    changed.source_schema_hash = "0" * 64
    with pytest.raises(ValueError, match="identity"):
        propose_mapping(source, decision=changed)
    changed = result.model_copy(deep=True)
    changed.fields[0].selected_field = "website"
    with pytest.raises(ValueError, match="disagrees"):
        propose_mapping(source, decision=changed)


def test_ingestion_maps_the_complete_document_and_checks_unsampled_duplicates():
    raw_rows = [
        {"business_name": f"Synthetic {i}", "business_id": str(i), "country_code": "CA"}
        for i in range(1000)
    ]
    raw_rows[-1]["business_id"] = "0"
    data = json.dumps(raw_rows).encode()
    sampled = parse_preview(data, fmt="json")
    assert len(sampled.sample) == 200
    mapped = map_document(data, fmt="json", recipe=propose_mapping(sampled).recipe)
    assert len(mapped) == 1000
    assert mapped[0].status == mapped[-1].status == "quarantined"
    assert mapped[0].reasons == mapped[-1].reasons == ["duplicate_external_id_in_document"]
    assert all(row.status == "staged" for row in mapped[1:-1])


def test_country_derivation_needs_both_geographic_scope_and_a_valid_postal_address():
    data = (
        b"Licence Number,Well Contractor,Address\n"
        b"001,Synthetic Firm,Example Town ON K1A 0B1\n"
        b"002,Synthetic Other,Unknown address\n"
    )
    source = parse_preview(data, fmt="csv")
    assert propose_mapping(source).status == "mapping_pending"
    assert propose_mapping(source, source_countries=["CA", "US"]).status == "mapping_pending"
    proposal = propose_mapping(source, source_countries=["CA"])
    assert proposal.status == "ready"
    rows = map_document(data, fmt="csv", recipe=proposal.recipe)
    assert rows[0].status == "staged"
    assert rows[0].fields["country"] == "CA"
    assert rows[0].derived_fields["country"] == "canadian_postal_and_source_coverage-v1"
    assert rows[1].status == "quarantined"
    assert "missing_required:country" in rows[1].reasons


def test_explicit_country_names_normalize_but_cannot_escape_source_coverage():
    source = preview(
        [
            {"business_name": "Synthetic Firm", "business_id": "001", "country": "Canada"},
            {"business_name": "Synthetic Other", "business_id": "002", "country": "US"},
        ]
    )
    proposal = propose_mapping(source, source_countries=["CA"])
    rows = apply_mapping(source, proposal.recipe)
    assert rows[0].fields["country"] == "CA"
    assert rows[1].status == "quarantined"
    assert rows[1].reasons == ["country_outside_source_coverage"]


def test_numeric_source_ids_obey_the_same_length_bound_as_text_ids():
    source = preview([{"business_name": "Synthetic", "business_id": 10**199, "country": "CA"}])
    row = apply_mapping(source, propose_mapping(source).recipe)[0]
    assert row.status == "staged"
    assert len(row.fields["external_id"]) == 200


def msb_preview(**changes):
    row = {
        "Organization Names (Legal and Operating)": "Synthetic\nTrading\r\nLabel",
        "MSB Registration Number": "M000001",
        "Business Address": "Example Town\nON K1A 0B1",
        "MSB Registration Status": "Registered",
        "Foreign MSB Indicator": "No",
    }
    row.update(changes)
    return preview([row])


def test_msb_recipe_records_gate_and_wrapped_observed_labels_without_verifying_identity():
    source = msb_preview()
    recipe = propose_mapping(source, source_countries=["CA"]).recipe
    assert recipe.version == "declarative-mapping-v3"
    assert recipe.source_row_gate.rule == "fintrac-domestic-registered-only-v1"
    row = apply_mapping(source, recipe)[0]
    assert row.status == "staged"
    assert row.fields["name"] == "Synthetic Trading Label"
    assert row.fields["address"] == "Example Town ON K1A 0B1"
    assert row.source_assertions == {
        "registration_status": "Registered",
        "foreign_msb_indicator": "No",
    }
    assert "official_url" not in row.fields


@pytest.mark.parametrize("status", ["Expired", "Ceased", "Revoked", "Not Selected", "", None])
def test_msb_inactive_unknown_or_absent_status_never_publishes(status):
    # A null/type change defers the source recipe; unknown text quarantines rows.
    source = msb_preview(**{"MSB Registration Status": status})
    proposal = propose_mapping(source, source_countries=["CA"])
    if status is None:
        assert proposal.status == "mapping_pending"
        return
    row = apply_mapping(source, proposal.recipe)[0]
    assert row.status == "quarantined" and not row.fields and not row.source_assertions
    assert row.reasons == ["source_row_gate:registration_status"]


@pytest.mark.parametrize("foreign", ["Yes", "Not Selected", "", None])
def test_msb_foreign_or_unknown_indicator_cannot_inherit_canadian_country(foreign):
    source = msb_preview(**{"Foreign MSB Indicator": foreign})
    proposal = propose_mapping(source, source_countries=["CA"])
    if foreign is None:
        assert proposal.status == "mapping_pending"
        return
    row = apply_mapping(source, proposal.recipe)[0]
    assert row.status == "quarantined"
    assert row.reasons == ["source_row_gate:foreign_msb_indicator"]


def test_msb_row_gate_cannot_be_omitted_or_downgraded_and_needs_indicator_column():
    source = msb_preview()
    recipe = propose_mapping(source, source_countries=["CA"]).recipe
    for changed in (
        recipe.model_copy(update={"source_row_gate": None}),
        recipe.model_copy(update={"version": "declarative-mapping-v2"}),
    ):
        with pytest.raises(ValueError, match="source_row_gate_mismatch"):
            apply_mapping(source, changed)
    row = dict(source.sample[0].values)
    del row["Foreign MSB Indicator"]
    assert propose_mapping(preview([row]), source_countries=["CA"]).status == "mapping_pending"


def test_v2_recipe_serialization_hash_and_strict_text_semantics_are_retained():
    from bizdar.discovery.preview import digest
    from bizdar.mapping.recipes import MappingRecipe

    source = preview()
    legacy = propose_mapping(source).recipe.model_dump(mode="json")
    legacy["version"] = "declarative-mapping-v2"
    legacy.pop("source_row_gate")
    for binding in legacy["bindings"]:
        binding["transform"] = "validated-business-field-v1"
    restored = MappingRecipe.model_validate(legacy)
    assert restored.model_dump(mode="json") == legacy
    assert restored.sha256 == digest(legacy)
    assert all(row.status == "staged" for row in apply_mapping(source, restored))
    wrapped = preview(
        [dict(row.values, business_name="Synthetic\nWrapped") for row in source.sample]
    )
    legacy["source_schema_hash"] = wrapped.schema_hash
    restored = MappingRecipe.model_validate(legacy)
    assert apply_mapping(wrapped, restored)[0].reasons == ["invalid_value:name"]


@pytest.mark.parametrize("field", ["business_name", "address"])
@pytest.mark.parametrize("value", ["Untrusted\x01Value", "\x1cUntrusted", "Untrusted\x1c"])
def test_mapping_whitespace_normalization_never_hides_other_controls(field, value):
    row = {"business_name": "Synthetic", "business_id": "001", "country": "CA"}
    row[field] = value
    source = preview([row])
    assert apply_mapping(source, propose_mapping(source).recipe)[0].status == "quarantined"
