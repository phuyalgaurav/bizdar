"""Bounded local previews; no network or executable transformations.

Scan the complete bounded document and select rows by deterministic hash priority.
An oversized/malformed document is deferred as a whole, never published as a
complete preview of a leading prefix. Hashes identify decoded rows and their
original ordinals within the checksum-verified source artifact.
"""

import csv
import hashlib
import io
import json
import math
import unicodedata
from dataclasses import dataclass
from typing import Literal

from pydantic import JsonValue

from bizdar.contracts.common import Record, Sha256
from bizdar.discovery.xlsx import WorkbookError, workbook_rows
from bizdar.platform.artifacts import Artifact, ArtifactStore

MAX_BYTES = 8 << 20
MAX_ROWS = 10_000
MAX_COLUMNS = 100
MAX_CELLS = 200_000
MAX_FIELD = 4096
VERSION = "bounded-preview-v2"


class PreviewError(ValueError):
    """The entire document needs deferral/quarantine; no partial preview is valid."""


class Column(Record):
    name: str
    types: list[Literal["null", "boolean", "integer", "number", "string"]]


class SampleRow(Record):
    ordinal: int
    decoded_row_hash: Sha256
    values: dict[str, JsonValue]


class Preview(Record):
    version: Literal["bounded-preview-v2"] = VERSION
    text_encoding: Literal["utf-8-sig", "cp1252", "xlsx-xml"]
    artifact_sha256: Sha256
    byte_count: int
    format: Literal["csv", "json", "jsonl", "geojson", "xlsx"]
    rows_scanned: int
    columns: list[Column]
    schema_hash: Sha256
    sample: list[SampleRow]
    sampling: Literal["hash-priority-over-complete-document-v1"] = (
        "hash-priority-over-complete-document-v1"
    )


def canonical(value) -> bytes:
    return json.dumps(
        value, ensure_ascii=False, allow_nan=False, sort_keys=True, separators=(",", ":")
    ).encode("utf-8")


def digest(value) -> str:
    return hashlib.sha256(canonical(value)).hexdigest()


def normalized_header(value: str) -> str:
    return " ".join(unicodedata.normalize("NFKC", value).strip().casefold().split())


def _names(names: list[str]) -> None:
    if not 1 <= len(names) <= MAX_COLUMNS:
        raise PreviewError("column_count_limit")
    normalized = []
    for name in names:
        if not isinstance(name, str) or len(name) > 200 or not name.strip():
            raise PreviewError("invalid_column_name")
        key = normalized_header(name)
        if any(unicodedata.category(char).startswith("C") for char in name):
            raise PreviewError("control_character_in_column_name")
        normalized.append(key)
    if len(set(normalized)) != len(normalized):
        raise PreviewError("duplicate_or_ambiguous_column_name")


def _type(value: JsonValue) -> str:
    if value is None:
        return "null"
    if type(value) is bool:
        return "boolean"
    if type(value) is int:
        return "integer"
    if type(value) is float and math.isfinite(value):
        return "number"
    if (
        type(value) is str
        and len(value) <= MAX_FIELD
        and "\x00" not in value
        and not any(unicodedata.category(c) == "Cs" for c in value)
    ):
        return "string"
    raise PreviewError("unsupported_nested_or_oversized_cell")


def strict_json(text: str):
    # Bound depth before the JSON decoder allocates nested Python containers.
    depth, quoted, escaped = 0, False, False
    for char in text:
        if quoted:
            if escaped:
                escaped = False
            elif char == "\\":
                escaped = True
            elif char == '"':
                quoted = False
        elif char == '"':
            quoted = True
        elif char in "[{":
            depth += 1
            if depth > 16:
                raise PreviewError("json_depth_limit")
        elif char in "]}":
            depth -= 1

    def pairs(items):
        result = {}
        for key, value in items:
            if key in result:
                raise PreviewError("duplicate_json_key")
            result[key] = value
        return result

    def constant(_):
        raise PreviewError("nonfinite_json_number")

    try:
        return json.loads(text, object_pairs_hook=pairs, parse_constant=constant)
    except (ValueError, RecursionError) as error:
        if isinstance(error, PreviewError):
            raise
        raise PreviewError("malformed_json") from error


def _rows(text: str, fmt: str):
    if fmt == "csv":
        reader = csv.reader(io.StringIO(text, newline=""), strict=True)
        try:
            headers = next(reader)
        except StopIteration as error:
            raise PreviewError("empty_document") from error
        _names(headers)
        for row in reader:
            if len(row) != len(headers):
                raise PreviewError("ragged_csv_row")
            yield dict(zip(headers, row, strict=True))
        return
    if fmt == "jsonl":
        for line in io.StringIO(text):
            if line.strip():
                yield strict_json(line)
        return
    document = strict_json(text)
    if fmt == "json":
        if not isinstance(document, list):
            raise PreviewError("json_document_is_not_row_array")
        yield from document
        return
    if not isinstance(document, dict) or document.get("type") != "FeatureCollection":
        raise PreviewError("geojson_document_is_not_feature_collection")
    for envelope in (document, document.get("properties", {})):
        if isinstance(envelope, dict):
            flag = envelope.get("exceededTransferLimit")
            if flag is not None and flag is not False:
                raise PreviewError("incomplete_geojson_transfer")
    features = document.get("features")
    if not isinstance(features, list):
        raise PreviewError("missing_geojson_features")
    for feature in features:
        if not isinstance(feature, dict) or feature.get("type") != "Feature":
            raise PreviewError("invalid_geojson_feature")
        properties, geometry = feature.get("properties"), feature.get("geometry")
        if not isinstance(properties, dict):
            raise PreviewError("missing_geojson_properties")
        row = dict(properties)
        if geometry is not None:
            if not isinstance(geometry, dict) or geometry.get("type") != "Point":
                raise PreviewError("unsupported_geojson_geometry")
            coordinates = geometry.get("coordinates")
            if (
                not isinstance(coordinates, list)
                or len(coordinates) != 2
                or any(
                    type(n) not in {float, int} or type(n) is float and not math.isfinite(n)
                    for n in coordinates
                )
                or not -180 <= coordinates[0] <= 180
                or not -90 <= coordinates[1] <= 90
                or {normalized_header(k) for k in row} & {"latitude", "longitude"}
            ):
                raise PreviewError("invalid_or_conflicting_geojson_coordinates")
            row.update(longitude=coordinates[0], latitude=coordinates[1])
        yield row


@dataclass(frozen=True)
class _Selected:
    priority: str
    ordinal: int
    values: dict


def _decode_text(data: bytes, legacy_encoding: str | None) -> tuple[str, str]:
    if legacy_encoding not in {None, "cp1252"}:
        raise PreviewError("unsupported_text_encoding")
    try:
        return data.decode("utf-8-sig", errors="strict"), "utf-8-sig"
    except UnicodeDecodeError as error:
        if legacy_encoding is None:
            raise PreviewError("unsupported_text_encoding") from error
    try:
        return data.decode(legacy_encoding, errors="strict"), legacy_encoding
    except UnicodeDecodeError as error:
        raise PreviewError("unsupported_text_encoding") from error


def parse_preview(
    data: bytes, *, fmt: str, sample_size: int = 200, legacy_encoding: str | None = None
) -> Preview:
    if fmt not in {"csv", "json", "jsonl", "geojson", "xlsx"}:
        raise PreviewError("unsupported_format")
    if type(sample_size) is not int or not 1 <= sample_size <= 200:
        raise PreviewError("invalid_sample_size")
    if len(data) > MAX_BYTES:
        raise PreviewError("document_byte_limit")
    if fmt != "xlsx" and data.startswith((b"PK\x03\x04", b"\x1f\x8b", b"PAR1")):
        raise PreviewError("archive_compression_or_parquet_deferred")
    if fmt == "xlsx":
        text, text_encoding = "", "xlsx-xml"
    else:
        text, text_encoding = _decode_text(data, legacy_encoding)
    artifact_hash = hashlib.sha256(data).hexdigest()
    types: dict[str, set[str]] = {}
    present: dict[str, int] = {}
    selected: list[_Selected] = []
    row_count, cells = 0, 0
    try:
        for ordinal, row in enumerate(
            workbook_rows(data) if fmt == "xlsx" else _rows(text, fmt), start=1
        ):
            if ordinal > MAX_ROWS:
                raise PreviewError("document_row_limit")
            if not isinstance(row, dict):
                raise PreviewError("row_is_not_object")
            _names(list(row))
            cells += len(row)
            if cells > MAX_CELLS:
                raise PreviewError("document_cell_limit")
            row_count = ordinal
            for name, value in row.items():
                types.setdefault(name, set()).add(_type(value))
                present[name] = present.get(name, 0) + 1
            _names(list(types))
            priority = digest([VERSION, artifact_hash, ordinal])
            selected.append(_Selected(priority, ordinal, row))
            selected.sort(key=lambda r: (r.priority, r.ordinal))
            del selected[sample_size:]
    except csv.Error as error:
        raise PreviewError("malformed_or_oversized_csv_field") from error
    except WorkbookError as error:
        raise PreviewError("xlsx:" + str(error)) from error
    if not row_count:
        raise PreviewError("no_rows")
    for name, count in present.items():
        if count < row_count:
            types[name].add("null")
    columns = [Column(name=name, types=sorted(values)) for name, values in sorted(types.items())]
    schema_hash = digest(
        [VERSION, fmt, text_encoding, [c.model_dump(mode="json") for c in columns]]
    )
    return Preview(
        artifact_sha256=artifact_hash,
        byte_count=len(data),
        format=fmt,
        text_encoding=text_encoding,
        rows_scanned=row_count,
        columns=columns,
        schema_hash=schema_hash,
        sample=[
            SampleRow(ordinal=r.ordinal, decoded_row_hash=digest(r.values), values=r.values)
            for r in sorted(selected, key=lambda r: r.ordinal)
        ],
    )


def preview_artifact(
    store: ArtifactStore, artifact: Artifact, *, fmt: str, legacy_encoding: str | None = None
) -> Preview:
    data = store.read(artifact.sha256, max_bytes=MAX_BYTES)
    if len(data) != artifact.byte_count:
        raise PreviewError("capture_byte_count_mismatch")
    return parse_preview(data, fmt=fmt, legacy_encoding=legacy_encoding)


def decode_document(
    data: bytes, *, fmt: str, legacy_encoding: str | None = None
) -> tuple[Preview, list[SampleRow]]:
    """Validate the entire bounded document before exposing rows for ingestion.

    The preview remains capped at 200 sampled rows. The returned full row list
    has the same complete-document parser limits and original row ordinals.
    """
    preview = parse_preview(data, fmt=fmt, legacy_encoding=legacy_encoding)
    rows = [
        SampleRow(ordinal=ordinal, decoded_row_hash=digest(row), values=row)
        for ordinal, row in enumerate(
            workbook_rows(data)
            if fmt == "xlsx"
            else _rows(data.decode(preview.text_encoding), fmt),
            start=1,
        )
    ]
    if len(rows) != preview.rows_scanned:
        raise PreviewError("complete_document_row_count_changed")
    return preview, rows
