"""One-shot parser subprocess with CPU/address-space limits, invoked by extract.py."""

import base64
import io
import json
import resource
import sys


def main():
    resource.setrlimit(resource.RLIMIT_CPU, (5, 5))
    # macOS rejects small RLIMIT_AS values because of its shared virtual mappings.
    # The parent supervises RSS on all platforms; Linux additionally has a hard AS cap.
    if sys.platform == "linux":
        resource.setrlimit(resource.RLIMIT_AS, (1024**3, 1024**3))
    from pypdf import PdfReader

    encoded = sys.stdin.buffer.read(12 * 1024 * 1024 + 1)
    if len(encoded) > 12 * 1024 * 1024:
        raise ValueError("PDF exceeds input limit")
    body = base64.b64decode(encoded, validate=True)
    if len(body) > 8 * 1024 * 1024 or not body.startswith(b"%PDF-"):
        raise ValueError("invalid or oversized PDF")
    reader = PdfReader(io.BytesIO(body), strict=True)
    if reader.is_encrypted:
        raise ValueError("encrypted PDF is unsupported")
    texts, length = [], 0
    truncated = len(reader.pages) > 20
    for page in list(reader.pages)[:20]:
        text = page.extract_text() or ""
        room = 100000 - length
        texts.append(text[:room])
        length += len(texts[-1])
        if len(text) > room or length >= 100000:
            truncated = True
            break
    print(json.dumps({"text": "\n".join(texts), "truncated": truncated}))


if __name__ == "__main__":
    main()
