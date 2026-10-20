# Static HTML measurements from saved captures

`extract_capture(business_id, artifact, body)` returns a `CaptureAnalysis` with a normalized `TextDocument` and an optional `HtmlStructure`. The score worker and `analyze` command use this path automatically. It performs the existing raw size/SHA-256 checks, parses each HTML capture once, measures its source structure, then removes executable/inert containers for text extraction. The current v2 text extractor keeps inline sentences together and separates source blocks; saved v1 text remains explicitly replayable as described in [capture provenance](capture-provenance-and-deduplication.md). Source measurements do not depend on which text revision is selected. It never follows a link, loads a script/image, executes JavaScript or submits a form.

## Measured scope

`html-structure-v1` records the original `EvidenceArtifact`, BeautifulSoup/Python/parser versions, the first parsed title text, first `html` element's `lang` attribute, and source-element counts:

- Titles, H1 elements, forms, images, anchors, password inputs, scripts and viewport meta elements.
- Images without an `alt` attribute, images with an empty/whitespace `alt`, and scripts with a `src` attribute.

These are source-HTML observations, including elements inside inert/template containers. A script containing the string `<form>` does not become a parsed form element. Source counts do not establish rendered visibility, browser DOM state, loaded resources, accessibility, form delivery, mobile usability, traffic or conversion. An image may legitimately have an empty alt attribute. A script with `src=""` still has that attribute; the count does not assert a network load.

The parser is Python `html.parser`, matching the existing text-extraction path. XHTML-family MIME is interpreted with that parser as well; XML namespace/conformance behavior and browser equivalence are not certified. Declared `lang` is metadata, not automatic language detection, and does not override the score payload's supported-language gate.

Title text is normalized and bounded to 500 characters; the language attribute is bounded to 64. Truncation is explicit. Missing metadata is null; an existing empty title/lang attribute can be an empty string. Arbitrary input values, form actions, image URLs and script bodies are not copied into structural diagnostics. The original raw capture remains available through its content-addressed artifact.

## Handoff and missingness

`ServiceAssessment.html_structure` is an additive diagnostic field, omitted when unavailable. A present nonempty bundle must cover exactly the HTML captures in the v3 packet manifest, with unique IDs and matching full artifact provenance. Explicit collection cannot silently omit an HTML capture. Plain text/PDF captures have no HTML measurements; their absence must not be converted into zero-valued HTML features.

An actual empty HTML capture can have observed zero counts under this parser. That does not establish a successful HTTP response, a nonexistent website or a business need. The capture record currently provides MIME/bytes/source/time, not authoritative HTTP status, TLS checks or browser execution results. Those measurements still require A's capture/egress path and a versioned handoff.

Structural counts have deterministic bounds and consistency checks. `validate_html_structure(structure, raw_bytes)` reruns extraction after byte/hash checks and compares the full result, including parser runtime. Reproduce in the saved dependency environment; a different runtime is reported as a replay mismatch rather than silently treated as the same measurement.

The worker retains diagnostics even when language/identity/text coverage makes the service assessment unknown, provided processing can complete under current source/suppression gates. An assessment artifact is still subject to C's validated publication and current eligibility checks. Model outages retain the existing durable retry path.

## Relationship to ranking

These diagnostics are deliberately separate from the current model input and service `feature_hash`. Attaching them to the same packet does not change its severity/intent decisions or manufacture a probability. The full assessment artifact changes because it contains more inspectable data. Existing saved assessments remain readable; empty additive fields are omitted during serialization.

Using structural measurements as learned/rule features later requires explicit feature/prompt versions, missingness semantics, held-out ablations and a quality evaluation. Current source counts are not a substitute for rendered checks or actual HTTP/TLS measurements. The [feature contract](../ranking/feature-and-label-contract.md) and [completion checklist](../implementation/three-person-completion-checklist.md) retain those open gates.

Verification covers handcrafted source-count cases, malformed/inert/script content, bounded metadata, absent versus zero measurements, raw tampering, changed parser/runtime or plausible-but-wrong counts, manifest coverage, unchanged model decisions and automatic queue-result replay. A separate actual pinned K2 test assesses a long repetitive synthetic HTML capture after exact text deduplication; this is engineering evidence, not an independent business-quality audit.

## Actual-model queue-to-rank check

The opt-in PostgreSQL case exercises the entire B scoring path with the actual checkpoint: synthetic queued HTML capture → current source/suppression gates → verified extraction and deduplication → real K2 → immutable assessment artifact → validated provisional rank. Enable it explicitly on a machine with the pinned checkpoint already installed:

```sh
BIZDAR_MODEL_DIR=models/k2-type-0.9b \
  BIZDAR_ACCEPTANCE_DIRECTORY=data/acceptance \
  make test-integration
```

Without `BIZDAR_MODEL_DIR`, the actual-model PostgreSQL case is skipped; the ordinary disposable PostgreSQL checks still run. `BIZDAR_ACCEPTANCE_DIRECTORY` is a test-only evidence export, not a product import prerequisite. Its JSON saves the source revision/dirty flag, reproducible synthetic capture recipe/hash, immutable result reference, actual assessment/raw decision and rank snapshot. No database credentials are included.

The [20 October actual-model worker record](../evaluation/reports/score-worker-real-k2-2026-10-20.json) passed on MPS FP32 from a clean source revision. Its raw capture and immutable result hashes, literal citations, HTML diagnostics and rank references were replayed/validated after the database run. The rank is constructed by B; C's domain-table publication is not exercised. This starts from a synthetic queue fixture, so it establishes neither autonomous source discovery nor business-quality/commercial results.
