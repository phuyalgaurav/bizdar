import io
from datetime import UTC, datetime

import pytest

from bizdar.contracts.acquisition import SourceCandidate
from bizdar.discovery.inspect import inspect_run
from bizdar.discovery.preview import canonical
from bizdar.discovery.rdf import Graph

NOW = datetime(2026, 10, 20, 12, tzinfo=UTC)

HEADER = (
    '<rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#" '
    'xmlns:dcat="http://www.w3.org/ns/dcat#" xmlns:dct="http://purl.org/dc/terms/" '
    'xmlns:foaf="http://xmlns.com/foaf/0.1/">'
)
DATASET = (
    '<dcat:Dataset rdf:about="/datasets/one"><dct:identifier>source-one</dct:identifier>'
    '<dct:title>Business establishments</dct:title><dct:publisher rdf:nodeID="publisher"/>'
    "<dct:license>synthetic-reviewed-license</dct:license>{body}</dcat:Dataset>"
    '<foaf:Agent rdf:nodeID="publisher"><foaf:name>Synthetic publisher</foaf:name></foaf:Agent>'
)
DISTRIBUTION = (
    '<dcat:distribution rdf:resource="/distributions/csv"/>'
    '</dcat:Dataset><dcat:Distribution rdf:about="/distributions/csv">'
    '<dcat:downloadURL rdf:resource="https://files.example.com/establishments.csv"/>'
    '</dcat:Distribution><dcat:Dataset rdf:about="/datasets/one">'
)


def document(body, *, raw=False):
    return (HEADER + (body if raw else DATASET.format(body=body)) + "</rdf:RDF>").encode()


def rdf_snapshot(snapshot, body):
    run, policy, store = snapshot
    artifact = store.put(io.BytesIO(body), max_bytes=8 << 20)
    run["catalog_parser_version"] = "catalog-parser-v3"
    entry = run["results"][0]
    c = entry["admission"]["candidate"]
    c["metadata_hash"] = artifact.sha256
    c["extensions"]["acquisition.family"] = "dcat-rdf"
    ref = f"urn:sha256:{artifact.sha256}#dataset=source-one"
    c["license_evidence_ref"] = entry["admission"]["approval"]["evidence_ref"] = ref
    return run, policy, store


def test_rdf_metadata_allows_independently_verified_permitted_preview(captured_preview):
    run, policy, store = rdf_snapshot(captured_preview, document(DISTRIBUTION))
    first = inspect_run(canonical(run), policy, store, now=NOW)
    assert first == inspect_run(canonical(run), policy, store, now=NOW)
    result = first["results"][0]
    assert result["status"] == "preview_validated", result
    assert len(result["records"]) == 2
    assert all(r["identity_state"] == "unresolved" for r in result["records"])


@pytest.mark.parametrize("shape", ["embedded", "parse_type", "description", "abbreviated"])
def test_rdf_metadata_reference_shapes_and_base(captured_preview, shape):
    distributions = {
        "embedded": '<dcat:distribution><dcat:Distribution><dcat:downloadURL rdf:resource="https://files.example.com/establishments.csv"/></dcat:Distribution></dcat:distribution>',
        "parse_type": (
            '<dcat:distribution rdf:parseType="Resource" xml:base="https://files.example.com/">'
            '<dcat:downloadURL rdf:resource="establishments.csv"/></dcat:distribution>'
        ),
        "description": (
            "<dcat:distribution><rdf:Description>"
            '<rdf:type rdf:resource="http://www.w3.org/ns/dcat#Distribution"/>'
            '<dcat:downloadURL rdf:resource="https://files.example.com/establishments.csv"/>'
            "</rdf:Description></dcat:distribution>"
        ),
        "abbreviated": '<dcat:distribution><dcat:Distribution dct:format="CSV"><dcat:downloadURL rdf:resource="https://files.example.com/establishments.csv"/></dcat:Distribution></dcat:distribution>',
    }
    run, policy, store = rdf_snapshot(captured_preview, document(distributions[shape]))
    result = inspect_run(canonical(run), policy, store, now=NOW)["results"][0]
    assert result["status"] == "preview_validated", result


@pytest.mark.parametrize(
    "attack",
    [
        "license",
        "distribution_license",
        "conflicting_license",
        "conflicting_distributions",
        "title",
        "publisher",
        "identifier",
        "access_url",
        "namespace",
        "private_url",
    ],
)
def test_rdf_metadata_cannot_support_tampered_candidate_or_rights(captured_preview, attack):
    body = document(DISTRIBUTION)
    if attack == "license":
        body = body.replace(b"synthetic-reviewed-license", b"restricted-license")
    elif attack == "distribution_license":
        body = body.replace(
            b"</dcat:Distribution>",
            b"<dct:license>restricted-license</dct:license></dcat:Distribution>",
        )
    elif attack == "conflicting_license":
        body = body.replace(
            b"</dct:license>", b"</dct:license><dct:license>restricted-license</dct:license>"
        )
    elif attack == "conflicting_distributions":
        body = body.replace(
            b"</dcat:Dataset>",
            b'<dcat:distribution rdf:parseType="Resource"><dcat:downloadURL rdf:resource="https://files.example.com/establishments.csv"/><dct:license>restricted-license</dct:license></dcat:distribution></dcat:Dataset>',
            1,
        )
    elif attack == "title":
        body = body.replace(b"Business establishments", b"Unrelated registry")
    elif attack == "publisher":
        body = body.replace(b"Synthetic publisher", b"Different publisher")
    elif attack == "identifier":
        body = body.replace(b"source-one", b"source-other")
    elif attack == "access_url":
        body = body.replace(b"dcat:downloadURL", b"dcat:accessURL")
    elif attack == "namespace":
        body = body.replace(b"http://www.w3.org/ns/dcat#", b"https://evil.example/dcat#")
    elif attack == "private_url":
        body = body.replace(
            b"https://files.example.com/establishments.csv", b"http://127.0.0.1/private.csv"
        )
    run, policy, store = rdf_snapshot(captured_preview, body)
    result = inspect_run(canonical(run), policy, store, now=NOW)["results"][0]
    assert result["status"] == "quarantined", result
    assert not result["records"]


@pytest.mark.parametrize(
    "data",
    [
        b'<!DOCTYPE rdf:RDF SYSTEM "http://127.0.0.1/private">' + document(DISTRIBUTION),
        b'<!DOCTYPE rdf:RDF [<!ENTITY secret "expanded">]>' + document(DISTRIBUTION),
        (
            '<?xml version="1.0" encoding="UTF-16"?>'
            '<!DOCTYPE rdf:RDF [<!ENTITY secret "expanded">]>' + document(DISTRIBUTION).decode()
        ).encode("utf-16"),
        document("<dct:title>&unknown;</dct:title>"),
        document('<dcat:distribution rdf:parseType="Collection"/>'),
        document('<dct:title rdf:parseType="Literal"><b>title</b></dct:title>'),
        document('<dcat:distribution rdf:resource="/one" rdf:nodeID="two"/>'),
        document('<dcat:distribution rdf:resource="/one">text</dcat:distribution>'),
        document("<dcat:distribution><dcat:Distribution/><dcat:Distribution/></dcat:distribution>"),
        document('<rdf:Description rdf:about="/one" rdf:nodeID="two"/>', raw=True),
        document('<rdf:Description rdf:nodeID="invalid node"/>', raw=True),
        document('<rdf:Description rdf:about="/one" rdf:about="/two"/>', raw=True),
        document('<dct:title extra="unsupported">title</dct:title>'),
        document("<?instruction unsupported?>"),
        document("<dct:title>" + "a" * 65_537 + "</dct:title>"),
        document("<rdf:Description>" * 33 + "</rdf:Description>" * 33, raw=True),
        document("<rdf:Description/>" * 10_001, raw=True),
        document(
            "<rdf:Description>" + "<dct:title>t</dct:title>" * 30_001 + "</rdf:Description>",
            raw=True,
        ),
        document(DISTRIBUTION) + document(DISTRIBUTION),
        document("<!--comment-->" * 200_001, raw=True),
        document(
            "<rdf:Description "
            + " ".join(f'xmlns:p{i}="https://example.com/p{i}#"' for i in range(101))
            + "/>",
            raw=True,
        ),
    ],
)
def test_rdf_verifier_rejects_malformed_unsupported_and_resource_excess(data):
    with pytest.raises(ValueError):
        Graph(data, "https://catalog.example.com/catalog.rdf")


def test_distribution_license_overrides_dataset_license(captured_preview):
    body = document(DISTRIBUTION).replace(b"synthetic-reviewed-license", b"restricted-license")
    body = body.replace(
        b"</dcat:Distribution>",
        b"<dct:license>synthetic-reviewed-license</dct:license></dcat:Distribution>",
    )
    run, policy, store = rdf_snapshot(captured_preview, body)
    result = inspect_run(canonical(run), policy, store, now=NOW)["results"][0]
    assert result["status"] == "preview_validated", result


def test_rdf_rights_do_not_inherit_from_catalog(captured_preview):
    body = document(DISTRIBUTION).replace(
        b"<dct:license>synthetic-reviewed-license</dct:license>", b""
    )
    body = body.replace(
        b"</rdf:RDF>",
        b'<dcat:Catalog rdf:about="/catalog">'
        b"<dct:license>synthetic-reviewed-license</dct:license></dcat:Catalog></rdf:RDF>",
    )
    run, policy, store = rdf_snapshot(captured_preview, body)
    candidate = SourceCandidate.model_validate(run["results"][0]["admission"]["candidate"])
    with pytest.raises(ValueError, match="license_or_distribution"):
        Graph(body, str(candidate.catalog_url)).license_for(candidate)


def test_same_source_id_cannot_hide_conflicting_dataset_descriptions(captured_preview):
    body = document(DISTRIBUTION)
    conflicting = DATASET.format(body=DISTRIBUTION).replace("/datasets/one", "/datasets/two")
    conflicting = conflicting.replace("Business establishments", "Different business inventory")
    body = body.replace(b"</rdf:RDF>", conflicting.encode() + b"</rdf:RDF>")
    run, policy, store = rdf_snapshot(captured_preview, body)
    result = inspect_run(canonical(run), policy, store, now=NOW)["results"][0]
    assert result["status"] == "quarantined"
    assert result["reasons"] == ["preview_validation:metadata_title_mismatch"]
