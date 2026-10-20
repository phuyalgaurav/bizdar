"""Bounded local HTML/text parsing and isolated PDF parsing; no network access."""

import base64
import hashlib
import json
import re
import subprocess
import sys
import time
import unicodedata
from uuid import UUID

from bizdar.contracts.acquisition import EvidenceArtifact
from bizdar.contracts.common import Record
from bizdar.evidence.html_structure import HTML_MIMES, HtmlStructure, _measure_soup
from bizdar.evidence.packets import EXTRACTOR_VERSION, SUPPORTED_EXTRACTORS, TextDocument


def _html_flow_text(soup) -> str:
    """Keep inline text together and source block boundaries; this is not CSS rendering."""
    from bs4 import Tag

    boundaries = {
        "address",
        "article",
        "aside",
        "blockquote",
        "body",
        "br",
        "caption",
        "dd",
        "details",
        "div",
        "dl",
        "dt",
        "fieldset",
        "figcaption",
        "figure",
        "footer",
        "form",
        "h1",
        "h2",
        "h3",
        "h4",
        "h5",
        "h6",
        "head",
        "header",
        "hgroup",
        "hr",
        "li",
        "main",
        "nav",
        "ol",
        "p",
        "pre",
        "section",
        "summary",
        "table",
        "tbody",
        "td",
        "th",
        "thead",
        "title",
        "tr",
        "ul",
    }
    pieces, stack = [], [(iter(soup.children), False)]
    # Iterator frames avoid Python recursion limits on deeply nested source markup.
    while stack:
        children, boundary = stack[-1]
        node = next(children, None)
        if node is None:
            stack.pop()
            if boundary:
                pieces.append("\n")
        elif type(node) in soup.MAIN_CONTENT_STRING_TYPES:
            pieces.append(re.sub(r"\s+", " ", str(node)))
        elif isinstance(node, Tag):
            boundary = node.name in boundaries
            if boundary:
                pieces.append("\n")
            stack.append((iter(node.children), boundary))
    return "".join(pieces)


def _pdf(body: bytes) -> dict:
    import psutil

    with subprocess.Popen(
        [sys.executable, "-m", "bizdar.evidence.pdf_worker"],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
    ) as process:
        watched, start, first = psutil.Process(process.pid), time.monotonic(), True
        try:
            while True:
                try:
                    if watched.memory_info().rss > 1024**3:
                        raise ValueError("PDF parser exceeded RSS limit")
                except psutil.NoSuchProcess:
                    pass
                if time.monotonic() - start > 10:
                    raise ValueError("PDF parser exceeded wall-clock limit")
                try:
                    output, _ = process.communicate(
                        input=base64.b64encode(body) if first else None,
                        timeout=0.05,
                    )
                    break
                except subprocess.TimeoutExpired:
                    first = False
        except BaseException:
            process.kill()
            process.communicate()
            raise
        if process.returncode or len(output) > 1024 * 1024:
            raise ValueError("isolated PDF parser rejected the document")
        return json.loads(output)


class CaptureAnalysis(Record):
    document: TextDocument
    html_structure: HtmlStructure | None = None


def extract_capture(
    business_id: UUID,
    artifact: EvidenceArtifact,
    body: bytes,
    *,
    extractor_version: str = EXTRACTOR_VERSION,
) -> CaptureAnalysis:
    if extractor_version not in SUPPORTED_EXTRACTORS:
        raise ValueError("unsupported text extractor version")
    artifact = EvidenceArtifact.model_validate(artifact.model_dump(mode="json"))
    if len(body) != artifact.byte_count or hashlib.sha256(body).hexdigest() != artifact.sha256:
        raise ValueError("capture body checksum/size mismatch")
    mime = artifact.mime_type.split(";", 1)[0].strip().lower()
    limit = 8 * 1024 * 1024 if mime == "application/pdf" else 2 * 1024 * 1024
    if len(body) > limit:
        raise ValueError("capture exceeds parser byte limit")
    truncated, structure = False, None
    if mime == "application/pdf":
        parsed = _pdf(body)
        text, truncated = parsed["text"], parsed["truncated"]
    elif mime in HTML_MIMES:
        from bs4 import BeautifulSoup

        soup = BeautifulSoup(body, "html.parser")
        structure = _measure_soup(artifact, soup)
        for node in soup(["script", "style", "noscript", "svg", "template"]):
            node.decompose()
        text = (
            soup.get_text("\n", strip=True)
            if extractor_version == "normalized-text-v1"
            else _html_flow_text(soup)
        )
    elif mime == "text/plain":
        text = body.decode("utf-8", errors="strict")
    else:
        raise ValueError("unsupported evidence MIME type")
    text = unicodedata.normalize("NFC", text)
    text = "\n".join(re.sub(r"[\t \r\f\v]+", " ", line).strip() for line in text.splitlines())
    text = re.sub(r"\n{3,}", "\n\n", text).strip()
    if len(text) > 100000:
        text, truncated = text[:100000], True
    document = TextDocument(
        business_id=business_id,
        artifact=artifact,
        text=text,
        text_sha256=hashlib.sha256(text.encode()).hexdigest(),
        truncated=truncated,
        extractor_version=extractor_version,
    )
    return CaptureAnalysis(document=document, html_structure=structure)


def extract_document(business_id: UUID, artifact: EvidenceArtifact, body: bytes) -> TextDocument:
    """Compatibility text-only view of the same single-parse capture interpretation."""
    return extract_capture(business_id, artifact, body).document


def validate_html_structure(structure: HtmlStructure, body: bytes) -> None:
    """Recompute in the recorded parser environment from size/SHA-checked source bytes."""
    structure = HtmlStructure.model_validate(structure.model_dump(mode="json"))
    reproduced = extract_capture(UUID(int=0), structure.artifact, body).html_structure
    if structure != reproduced:
        raise ValueError("HTML structure differs from replayed source/runtime")
