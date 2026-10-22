"""Static source-HTML measurements, never browser/usability or purchase judgments."""

import importlib.metadata
import platform
import re
import unicodedata
from collections import Counter
from typing import Annotated, Literal

from pydantic import Field, model_validator

from bizdar.contracts.acquisition import EvidenceArtifact
from bizdar.contracts.common import Record

HTML_MIMES = {"text/html", "application/xhtml+xml"}
Count = Annotated[int, Field(ge=0, le=2 * 1024 * 1024, strict=True)]


class HtmlStructure(Record):
    policy_version: Literal["html-structure-v1"] = "html-structure-v1"
    artifact: EvidenceArtifact
    parser_runtime: Annotated[str, Field(min_length=1, max_length=150)]
    first_title_text: Annotated[str, Field(max_length=500)] | None
    title_truncated: bool
    first_html_lang: Annotated[str, Field(max_length=64)] | None
    language_truncated: bool
    source_title_elements: Count
    source_h1_elements: Count
    source_forms: Count
    source_images: Count
    images_without_alt_attribute: Count
    images_with_empty_alt: Count
    source_anchors: Count
    source_password_inputs: Count
    source_scripts: Count
    scripts_with_src_attribute: Count
    source_viewport_meta: Count

    @model_validator(mode="after")
    def consistent_counts(self):
        mime = self.artifact.mime_type.split(";", 1)[0].strip().lower()
        if mime not in HTML_MIMES or self.artifact.byte_count > 2 * 1024 * 1024:
            raise ValueError("HTML structure requires a bounded HTML capture")
        if self.images_without_alt_attribute + self.images_with_empty_alt > self.source_images:
            raise ValueError("image attribute counts exceed image count")
        if self.scripts_with_src_attribute > self.source_scripts:
            raise ValueError("script source count exceeds script count")
        if (self.source_title_elements == 0) != (self.first_title_text is None):
            raise ValueError("title text presence disagrees with title element count")
        if self.title_truncated and (
            self.first_title_text is None or len(self.first_title_text) != 500
        ):
            raise ValueError("invalid title truncation metadata")
        if self.language_truncated and (
            self.first_html_lang is None or len(self.first_html_lang) != 64
        ):
            raise ValueError("invalid language truncation metadata")
        return self


def _measure_soup(artifact: EvidenceArtifact, soup) -> HtmlStructure:
    """Called only after raw size/SHA checks, before the DOM is stripped for text."""
    counts, extra = Counter(), Counter()
    title, language, html_seen = None, None, False
    for element in soup.find_all(True):
        counts[element.name] += 1
        if element.name == "title" and title is None:
            title = unicodedata.normalize(
                "NFC", re.sub(r"\s+", " ", element.get_text(" ", strip=True))
            ).strip()
        elif element.name == "html" and not html_seen:
            html_seen = True
            value = element.get("lang")
            language = value.strip() if isinstance(value, str) else None
        elif element.name == "img":
            if "alt" not in element.attrs:
                extra["missing_alt"] += 1
            elif not str(element.get("alt") or "").strip():
                extra["empty_alt"] += 1
        elif element.name == "input" and str(element.get("type", "")).strip().lower() == "password":
            extra["password"] += 1
        elif element.name == "script" and "src" in element.attrs:
            extra["script_src"] += 1
        elif element.name == "meta" and str(element.get("name", "")).strip().lower() == "viewport":
            extra["viewport"] += 1
    return HtmlStructure(
        artifact=artifact,
        parser_runtime=f"beautifulsoup4:{importlib.metadata.version('beautifulsoup4')};html.parser;python:{platform.python_version()}",
        first_title_text=title[:500] if title is not None else None,
        title_truncated=title is not None and len(title) > 500,
        first_html_lang=language[:64] if language is not None else None,
        language_truncated=language is not None and len(language) > 64,
        source_title_elements=counts["title"],
        source_h1_elements=counts["h1"],
        source_forms=counts["form"],
        source_images=counts["img"],
        images_without_alt_attribute=extra["missing_alt"],
        images_with_empty_alt=extra["empty_alt"],
        source_anchors=counts["a"],
        source_password_inputs=extra["password"],
        source_scripts=counts["script"],
        scripts_with_src_attribute=extra["script_src"],
        source_viewport_meta=extra["viewport"],
    )
