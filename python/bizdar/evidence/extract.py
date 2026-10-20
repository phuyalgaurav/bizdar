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
from bizdar.evidence.packets import TextDocument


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


def extract_document(business_id: UUID, artifact: EvidenceArtifact, body: bytes) -> TextDocument:
    if len(body) != artifact.byte_count or hashlib.sha256(body).hexdigest() != artifact.sha256:
        raise ValueError("capture body checksum/size mismatch")
    mime = artifact.mime_type.split(";", 1)[0].strip().lower()
    limit = 8 * 1024 * 1024 if mime == "application/pdf" else 2 * 1024 * 1024
    if len(body) > limit:
        raise ValueError("capture exceeds parser byte limit")
    truncated = False
    if mime == "application/pdf":
        parsed = _pdf(body)
        text, truncated = parsed["text"], parsed["truncated"]
    elif mime in {"text/html", "application/xhtml+xml"}:
        from bs4 import BeautifulSoup

        soup = BeautifulSoup(body, "html.parser")
        for node in soup(["script", "style", "noscript", "svg", "template"]):
            node.decompose()
        text = soup.get_text("\n", strip=True)
    elif mime == "text/plain":
        text = body.decode("utf-8", errors="strict")
    else:
        raise ValueError("unsupported evidence MIME type")
    text = unicodedata.normalize("NFC", text)
    text = "\n".join(re.sub(r"[\t \r\f\v]+", " ", line).strip() for line in text.splitlines())
    text = re.sub(r"\n{3,}", "\n\n", text).strip()
    if len(text) > 100000:
        text, truncated = text[:100000], True
    return TextDocument(
        business_id=business_id,
        artifact=artifact,
        text=text,
        text_sha256=hashlib.sha256(text.encode()).hexdigest(),
        truncated=truncated,
    )
