import hashlib
import io
import json

import pytest

from bizdar.discovery.preview import MAX_ROWS, PreviewError, parse_preview, preview_artifact
from bizdar.platform.artifacts import Artifact, ArtifactStore


def test_complete_document_sampling_is_stable_and_includes_later_rows():
    data = json.dumps(
        [{"business_name": f"Synthetic firm {i}", "id": i} for i in range(1000)]
    ).encode()
    first = parse_preview(data, fmt="json", sample_size=20)
    assert first == parse_preview(data, fmt="json", sample_size=20)
    assert first.rows_scanned == 1000
    assert len(first.sample) == 20
    assert any(row.ordinal > 800 for row in first.sample)
    assert [row.ordinal for row in first.sample] == sorted(row.ordinal for row in first.sample)
    assert first.artifact_sha256 == hashlib.sha256(data).hexdigest()
    changed_rows = json.dumps([{"business_name": "Another firm", "id": 9}]).encode()
    assert parse_preview(changed_rows, fmt="json").schema_hash == first.schema_hash
    changed_schema = parse_preview(b'[{"business_name":"Another firm","id":"9"}]', fmt="json")
    assert changed_schema.schema_hash != first.schema_hash


@pytest.mark.parametrize(
    ("fmt", "data", "expected"),
    [
        ("csv", b'\xef\xbb\xbfname,id\r\n"Synthetic, Ltd",0009\r\n', "Synthetic, Ltd"),
        ("jsonl", b'{"name":"Synthetic Ltd","id":9007199254740993}\n', "Synthetic Ltd"),
        (
            "json",
            b'[{"name":"Synthetic Ltd"},{"name":"Synthetic Two","optional":null}]',
            "Synthetic Ltd",
        ),
    ],
)
def test_formats_preserve_values_and_missingness(fmt, data, expected):
    preview = parse_preview(data, fmt=fmt)
    assert preview.sample[0].values["name"] == expected
    if fmt == "jsonl":
        assert preview.sample[0].values["id"] == 9007199254740993
    if fmt == "csv":
        assert preview.sample[0].values["id"] == "0009"


def test_geojson_projects_only_valid_point_geometry():
    feature = {
        "type": "Feature",
        "properties": {"name": "Synthetic firm"},
        "geometry": {"type": "Point", "coordinates": [85.3, 27.7]},
    }
    preview = parse_preview(
        json.dumps({"type": "FeatureCollection", "features": [feature]}).encode(), fmt="geojson"
    )
    assert preview.sample[0].values["longitude"] == 85.3
    assert preview.sample[0].values["latitude"] == 27.7
    feature["properties"]["Latitude"] = 20
    with pytest.raises(PreviewError, match="conflicting"):
        parse_preview(
            json.dumps({"type": "FeatureCollection", "features": [feature]}).encode(), fmt="geojson"
        )


@pytest.mark.parametrize(
    ("fmt", "data", "reason"),
    [
        ("csv", b"name,name\na,b\n", "ambiguous_column"),
        ("csv", b"Name, name \na,b\n", "ambiguous_column"),
        ("csv", b"name,id\na,b,c\n", "ragged_csv"),
        ("csv", b'name,id\n"unterminated', "malformed"),
        ("csv", b"name\n" + b"a" * 4097, "oversized_cell"),
        ("csv", b"name\n\xff", "encoding"),
        ("json", b'[{"name":"a","name":"b"}]', "duplicate_json"),
        ("json", b'[{"name":"a","x":NaN}]', "nonfinite"),
        ("json", b'[{"name":"a","x":1e999}]', "oversized_cell"),
        ("json", b'[{"name":"a","x":{}}]', "nested"),
        ("json", b'{"results":[]}', "not_row_array"),
        ("json", b'[{"name":"a"}] {}', "malformed"),
        ("json", b"[" * 40 + b"0" + b"]" * 40, "depth_limit"),
        ("json", b"[]", "no_rows"),
        ("json", b"[0]", "not_object"),
        ("csv", b"PK\x03\x04archive", "archive"),
        ("json", json.dumps([{"id": i} for i in range(MAX_ROWS + 1)]).encode(), "row_limit"),
    ],
)
def test_malformed_documents_never_yield_partial_preview(fmt, data, reason):
    with pytest.raises(PreviewError, match=reason):
        parse_preview(data, fmt=fmt)


def test_artifact_preview_rechecks_bytes_and_declared_size(tmp_path):
    with ArtifactStore(tmp_path / "artifacts") as store:
        artifact = store.put(io.BytesIO(b"name,id\nSynthetic,001\n"), max_bytes=1000)
        assert preview_artifact(store, artifact, fmt="csv").rows_scanned == 1
        with pytest.raises(PreviewError, match="byte_count_mismatch"):
            preview_artifact(store, Artifact(artifact.sha256, artifact.byte_count + 1), fmt="csv")


def test_legacy_encoding_requires_explicit_provider_policy_and_preserves_utf8_first():
    cp1252 = "business_name,business_id\nSynthetic Café,001\n".encode("cp1252")
    with pytest.raises(PreviewError, match="encoding"):
        parse_preview(cp1252, fmt="csv")
    decoded = parse_preview(cp1252, fmt="csv", legacy_encoding="cp1252")
    assert decoded.text_encoding == "cp1252"
    assert decoded.sample[0].values["business_name"] == "Synthetic Café"
    utf8 = "business_name,business_id\nSynthetic Café,001\n".encode()
    decoded = parse_preview(utf8, fmt="csv", legacy_encoding="cp1252")
    assert decoded.text_encoding == "utf-8-sig"
    assert decoded.sample[0].values["business_name"] == "Synthetic Café"
