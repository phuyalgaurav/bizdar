"""Frozen bilingual registry shape; no company or website assertions from missing cells."""

import csv
import io

import pytest

from bizdar.discovery.preview import parse_preview
from bizdar.mapping.recipes import apply_mapping, map_document, propose_mapping
from tests.support.paths import ROOT


def plant_preview(*, changes=None, remove=None):
    rows = list(
        csv.DictReader(io.StringIO((ROOT / "tests/fixtures/registry-plants.csv").read_text()))
    )
    rows[0].update(changes or {})
    if remove:
        for row in rows:
            row.pop(remove)
    text = io.StringIO(newline="")
    writer = csv.DictWriter(text, fieldnames=list(rows[0]))
    writer.writeheader()
    writer.writerows(rows)
    data = text.getvalue().encode("cp1252")
    return parse_preview(data, fmt="csv", legacy_encoding="cp1252"), data


def test_exact_plant_registry_maps_complete_document_without_guessing_a_website():
    preview, data = plant_preview()
    proposal = propose_mapping(preview, source_countries=["CA"])
    assert proposal.status == "ready" and proposal.recipe.version == "declarative-mapping-v5"
    rows = map_document(data, fmt="csv", recipe=proposal.recipe, legacy_encoding="cp1252")
    assert rows[0].status == "staged" and rows[1].status == "quarantined"
    assert rows[0].fields["external_id"] == "0012"
    assert rows[0].fields["country"] == "CA" and rows[0].fields["business_phone"] == "519-217-2389"
    assert (
        "website" not in rows[0].fields and "website_declaration" not in rows[0].source_assertions
    )
    assert rows[0].derived_fields["country"] == "ontario_plant_province_postal_and_source-v1"
    assert proposal.recipe.model_dump(mode="json")["country_from_ontario_plant_address"] is True


@pytest.mark.parametrize(
    "changes",
    [
        {"Province": "QC"},
        {"Province": ""},
        {"Postal Code_Code postal": "H2X 1Y4"},
        {"Postal Code_Code postal": "K9O 9O9"},
        {"Postal Code_Code postal": ""},
    ],
)
def test_country_derivation_requires_matching_province_postal_and_source_scope(changes):
    preview, _ = plant_preview(changes=changes)
    recipe = propose_mapping(preview, source_countries=["CA"]).recipe
    assert apply_mapping(preview, recipe)[0].status == "quarantined"


def test_bilingual_aliases_require_the_reviewed_whole_schema_and_canadian_coverage():
    preview, _ = plant_preview(remove="Beef_Boeuf")
    assert propose_mapping(preview, source_countries=["CA"]).status == "mapping_pending"
    preview, _ = plant_preview()
    assert propose_mapping(preview, source_countries=["GB"]).status == "mapping_pending"
    recipe = propose_mapping(preview, source_countries=["CA"]).recipe
    with pytest.raises(ValueError):
        apply_mapping(preview, recipe.model_copy(update={"version": "declarative-mapping-v3"}))


def test_legacy_mapping_serialization_and_country_rule_are_unchanged():
    source = parse_preview(
        b'business_name,business_id,address\nSynthetic,001,"1 Road, Ottawa, K1A 0B1"\n', fmt="csv"
    )
    recipe = propose_mapping(source, source_countries=["CA"]).recipe
    assert recipe.version == "declarative-mapping-v3"
    assert "country_from_ontario_plant_address" not in recipe.model_dump(mode="json")
    assert (
        apply_mapping(source, recipe)[0].derived_fields["country"]
        == "canadian_postal_and_source_coverage-v1"
    )
