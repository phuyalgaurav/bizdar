"""Synthetic acquisition capture shared by unit and PostgreSQL acceptance tests."""

import hashlib
import io
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import uuid4

import pytest

from bizdar.discovery.preview import canonical
from bizdar.platform import artifacts
from bizdar.platform.artifacts import ArtifactStore
from bizdar.platform.resources import StoragePolicy

pytest_plugins = ["tests.support.intelligence"]

NOW = datetime(2026, 10, 20, 12, tzinfo=UTC)


@pytest.fixture
def captured_preview(tmp_path):
    with ArtifactStore(tmp_path / "artifacts") as store:
        policy = {
            "version": "source-preview-policy-v1",
            "rules": [
                {
                    "id": "synthetic-rule",
                    "catalog_origin": "https://catalog.example.com",
                    "publisher": "Synthetic publisher",
                    "license_ids": ["synthetic-reviewed-license"],
                    "distribution_origins": ["https://files.example.com"],
                    "policy_evidence_url": "https://catalog.example.com/terms",
                    "valid_until": (NOW + timedelta(days=1)).isoformat(),
                    "attribution_notice": "Synthetic source fixture",
                }
            ],
        }
        policy_bytes = canonical(policy)
        distribution_url = "https://files.example.com/establishments.csv"
        metadata = {
            "success": True,
            "result": {
                "count": 1,
                "results": [
                    {
                        "id": "source-one",
                        "title": "Business establishments",
                        "state": "active",
                        "organization": {"title": "Synthetic publisher"},
                        "license_id": "synthetic-reviewed-license",
                        "resources": [{"url": distribution_url}],
                    }
                ],
            },
        }
        meta = store.put(io.BytesIO(canonical(metadata)), max_bytes=8 << 20)
        artifact = store.put(
            io.BytesIO(
                b"business_name,business_id,country_code,website\n"
                b"Synthetic Cafe,001,CA,https://cafe.example.com/\n"
                b"Synthetic Shop,002,CA,\n"
            ),
            max_bytes=8 << 20,
        )
        rule_id = "source-preview-policy-v1:synthetic-rule"
        ref = "urn:sha256:" + meta.sha256 + "#dataset=source-one"
        mission = str(uuid4())
        candidate = {
            "schema_version": "1.0",
            "candidate_id": str(uuid4()),
            "mission_id": mission,
            "publisher": "Synthetic publisher",
            "title": "Business establishments",
            "catalog_url": "https://catalog.example.com/api/3/action/package_search?rows=1&start=0",
            "landing_url": "https://catalog.example.com/dataset/source-one",
            "distribution_url": distribution_url,
            "countries": ["CA"],
            "granularity": "unknown",
            "discovered_at": (NOW - timedelta(hours=1)).isoformat(),
            "metadata_hash": meta.sha256,
            "policy_status": "allowed",
            "policy_rule": rule_id,
            "license_evidence_ref": ref,
            "extensions": {
                "acquisition.dataset_id": "source-one",
                "acquisition.family": "ckan",
                "acquisition.declared_license": "synthetic-reviewed-license",
                "acquisition.metadata_url": "https://catalog.example.com/api/3/action/package_search?rows=1&start=0",
            },
        }
        capture = {
            "requested_url": distribution_url,
            "source_url": distribution_url,
            "captured_at": (NOW - timedelta(minutes=10)).isoformat(),
            "mime_type": "text/csv",
            "artifact": {"sha256": artifact.sha256, "byte_count": artifact.byte_count},
            "hops": [
                {
                    "url": distribution_url,
                    "status": 200,
                    "reservation_id": str(uuid4()),
                    "body_bytes": artifact.byte_count,
                    "policy_rule": rule_id,
                }
            ],
        }
        run = {
            "version": "distribution-preview-run-v1",
            "catalog_run_sha256": "a" * 64,
            "policy_sha256": hashlib.sha256(policy_bytes).hexdigest(),
            "catalog_parser_version": "catalog-parser-v1",
            "mission_id": mission,
            "evaluated_at": (NOW - timedelta(minutes=20)).isoformat(),
            "stop_reason": "all_candidates_disposed",
            "results": [
                {
                    "admission": {
                        "status": "preview_allowed",
                        "reasons": [],
                        "format": "csv",
                        "candidate": candidate,
                        "approval": {
                            "rule": rule_id,
                            "evidence_ref": ref,
                            "origins": ["https://files.example.com"],
                            "valid_until": policy["rules"][0]["valid_until"],
                            "format": "csv",
                        },
                    },
                    "capture": capture,
                    "status": "captured",
                }
            ],
        }
        yield run, policy_bytes, store


@pytest.fixture
def captured_york_preview(captured_preview):
    """Two synthetic businesses in distinct reviewed survey partitions."""
    import copy
    import json

    from bizdar.discovery.york import FAMILY, ITEM, LICENSE, PUBLISHER, SERVICE, partition_url

    run, _, store = captured_preview
    policy = json.loads(
        (Path(__file__).parents[1] / "config/discovery/source-policy.v1.json").read_bytes()
    )
    policy["rules"] = [r for r in policy["rules"] if r["publisher"] == PUBLISHER]
    policy_bytes = canonical(policy)
    metadata = store.put(
        io.BytesIO(
            canonical(
                {
                    "id": "af0ce4be5afc4864b0c3c1f601ec8fe8",
                    "orgId": "GzvOwaQBbX7KLiuG",
                    "owner": "YorkMunicipalGovt",
                    "title": "Business Directory 2024",
                    "type": "Feature Service",
                    "access": "public",
                    "url": SERVICE.removesuffix("/1/query"),
                    "licenseInfo": 'Refer to "York Region Open Data Licence".',
                }
            )
        ),
        max_bytes=4096,
    )
    template = run["results"][0]
    run.update(
        catalog_parser_version="catalog-parser-v5",
        policy_sha256=hashlib.sha256(policy_bytes).hexdigest(),
        results=[],
    )
    for partition in range(2):
        entry = copy.deepcopy(template)
        candidate = entry["admission"]["candidate"]
        dataset = f"york-business-2024-mod64-{partition}"
        ref = f"urn:sha256:{metadata.sha256}#dataset={dataset}"
        rule = "source-preview-policy-v1:" + policy["rules"][0]["id"]
        candidate.update(
            candidate_id=str(uuid4()),
            publisher=PUBLISHER,
            title="York Region Business Directory 2024",
            catalog_url=ITEM,
            landing_url=ITEM,
            distribution_url=partition_url(partition),
            granularity="business_entities",
            metadata_hash=metadata.sha256,
            policy_rule=rule,
            license_evidence_ref=ref,
            extensions={
                "acquisition.dataset_id": dataset,
                "acquisition.family": FAMILY,
                "acquisition.declared_license": LICENSE,
                "acquisition.metadata_url": ITEM,
            },
        )
        entry["admission"].update(
            format="geojson",
            approval={
                "rule": rule,
                "evidence_ref": ref,
                "origins": ["https://services1.arcgis.com"],
                "valid_until": policy["rules"][0]["valid_until"],
                "format": "geojson",
            },
        )
        body = canonical(
            {
                "type": "FeatureCollection",
                "features": [
                    {
                        "type": "Feature",
                        "geometry": None,
                        "properties": {
                            "BUSINESSID": 64 + partition,
                            "NAME": f"Synthetic Business {partition}",
                            "COUNTRY": "Canada",
                            "PHONE_NO": "202-555-0100",
                            "WEBSITE": "www.synthetic.example",
                            "PROVINCE": "Ontario",
                            "MUNICIPALITY": "Synthetic Town",
                            "POST_CODE": "L4B 1A1",
                        },
                    }
                ],
            }
        )
        artifact = store.put(io.BytesIO(body), max_bytes=4096)
        capture = entry["capture"]
        capture.update(
            requested_url=partition_url(partition),
            source_url=partition_url(partition),
            mime_type="application/geo+json",
            artifact={"sha256": artifact.sha256, "byte_count": artifact.byte_count},
        )
        capture["hops"][0].update(
            url=partition_url(partition), body_bytes=artifact.byte_count, policy_rule=rule
        )
        run["results"].append(entry)
    return run, policy_bytes, store


@pytest.fixture
def captured_rdf_preview(captured_preview):
    """Same marked synthetic source as the JSON fixture, serialized as DCAT RDF."""
    run, policy, store = captured_preview
    body = (
        b'<rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#" '
        b'xmlns:dcat="http://www.w3.org/ns/dcat#" xmlns:dct="http://purl.org/dc/terms/" '
        b'xmlns:foaf="http://xmlns.com/foaf/0.1/">'
        b'<dcat:Dataset rdf:about="/datasets/one"><dct:identifier>source-one</dct:identifier>'
        b"<dct:title>Business establishments</dct:title>"
        b'<dct:publisher rdf:nodeID="publisher"/>'
        b"<dct:license>synthetic-reviewed-license</dct:license>"
        b'<dcat:distribution rdf:resource="/distributions/csv"/></dcat:Dataset>'
        b'<dcat:Distribution rdf:about="/distributions/csv">'
        b'<dcat:downloadURL rdf:resource="https://files.example.com/establishments.csv"/>'
        b'</dcat:Distribution><foaf:Agent rdf:nodeID="publisher">'
        b"<foaf:name>Synthetic publisher</foaf:name></foaf:Agent></rdf:RDF>"
    )
    metadata = store.put(io.BytesIO(body), max_bytes=8 << 20)
    entry = run["results"][0]
    candidate = entry["admission"]["candidate"]
    candidate["metadata_hash"] = metadata.sha256
    candidate["extensions"]["acquisition.family"] = "dcat-rdf"
    ref = f"urn:sha256:{metadata.sha256}#dataset=source-one"
    candidate["license_evidence_ref"] = entry["admission"]["approval"]["evidence_ref"] = ref
    distribution = store.put(
        io.BytesIO(
            b"business_name,business_id,country_code,address,website\n"
            b"Synthetic Cafe,001,CA,1 Example Road,https://cafe.example.com/\n"
            b"Synthetic Shop,002,CA,2 Example Road,\n"
        ),
        max_bytes=8 << 20,
    )
    entry["capture"]["artifact"] = {
        "sha256": distribution.sha256,
        "byte_count": distribution.byte_count,
    }
    entry["capture"]["hops"][0]["body_bytes"] = distribution.byte_count
    run["catalog_parser_version"] = "catalog-parser-v3"
    return run, policy, store


@pytest.fixture(autouse=True)
def bounded_fixture_storage_policy(monkeypatch):
    # Keep domain/unit fixtures usable on a development disk below the production
    # floor. Pressure tests pass the real policy explicitly. This changes only
    # this pytest process; production/CLI defaults and child processes retain it.
    monkeypatch.setattr(artifacts, "DEFAULT_STORAGE_POLICY", StoragePolicy(0, 0))


@pytest.fixture
def captured_brampton_preview(captured_york_preview):
    """Synthetic public census snapshots; these are never lead labels."""
    import json

    from bizdar.discovery.brampton import (
        FAMILY,
        ITEM,
        LICENSE,
        PUBLISHER,
        SERVICE,
        TITLE,
        partition_url,
    )

    run, _, store = captured_york_preview
    policy = json.loads(
        (Path(__file__).parents[1] / "config/discovery/source-policy.v1.json").read_bytes()
    )
    policy["rules"] = [r for r in policy["rules"] if r["publisher"] == PUBLISHER]
    policy_bytes = canonical(policy)
    metadata = store.put(
        io.BytesIO(
            canonical(
                {
                    "id": "3cd59a895f404612b57e4c84fc8931be",
                    "orgId": "rl7ACuZkiFsmDA2g",
                    "owner": "BramptonMaps",
                    "title": TITLE,
                    "type": "Feature Service",
                    "access": "public",
                    "url": SERVICE.removesuffix("/query"),
                    "licenseInfo": LICENSE,
                }
            )
        ),
        max_bytes=4096,
    )
    run["policy_sha256"] = hashlib.sha256(policy_bytes).hexdigest()
    for i, entry in enumerate(run["results"]):
        dataset = f"brampton-business-guid16-{i}"
        ref = f"urn:sha256:{metadata.sha256}#dataset={dataset}"
        rule = "source-preview-policy-v1:" + policy["rules"][0]["id"]
        entry["admission"]["candidate"].update(
            publisher=PUBLISHER,
            title=TITLE,
            catalog_url=ITEM,
            landing_url=ITEM,
            distribution_url=partition_url(i),
            metadata_hash=metadata.sha256,
            policy_rule=rule,
            license_evidence_ref=ref,
            extensions={
                "acquisition.dataset_id": dataset,
                "acquisition.family": FAMILY,
                "acquisition.declared_license": LICENSE,
                "acquisition.metadata_url": ITEM,
            },
        )
        entry["admission"]["approval"].update(
            rule=rule,
            evidence_ref=ref,
            origins=["https://services3.arcgis.com"],
            valid_until=policy["rules"][0]["valid_until"],
        )
        body = canonical(
            {
                "type": "FeatureCollection",
                "features": [
                    {
                        "type": "Feature",
                        "geometry": None,
                        "properties": {
                            "GLOBALID": f"{{{i}0000000-0000-4000-8000-000000000001}}",
                            "COMPANY_NAME": f"Synthetic Business {i}",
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
        )
        artifact = store.put(io.BytesIO(body), max_bytes=4096)
        capture = entry["capture"]
        capture.update(
            requested_url=partition_url(i),
            source_url=partition_url(i),
            artifact={"sha256": artifact.sha256, "byte_count": artifact.byte_count},
        )
        capture["hops"][0].update(
            url=partition_url(i), body_bytes=artifact.byte_count, policy_rule=rule
        )
    return run, policy_bytes, store


@pytest.fixture
def captured_strathcona_preview(captured_york_preview):
    """Synthetic public directory snapshots; these are never lead labels."""
    import json

    from bizdar.discovery.strathcona import (
        FAMILY,
        ITEM,
        LICENSE,
        LICENSE_URL,
        PUBLISHER,
        SERVICE,
        TITLE,
        partition_url,
    )

    run, _, store = captured_york_preview
    policy = json.loads(
        (Path(__file__).parents[1] / "config/discovery/source-policy.v1.json").read_bytes()
    )
    policy["rules"] = [r for r in policy["rules"] if r["publisher"] == PUBLISHER]
    policy_bytes = canonical(policy)
    metadata = store.put(
        io.BytesIO(
            canonical(
                {
                    "id": "1cccda52dbfc4e3080a17bc9b374746c",
                    "orgId": "B7ZrK1Hv4P1dsm9R",
                    "owner": "OpenData_Publisher",
                    "title": TITLE,
                    "type": "Feature Service",
                    "access": "public",
                    "url": SERVICE.removesuffix("/0/query"),
                    "licenseInfo": LICENSE_URL,
                }
            )
        ),
        max_bytes=4096,
    )
    run["policy_sha256"] = hashlib.sha256(policy_bytes).hexdigest()
    for i, entry in enumerate(run["results"]):
        dataset = f"strathcona-business-guid16-{i}"
        ref = f"urn:sha256:{metadata.sha256}#dataset={dataset}"
        rule = "source-preview-policy-v1:" + policy["rules"][0]["id"]
        entry["admission"]["candidate"].update(
            publisher=PUBLISHER,
            title=TITLE,
            catalog_url=ITEM,
            landing_url=ITEM,
            distribution_url=partition_url(i),
            metadata_hash=metadata.sha256,
            policy_rule=rule,
            license_evidence_ref=ref,
            extensions={
                "acquisition.dataset_id": dataset,
                "acquisition.family": FAMILY,
                "acquisition.declared_license": LICENSE,
                "acquisition.metadata_url": ITEM,
            },
        )
        entry["admission"]["approval"].update(
            rule=rule,
            evidence_ref=ref,
            origins=["https://utility.arcgis.com"],
            valid_until=policy["rules"][0]["valid_until"],
        )
        body = canonical(
            {
                "type": "FeatureCollection",
                "features": [
                    {
                        "type": "Feature",
                        "geometry": None,
                        "properties": {
                            "globalid": f"{{{i}0000000-0000-4000-8000-000000000001}}",
                            "name": f"Synthetic Business {i}",
                            "website": "www.synthetic.example",
                            "address": "1 Synthetic Road",
                            "phone": "202-555-0100",
                            "lat": 53.5,
                            "long": -113.3,
                        },
                    }
                ],
            }
        )
        artifact = store.put(io.BytesIO(body), max_bytes=4096)
        capture = entry["capture"]
        capture.update(
            requested_url=partition_url(i),
            source_url=partition_url(i),
            artifact={"sha256": artifact.sha256, "byte_count": artifact.byte_count},
        )
        capture["hops"][0].update(
            url=partition_url(i), body_bytes=artifact.byte_count, policy_rule=rule
        )
    return run, policy_bytes, store
