import hashlib
import io
from datetime import UTC, datetime
from uuid import uuid4

import pytest

from bizdar.contracts.acquisition import EvidenceArtifact
from bizdar.evidence.extract import extract_document
from bizdar.models.k2 import ContextLimitError, ModelBusyError
from bizdar.models.server import create_app

pytest.importorskip("bs4", reason="install the intelligence extra for parsing tests")
pytest.importorskip("fastapi", reason="install the intelligence extra for service tests")


def artifact(body, mime):
    digest = hashlib.sha256(body).hexdigest()
    return EvidenceArtifact(
        artifact_id=uuid4(),
        sha256=digest,
        path=f"sha256/{digest[:2]}/{digest}",
        source_url="https://example.org",
        captured_at=datetime(2026, 10, 20, tzinfo=UTC),
        mime_type=mime,
        byte_count=len(body),
    )


def test_html_strips_executable_content_and_checks_bytes():
    body = (
        b"<html><script>invented urgent need</script><style>hidden</style>"
        b"<h1>Actual business</h1><p>Working site</p></html>"
    )
    source = artifact(body, "text/html")
    result = extract_document(uuid4(), source, body)
    assert "Actual business" in result.text and "Working site" in result.text
    assert "invented" not in result.text and "hidden" not in result.text
    with pytest.raises(ValueError, match="checksum"):
        extract_document(uuid4(), source, body + b"wrong")
    with pytest.raises(ValueError, match="unsupported"):
        extract_document(uuid4(), artifact(b"x", "application/octet-stream"), b"x")


def test_pdf_runs_in_bounded_subprocess_and_rejects_invalid_input():
    pytest.importorskip("pypdf")
    from pypdf import PdfWriter
    from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject

    writer = PdfWriter()
    page = writer.add_blank_page(width=200, height=200)
    font = DictionaryObject(
        {
            NameObject("/Type"): NameObject("/Font"),
            NameObject("/Subtype"): NameObject("/Type1"),
            NameObject("/BaseFont"): NameObject("/Helvetica"),
        }
    )
    page[NameObject("/Resources")] = DictionaryObject(
        {NameObject("/Font"): DictionaryObject({NameObject("/F1"): writer._add_object(font)})}
    )
    stream = DecodedStreamObject()
    stream.set_data(b"BT /F1 12 Tf 10 100 Td (Synthetic business evidence) Tj ET")
    page[NameObject("/Contents")] = writer._add_object(stream)
    target = io.BytesIO()
    writer.write(target)
    body = target.getvalue()
    result = extract_document(uuid4(), artifact(body, "application/pdf"), body)
    assert "Synthetic business evidence" in result.text
    with pytest.raises(ValueError, match="PDF parser"):
        extract_document(uuid4(), artifact(b"%PDF-not-valid", "application/pdf"), b"%PDF-not-valid")


def client(backend):
    from fastapi.testclient import TestClient

    return TestClient(create_app(backend), base_url="http://127.0.0.1:8081")


def request_body():
    return {
        "state": "synthetic",
        "questions": {
            "field": {
                "type": "choice",
                "instructions": "Select",
                "criteria": {"website": "Website", "unknown": "Unknown"},
            }
        },
    }


def test_private_server_bounds_validation_and_real_shape(backend):
    with client(backend) as session:
        health = session.get("/health").json()
        assert health["model_id"] == "IFM/K2-Type-0.9B"
        assert session.post("/v1/systemone", json=request_body()).status_code == 200
        assert (
            session.post(
                "/v1/systemone", json=request_body(), headers={"Origin": "https://evil.invalid"}
            ).status_code
            == 403
        )
        assert (
            session.post(
                "/v1/systemone", json=request_body(), headers={"Host": "evil.invalid"}
            ).status_code
            == 400
        )
        assert session.post("/v1/systemone", content="text").status_code == 415
        assert (
            session.post(
                "/v1/systemone", content="{", headers={"Content-Type": "application/json"}
            ).status_code
            == 400
        )
        assert (
            session.post("/v1/systemone", json={**request_body(), "unknown_field": 1}).status_code
            == 422
        )
        assert (
            session.post(
                "/v1/systemone", content=b"x" * 65537, headers={"Content-Type": "application/json"}
            ).status_code
            == 413
        )
        assert backend.calls == 1


@pytest.mark.parametrize(
    "error,status",
    [
        (ModelBusyError("busy"), 429),
        (ContextLimitError("large"), 413),
        (RuntimeError("broken"), 503),
    ],
)
def test_model_failures_are_explicit_http_errors(error, status):
    class Failed:
        def decide(self, request):
            raise error

    with client(Failed()) as session:
        assert session.post("/v1/systemone", json=request_body()).status_code == status


def test_local_client_rejects_external_origins():
    from bizdar.models.client import LocalDecisionClient

    for origin in [
        "https://external.invalid",
        "http://127.0.0.1:8081/path",
        "http://user:pass@localhost",
        "http://localhost?redirect=bad",
    ]:
        with pytest.raises(ValueError):
            LocalDecisionClient(origin)
