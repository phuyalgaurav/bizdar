"""Conservative mappings: reviewed aliases, bounded model options, no source code execution.

Output rows remain source records with unresolved identity. A name, registry ID or
candidate website never proves current trading activity or an official domain.
"""

import ipaddress
import math
import re
import unicodedata
from datetime import date
from typing import Literal
from urllib.parse import urlsplit, urlunsplit
from uuid import NAMESPACE_URL, UUID, uuid5

from pydantic import Field, JsonValue, model_serializer

from bizdar.contracts.common import Record, Sha256
from bizdar.contracts.intelligence import (
    ColumnCandidate,
    SchemaDecisionRequest,
    SchemaDecisionResult,
    TargetField,
)
from bizdar.discovery.preview import Preview, SampleRow, decode_document, digest, normalized_header

VERSION = "declarative-mapping-v3"
REQUIRED = {"name", "external_id", "country"}
ALIASES = {
    "name": {
        "business_name",
        "company_name",
        "legal_name",
        "trading_name",
        "establishment_name",
        "well_contractor",
        "organization_names_(legal_and_operating)",
    },
    "external_id": {
        "business_id",
        "company_id",
        "registry_id",
        "registration_number",
        "licence_number",
        "license_number",
        "msb_registration_number",
    },
    "country": {"country_code", "country_iso2", "country"},
    "region": {"region", "province", "state"},
    "city": {"city", "municipality", "town"},
    "address": {"address", "street_address", "business_address"},
    "postal_code": {"postal_code", "postcode", "zip_code"},
    "latitude": {"latitude", "lat"},
    "longitude": {"longitude", "lon", "lng"},
    "website": {"website", "website_url", "business_website"},
    "business_phone": {"business_phone", "business_telephone", "phone_number"},
    "category": {"business_category", "business_type", "industry"},
}
# These explicit statistical column names block admission even under misleading
# business-looking headers. Employee/branch counts are deliberately not aliases.
AGGREGATE_COLUMNS = {
    "count",
    "number_of_businesses",
    "total_businesses",
    "business_count",
    "percentage",
    "observation_value",
}


CANADIAN_POSTAL = re.compile(
    r"\b[ABCEGHJ-NPRSTVXY][0-9][ABCEGHJ-NPRSTVWXYZ][ -]?[0-9][ABCEGHJ-NPRSTVWXYZ][0-9]\b", re.I
)
COUNTRY_NAMES = {
    "canada": "CA",
    "united states": "US",
    "united states of america": "US",
    "usa": "US",
    "united kingdom": "GB",
    "uk": "GB",
    "australia": "AU",
    "new zealand": "NZ",
    "nepal": "NP",
}


def key(name: str) -> str:
    return re.sub(r"[\s-]+", "_", normalized_header(name))


# Exact reviewed registry shape. These bilingual aliases must not turn an
# arbitrary plant/production table into business records.
PLANT_FIELDS = {
    key("Plant Name_ Nom de l'usine"): "name",
    key("Plant Number_No. de l'usine"): "external_id",
    key("Address_Adresse"): "address",
    key("City_Ville"): "city",
    key("Province"): "region",
    key("Postal Code_Code postal"): "postal_code",
    key("Telephone_Téléphone"): "business_phone",
}
PLANT_COLUMNS = set(PLANT_FIELDS) | {
    key(name)
    for name in (
        "Latitude",
        "Longitude",
        "Beef_Boeuf",
        "Buffalo,Yak_Bison, Yack",
        "Veal, Light Calves_Veaux de boucherie, Veaux légers",
        "Goats, Lamb, Sheep_Chèvres, Agneaux, Moutons",
        "Deer, Elk_Cerfs, Élans",
        "Pigs_Porcs",
        "Chicken, Fowl_Poulet, Oiseaux de basse-cour",
        "Turkeys_Dindes",
        "Ducks, Geese_Canards, Oies",
        "Fancy Poultry_Volaille à chair fine",
        "Rabbits_Lapins",
        "Emus, Ostrich, Rhea_Émeus, Autruches, Nandous",
        "Alpaca, Llama_Alpaga, Lama",
        "FSMP_ETVA",
        "FP_ETVA avec abattoir",
        "Animal Class_Catégorie d'animaux",
    )
}
ONTARIO_PLANT_POSTAL = re.compile(
    r"[KLMNP][0-9][ABCEGHJ-NPRSTVWXYZ][ -]?[0-9][ABCEGHJ-NPRSTVWXYZ][0-9]", re.I
)


def _plant_columns(columns):
    names = [key(c.name) for c in columns]
    return len(names) == len(PLANT_COLUMNS) and set(names) == PLANT_COLUMNS


YORK_FIELDS = {
    "businessid": "external_id",
    "name": "name",
    "country": "country",
    "phone_no": "business_phone",
    "website": "website",
    "province": "region",
    "municipality": "city",
    "post_code": "postal_code",
}


def _york_columns(columns):
    names = [key(c.name) for c in columns]
    return len(names) == len(set(names)) and set(names) in (
        set(YORK_FIELDS),
        set(YORK_FIELDS) | {"objectid"},
    )


STRATHCONA_FIELDS = {
    "globalid": "external_id",
    "name": "name",
    "address": "address",
    "phone": "business_phone",
    "website": "website",
    "lat": "latitude",
    "long": "longitude",
}


def _strathcona_columns(columns):
    names = [key(c.name) for c in columns]
    expected = set(STRATHCONA_FIELDS)
    return len(names) == len(set(names)) and set(names) in (expected, expected | {"objectid"})


BRAMPTON_FIELDS = {
    "globalid": "external_id",
    "company_name": "name",
    "weburl": "website",
    "business_full_address": "address",
    "city": "city",
    "province": "region",
    "postal_code": "postal_code",
    "phone": "business_phone",
}


def _brampton_columns(columns):
    names = [key(c.name) for c in columns]
    expected = set(BRAMPTON_FIELDS) | {"operational"}
    return len(names) == len(set(names)) and set(names) in (expected, expected | {"objectid"})


class BramptonRowGate(Record):
    rule: Literal["brampton-operational-v1"] = "brampton-operational-v1"
    status_column: str


class Binding(Record):
    source_column: str
    target_field: TargetField
    observed_types: list[str]
    transform: Literal[
        "validated-business-field-v1", "validated-business-field-v2", "registry-website-hostname-v1"
    ] = "validated-business-field-v1"


class SourceRowGate(Record):
    rule: Literal["fintrac-domestic-registered-only-v1"] = "fintrac-domestic-registered-only-v1"
    status_column: str
    domestic_column: str


class LicenceRowGate(Record):
    rule: Literal["ontario-licensed-businesses-v1"] = "ontario-licensed-businesses-v1"
    evaluated_on: date
    status_column: str
    expiry_column: str
    operating_name_column: str


LICENCE_COLUMNS = {
    "legal_name",
    "operating_name",
    "address",
    "city",
    "province",
    "postal_code",
    "country",
    "telephone",
    "website",
    "email",
    "licence_type",
    "licence_number",
    "licence_status",
    "expiry_date",
}


def _licence_columns(columns) -> bool:
    names = [key(c.name) for c in columns]
    return set(names) == LICENCE_COLUMNS and len(names) == len(LICENCE_COLUMNS)


def _source_row_gate(columns, *, evaluated_on: date | None = None):
    if any(key(c.name) == "operational" for c in columns):
        if not _brampton_columns(columns):
            raise ValueError("brampton_gate_missing_or_ambiguous_columns")
        return BramptonRowGate(
            status_column=next(c.name for c in columns if key(c.name) == "operational")
        )
    if any(key(c.name) in {"licence_status", "expiry_date"} for c in columns):
        if not _licence_columns(columns):
            raise ValueError("licence_gate_missing_or_ambiguous_columns")
        if evaluated_on is None:
            raise ValueError("licence_gate_requires_capture_date")
        names = {key(c.name): c.name for c in columns}
        if any(c.types != ["string"] for c in columns):
            raise ValueError("licence_gate_requires_text_columns")
        return LicenceRowGate(
            evaluated_on=evaluated_on,
            status_column=names["licence_status"],
            expiry_column=names["expiry_date"],
            operating_name_column=names["operating_name"],
        )
    status = [c.name for c in columns if key(c.name) == "msb_registration_status"]
    if not status:
        return None
    domestic = [c.name for c in columns if key(c.name) == "foreign_msb_indicator"]
    if len(status) != 1 or len(domestic) != 1:
        raise ValueError("msb_status_gate_missing_or_ambiguous_columns")
    if any(c.types != ["string"] for c in columns if c.name in status + domestic):
        raise ValueError("msb_status_gate_requires_text_columns")
    return SourceRowGate(status_column=status[0], domestic_column=domestic[0])


class MappingRecipe(Record):
    version: Literal[
        "declarative-mapping-v2",
        "declarative-mapping-v3",
        "declarative-mapping-v4",
        "declarative-mapping-v5",
        "declarative-mapping-v6",
        "declarative-mapping-v7",
        "declarative-mapping-v8",
    ] = VERSION
    source_schema_hash: Sha256
    bindings: list[Binding]
    evidence_refs: list[str]
    source_countries: list[str] = Field(default_factory=list)
    country_from_canadian_address: bool = False
    country_from_ontario_plant_address: bool = Field(
        default=False, exclude_if=lambda value: not value
    )
    country_from_strathcona_coordinates: bool = Field(
        default=False, exclude_if=lambda value: not value
    )
    source_row_gate: SourceRowGate | LicenceRowGate | BramptonRowGate | None = None

    @model_serializer(mode="wrap")
    def _serialize(self, handler):
        result = handler(self)
        # Existing v2 snapshots keep their exact serialized shape and checksum.
        if self.version == "declarative-mapping-v2" and self.source_row_gate is None:
            result.pop("source_row_gate", None)
        return result

    @property
    def sha256(self) -> str:
        return digest(self.model_dump(mode="json"))


class MappingProposal(Record):
    status: Literal["ready", "aggregate_statistics", "mapping_pending"]
    reasons: list[str]
    recipe: MappingRecipe | None
    request: SchemaDecisionRequest


class RowDisposition(Record):
    ordinal: int
    decoded_row_hash: Sha256
    status: Literal["staged", "quarantined"]
    reasons: list[str]
    fields: dict[str, JsonValue] = Field(default_factory=dict)
    missing_fields: list[str] = Field(default_factory=list)
    derived_fields: dict[str, str] = Field(default_factory=dict)
    source_assertions: dict[str, str] = Field(default_factory=dict)


def schema_request(preview: Preview, *, language: str = "en") -> SchemaDecisionRequest:
    columns = []
    for column in preview.columns:
        matches = [target for target, names in ALIASES.items() if key(column.name) in names]
        if _strathcona_columns(preview.columns) and key(column.name) in STRATHCONA_FIELDS:
            matches = [STRATHCONA_FIELDS[key(column.name)]]
        if _brampton_columns(preview.columns) and key(column.name) in BRAMPTON_FIELDS:
            matches = [BRAMPTON_FIELDS[key(column.name)]]
        if _york_columns(preview.columns) and key(column.name) in YORK_FIELDS:
            matches = [YORK_FIELDS[key(column.name)]]
        if _plant_columns(preview.columns) and key(column.name) in PLANT_FIELDS:
            matches = [PLANT_FIELDS[key(column.name)]]
        if _licence_columns(preview.columns) and key(column.name) == "telephone":
            matches.append("business_phone")
        samples = []
        for row in preview.sample:
            value = row.values.get(column.name)
            if value is not None:
                text = str(value)[:160]
                if text not in samples:
                    samples.append(text)
            if len(samples) == 20:
                break
        columns.append(
            ColumnCandidate(
                source_column=column.name,
                declared_type="|".join(column.types),
                sample_values=samples,
                candidate_fields=[*matches, "unknown"],
            )
        )
    request_id = uuid5(
        NAMESPACE_URL, digest([VERSION, preview.schema_hash, preview.artifact_sha256, language])
    )
    return SchemaDecisionRequest(
        schema_version="1.0",
        request_id=request_id,
        source_schema_hash=preview.schema_hash,
        language=language,
        columns=columns,
    )


def propose_mapping(
    preview: Preview,
    *,
    language: str = "en",
    decision: SchemaDecisionResult | None = None,
    source_countries: list[str] | None = None,
    evaluated_on: date | None = None,
) -> MappingProposal:
    request = schema_request(preview, language=language)
    if {key(c.name) for c in preview.columns} & AGGREGATE_COLUMNS:
        return MappingProposal(
            status="aggregate_statistics",
            reasons=["statistical_columns"],
            recipe=None,
            request=request,
        )
    if language.lower() not in {"en", "en-us", "en-gb"}:
        return MappingProposal(
            status="mapping_pending",
            reasons=["unsupported_mapping_language"],
            recipe=None,
            request=request,
        )
    chosen = {}
    evidence = ["schema:" + preview.schema_hash]
    if decision is not None:
        # B owns response/trace validation. A additionally requires supplied
        # candidates and a single source per canonical field before activation.
        from bizdar.models.schema import validate_schema_result

        result = validate_schema_result(request, decision)
        if result.outcome != "supported":
            return MappingProposal(
                status="mapping_pending",
                reasons=["model_" + result.outcome],
                recipe=None,
                request=request,
            )
        chosen = {
            f.source_column: f.selected_field
            for f in result.fields
            if f.selected_field != "unknown"
        }
        evidence.extend(ref for field in result.fields for ref in field.evidence_refs)
    else:
        for column in request.columns:
            options = [field for field in column.candidate_fields if field != "unknown"]
            if len(options) == 1:
                chosen[column.source_column] = options[0]
    targets = list(chosen.values())
    ambiguous = sorted({t for t in targets if targets.count(t) > 1})
    if ambiguous:
        return MappingProposal(
            status="mapping_pending",
            reasons=["ambiguous_target:" + t for t in ambiguous],
            recipe=None,
            request=request,
        )
    countries = sorted(set(source_countries or []))
    if any(not re.fullmatch("[A-Z]{2}", c) for c in countries):
        raise ValueError("invalid_source_country_scope")
    derive_county_country = (
        "country" not in targets
        and countries == ["CA"]
        and _strathcona_columns(preview.columns)
        and {"latitude", "longitude"} <= set(targets)
    )
    derive_plant_country = (
        "country" not in targets
        and countries == ["CA"]
        and _plant_columns(preview.columns)
        and {"address", "region", "postal_code"} <= set(targets)
    )
    derive_country = (
        not derive_plant_country
        and not derive_county_country
        and "country" not in targets
        and countries == ["CA"]
        and "address" in targets
    )
    missing = sorted(
        REQUIRED
        - set(targets)
        - (
            {"country"}
            if derive_country or derive_plant_country or derive_county_country
            else set()
        )
    )
    if missing:
        return MappingProposal(
            status="mapping_pending",
            reasons=["missing_required_mapping:" + t for t in missing],
            recipe=None,
            request=request,
        )
    try:
        row_gate = _source_row_gate(preview.columns, evaluated_on=evaluated_on)
    except ValueError as error:
        return MappingProposal(
            status="mapping_pending", reasons=[str(error)], recipe=None, request=request
        )
    types = {c.name: c.types for c in preview.columns}
    recipe = MappingRecipe(
        version="declarative-mapping-v8"
        if derive_county_country
        else "declarative-mapping-v7"
        if _brampton_columns(preview.columns)
        else "declarative-mapping-v6"
        if _york_columns(preview.columns)
        else "declarative-mapping-v5"
        if derive_plant_country
        else "declarative-mapping-v4"
        if isinstance(row_gate, LicenceRowGate)
        else VERSION,
        source_schema_hash=preview.schema_hash,
        bindings=[
            Binding(
                source_column=name,
                target_field=target,
                observed_types=types[name],
                transform="registry-website-hostname-v1"
                if (
                    isinstance(row_gate, LicenceRowGate)
                    or _york_columns(preview.columns)
                    or _brampton_columns(preview.columns)
                    or _strathcona_columns(preview.columns)
                )
                and target == "website"
                else "validated-business-field-v2",
            )
            for name, target in sorted(chosen.items())
        ],
        evidence_refs=sorted(set(evidence)),
        source_countries=countries,
        country_from_canadian_address=derive_country,
        country_from_ontario_plant_address=derive_plant_country,
        country_from_strathcona_coordinates=derive_county_country,
        source_row_gate=row_gate,
    )
    return MappingProposal(status="ready", reasons=[], recipe=recipe, request=request)


def _licence_assertions(row: SampleRow, gate: LicenceRowGate):
    status = row.values.get(gate.status_column)
    expiry = row.values.get(gate.expiry_column)
    assertions, errors = {}, []
    statuses = {"issued", "appointed (bailiff)", "appointed bailiff"}
    if not isinstance(status, str) or status.strip().casefold() not in statuses:
        errors.append("source_row_gate:licence_status")
    else:
        assertions["licence_status"] = status.strip()
    expiry_text = expiry.strip() if isinstance(expiry, str) else ""
    if (
        expiry_text == "N/A"
        and isinstance(status, str)
        and status.strip().casefold() in statuses - {"issued"}
    ):
        assertions["licence_expiry_declaration"] = expiry_text
    else:
        try:
            if not re.fullmatch(r"\d{1,2}/\d{1,2}/\d{4}", expiry_text):
                raise ValueError("invalid_date")
            month, day, year = map(int, expiry_text.split("/"))
            expiry_date = date(year, month, day)
            if expiry_date < gate.evaluated_on:
                raise ValueError("expired")
            assertions["licence_expiry_date"] = expiry_date.isoformat()
        except ValueError:
            errors.append("source_row_gate:licence_expiry")
    assertions["licence_evaluated_on"] = gate.evaluated_on.isoformat()
    return assertions, errors


def _text(value, max_length: int) -> str:
    if not isinstance(value, str):
        raise ValueError("not_string")
    result = unicodedata.normalize("NFKC", value).strip()
    if (
        not result
        or len(result) > max_length
        or any(unicodedata.category(c).startswith("C") for c in result)
    ):
        raise ValueError("invalid_text")
    return result


def _convert(field: str, value, *, display_whitespace: bool = False):
    if field == "external_id":
        if type(value) is int and value >= 0:
            return _text(str(value), 200)
        return _text(value, 200)
    if field in {"latitude", "longitude"}:
        if type(value) not in {str, int, float}:
            raise ValueError("invalid_coordinate")
        try:
            number = float(value)
        except (ValueError, OverflowError) as error:
            raise ValueError("invalid_coordinate") from error
        bound = 90 if field == "latitude" else 180
        if not math.isfinite(number) or not -bound <= number <= bound:
            raise ValueError("invalid_coordinate")
        return number
    if display_whitespace and field in {"name", "address"} and isinstance(value, str):
        # Preserve a publisher's wrapped display label/address as a single
        # observed value. Other controls and source IDs stay strict.
        value = value.replace("\r", " ").replace("\n", " ").replace("\t", " ")
        if any(unicodedata.category(c).startswith("C") for c in value):
            raise ValueError("invalid_text")
        value = " ".join(value.split())
    text = _text(value, 500 if field == "name" else 2000)
    if field == "name" and text.casefold() in {
        "total",
        "all businesses",
        "all industries",
        "unknown",
        "n/a",
    }:
        raise ValueError("aggregate_or_missing_name")
    if field == "country":
        text = COUNTRY_NAMES.get(text.casefold(), text.upper())
        if not re.fullmatch("[A-Z]{2}", text):
            raise ValueError("country_requires_iso2")
    if field == "website":
        url = urlsplit(text)
        if (
            url.scheme not in {"http", "https"}
            or not url.hostname
            or url.username is not None
            or url.password is not None
            or url.fragment
            or url.port not in {None, 80 if url.scheme == "http" else 443}
        ):
            raise ValueError("invalid_candidate_website")
        hostname = url.hostname.rstrip(".").lower()
        try:
            ip = ipaddress.ip_address(hostname)
        except ValueError:
            if (
                len(hostname) > 253
                or "." not in hostname
                or any(
                    not re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", label)
                    for label in hostname.split(".")
                )
            ):
                raise ValueError("invalid_candidate_hostname") from None
        else:
            if not ip.is_global or ip.is_multicast:
                raise ValueError("nonpublic_candidate_website")
            if ip.version == 6:
                hostname = "[" + str(ip) + "]"
        return urlunsplit((url.scheme, hostname, url.path or "/", url.query, ""))
    return text


def apply_mapping(preview: Preview, recipe: MappingRecipe) -> list[RowDisposition]:
    return _apply_rows(
        preview, recipe, preview.sample, duplicate_reason="duplicate_external_id_in_sample"
    )


def map_document(
    data: bytes, *, fmt: str, recipe: MappingRecipe, legacy_encoding: str | None = None
) -> list[RowDisposition]:
    """Map every validated source row; samples never substitute for ingestion."""
    preview, rows = decode_document(data, fmt=fmt, legacy_encoding=legacy_encoding)
    return _apply_rows(preview, recipe, rows, duplicate_reason="duplicate_external_id_in_document")


def _apply_rows(
    preview: Preview, recipe: MappingRecipe, source_rows: list[SampleRow], *, duplicate_reason: str
) -> list[RowDisposition]:
    # Recipes are immutable. Optional additions need a newly derived recipe;
    # do not silently relabel old-schema work as new-schema work.
    if recipe.source_schema_hash != preview.schema_hash:
        raise ValueError("schema_drift_requires_resampling")
    columns = {c.name: c for c in preview.columns}
    gate_date = (
        recipe.source_row_gate.evaluated_on
        if isinstance(recipe.source_row_gate, LicenceRowGate)
        else None
    )
    expected_gate = _source_row_gate(preview.columns, evaluated_on=gate_date)
    if (
        recipe.source_row_gate != expected_gate
        or (recipe.version == "declarative-mapping-v2" and expected_gate is not None)
        or (
            isinstance(expected_gate, LicenceRowGate)
            != (recipe.version == "declarative-mapping-v4")
        )
    ):
        raise ValueError("source_row_gate_mismatch")
    expected_transform = (
        "validated-business-field-v1"
        if recipe.version == "declarative-mapping-v2"
        else "validated-business-field-v2"
    )
    targets, sources = set(), set()
    for binding in recipe.bindings:
        if (
            binding.source_column not in columns
            or not (
                binding.transform == expected_transform
                or (
                    isinstance(expected_gate, LicenceRowGate)
                    or recipe.version == "declarative-mapping-v6"
                    and _york_columns(preview.columns)
                    or recipe.version == "declarative-mapping-v7"
                    and _brampton_columns(preview.columns)
                    or recipe.version == "declarative-mapping-v8"
                    and _strathcona_columns(preview.columns)
                )
                and binding.target_field == "website"
                and binding.transform == "registry-website-hostname-v1"
            )
            or binding.target_field == "unknown"
            or binding.target_field in targets
            or binding.source_column in sources
            or columns[binding.source_column].types != binding.observed_types
            or binding.target_field not in ALIASES
            or not (
                key(binding.source_column) in ALIASES[binding.target_field]
                or isinstance(expected_gate, LicenceRowGate)
                and binding.target_field == "business_phone"
                and key(binding.source_column) == "telephone"
                or recipe.version == "declarative-mapping-v6"
                and _york_columns(preview.columns)
                and YORK_FIELDS.get(key(binding.source_column)) == binding.target_field
                or recipe.version == "declarative-mapping-v7"
                and _brampton_columns(preview.columns)
                and BRAMPTON_FIELDS.get(key(binding.source_column)) == binding.target_field
                or recipe.version == "declarative-mapping-v8"
                and _strathcona_columns(preview.columns)
                and STRATHCONA_FIELDS.get(key(binding.source_column)) == binding.target_field
                or recipe.version == "declarative-mapping-v5"
                and _plant_columns(preview.columns)
                and PLANT_FIELDS.get(key(binding.source_column)) == binding.target_field
            )
        ):
            raise ValueError("invalid_mapping_recipe")
        targets.add(binding.target_field)
        sources.add(binding.source_column)
    if (recipe.version == "declarative-mapping-v7") != isinstance(expected_gate, BramptonRowGate):
        raise ValueError("invalid_brampton_mapping_shape")
    if recipe.version == "declarative-mapping-v6" and not _york_columns(preview.columns):
        raise ValueError("invalid_york_mapping_shape")
    county_country = recipe.country_from_strathcona_coordinates
    if (
        (recipe.version == "declarative-mapping-v8") != county_country
        or county_country
        and (
            not _strathcona_columns(preview.columns)
            or recipe.source_countries != ["CA"]
            or not {"latitude", "longitude"} <= targets
            or "country" in targets
            or recipe.country_from_canadian_address
            or recipe.country_from_ontario_plant_address
        )
    ):
        raise ValueError("invalid_county_country_derivation")
    derived_country = recipe.country_from_canadian_address
    plant_country = recipe.country_from_ontario_plant_address
    if (
        (recipe.version == "declarative-mapping-v5") != plant_country
        or plant_country
        and (
            not _plant_columns(preview.columns)
            or recipe.source_countries != ["CA"]
            or not {"address", "region", "postal_code"} <= targets
            or "country" in targets
            or derived_country
        )
    ):
        raise ValueError("invalid_plant_country_derivation")
    if derived_country and (
        recipe.source_countries != ["CA"] or "address" not in targets or "country" in targets
    ):
        raise ValueError("invalid_country_derivation")
    if not REQUIRED <= targets | (
        {"country"} if derived_country or plant_country or county_country else set()
    ):
        raise ValueError("mapping_missing_required_fields")
    rows, external_ids = [], set()
    # Detect repeated source IDs before producing either row as an unambiguous entity.
    id_column = next(b.source_column for b in recipe.bindings if b.target_field == "external_id")
    repeated = set()
    for row in source_rows:
        try:
            value = _convert("external_id", row.values.get(id_column))
            if isinstance(expected_gate, BramptonRowGate) or county_country:
                value = str(UUID(value))
            if value in external_ids:
                repeated.add(value)
            external_ids.add(value)
        except ValueError:
            pass
    for row in source_rows:
        fields, missing, errors, derived, assertions = {}, [], [], {}, {}
        if isinstance(expected_gate, LicenceRowGate):
            assertions, errors = _licence_assertions(row, expected_gate)
        elif isinstance(expected_gate, BramptonRowGate):
            status = row.values.get(expected_gate.status_column)
            if status != "YES":
                errors.append("source_row_gate:operational")
            else:
                assertions["operational_declaration"] = status
        elif expected_gate is not None:
            for column, required, assertion in (
                (expected_gate.status_column, "registered", "registration_status"),
                (expected_gate.domestic_column, "no", "foreign_msb_indicator"),
            ):
                value = row.values.get(column)
                if not isinstance(value, str) or value.strip().casefold() != required:
                    errors.append("source_row_gate:" + assertion)
                else:
                    assertions[assertion] = value.strip()
        for binding in recipe.bindings:
            value = row.values.get(binding.source_column)
            if (
                isinstance(expected_gate, LicenceRowGate)
                and binding.target_field in {"website", "business_phone"}
                and isinstance(value, str)
                and value.strip() == "N/A"
            ):
                assertions[binding.target_field + "_declaration"] = value.strip()
                value = None
            if value is None or isinstance(value, str) and not value.strip():
                missing.append(binding.target_field)
                if binding.target_field in REQUIRED:
                    errors.append("missing_required:" + binding.target_field)
                continue
            try:
                if (
                    binding.transform == "registry-website-hostname-v1"
                    and isinstance(value, str)
                    and ":" not in value.split("/", 1)[0]
                    and not value.startswith("/")
                ):
                    # This source declares hostnames, not absolute URLs. The
                    # candidate still passes the same public-host validation
                    # and later owned-site corroboration. Old bindings retain
                    # their strict URL semantics and exact replay checksum.
                    raw_website = value
                    value = "https://" + value.strip()
                    assertions["website_declaration"] = raw_website
                    derived["website"] = "https_for_registry_hostname-v1"
                fields[binding.target_field] = _convert(
                    binding.target_field,
                    value,
                    display_whitespace=recipe.version != "declarative-mapping-v2",
                )
                if (
                    isinstance(expected_gate, BramptonRowGate) or county_country
                ) and binding.target_field == "external_id":
                    fields["external_id"] = str(UUID(fields["external_id"]))
            except ValueError:
                errors.append("invalid_value:" + binding.target_field)
        if isinstance(expected_gate, LicenceRowGate) and "name" in fields:
            try:
                operating = _text(row.values.get(expected_gate.operating_name_column), 500)
                assertions["legal_name"] = fields["name"]
                assertions["operating_name"] = operating
                if operating != "N/A":
                    fields["name"] = _text(
                        f"Legal Name: {fields['name']}, Operating Name: {operating}", 500
                    )
            except ValueError:
                errors.append("source_row_gate:operating_name")
        if ("latitude" in fields) != ("longitude" in fields):
            errors.append("unpaired_coordinates")
        if county_country:
            # The reviewed directory covers Strathcona County. Require both
            # retained coordinates to be within its Canadian Alberta vicinity;
            # the source scope alone never manufactures a row's country.
            if (
                53.0 <= fields.get("latitude", float("inf")) <= 54.5
                and -114.0 <= fields.get("longitude", float("inf")) <= -111.5
            ):
                fields["country"] = "CA"
                derived["country"] = "strathcona_source_and_canadian_coordinates-v1"
            else:
                errors.append("missing_required:country")
        if derived_country:
            if isinstance(expected_gate, BramptonRowGate):
                if (
                    fields.get("region", "").casefold() in {"on", "ontario"}
                    and fields.get("city", "").casefold() == "brampton"
                    and ONTARIO_PLANT_POSTAL.fullmatch(fields.get("postal_code", ""))
                ):
                    fields["country"] = "CA"
                    derived["country"] = "brampton_city_province_postal_and_source-v1"
                else:
                    errors.append("missing_required:country")
            elif CANADIAN_POSTAL.search(fields.get("address", "")):
                fields["country"] = "CA"
                derived["country"] = "canadian_postal_and_source_coverage-v1"
            else:
                errors.append("missing_required:country")
        if plant_country:
            if fields.get("region", "").casefold() in {
                "on",
                "ontario",
            } and ONTARIO_PLANT_POSTAL.fullmatch(fields.get("postal_code", "")):
                fields["country"] = "CA"
                derived["country"] = "ontario_plant_province_postal_and_source-v1"
                assertions["registry_kind"] = "ontario_licensed_meat_plant"
            else:
                errors.append("missing_required:country")
        if (
            fields.get("country")
            and recipe.source_countries
            and fields["country"] not in recipe.source_countries
        ):
            errors.append("country_outside_source_coverage")
        if fields.get("external_id") in repeated:
            errors.append(duplicate_reason)
        rows.append(
            RowDisposition(
                ordinal=row.ordinal,
                decoded_row_hash=row.decoded_row_hash,
                status="quarantined" if errors else "staged",
                reasons=sorted(errors),
                fields={} if errors else fields,
                missing_fields=sorted(missing),
                derived_fields={} if errors else derived,
                source_assertions={} if errors else assertions,
            )
        )
    return rows


def refresh_mapping(
    preview: Preview, previous: MappingRecipe, *, source_countries: list[str] | None = None
) -> MappingProposal:
    """Optional additions can get a new recipe; bound type/alias changes defer."""
    proposal = propose_mapping(
        preview,
        source_countries=previous.source_countries
        if source_countries is None
        else source_countries,
        evaluated_on=previous.source_row_gate.evaluated_on
        if isinstance(previous.source_row_gate, LicenceRowGate)
        else None,
    )
    if proposal.recipe is None:
        return proposal
    fresh = {b.target_field: b for b in proposal.recipe.bindings}
    for binding in previous.bindings:
        if fresh.get(binding.target_field) != binding:
            return MappingProposal(
                status="mapping_pending",
                reasons=["mapped_column_changed:" + binding.target_field],
                recipe=None,
                request=proposal.request,
            )
    return proposal
