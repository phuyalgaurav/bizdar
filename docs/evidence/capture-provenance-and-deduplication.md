# Capture provenance and exact evidence deduplication

`evidence/packets.py` builds `evidence-packet-v3` from verified captures and normalized `TextDocument` records. Exact repeated quotes occupy one model observation. This recovers context otherwise spent repeating navigation, footer or paragraph text; it does not summarize, classify relevance or remove distinct statements.

## Representation and replay

| Component | Purpose |
|---|---|
| `captures` | Canonical manifest of up to eight original `EvidenceArtifact` records, including raw SHA-256, source URL, MIME, size and capture time |
| `official_url` | Verified business URL when identity is verified; used to recheck first-party flags |
| `observations` | At most eight distinct literal quotes, each with its original capture, normalized-text hash and offsets |
| `repeated_spans` | Up to 56 references linking a canonical observation to one literal occurrence in each other capture containing the same quote |
| `text_extractors` | Per-capture text extractor revision; an absent entry means `normalized-text-v1` for historical replay |

All supplied documents are validated before selection. Captures sort by owned source, newest capture, URL and stable ID. That ordering selects the canonical attribution for duplicated text and preserves deterministic replay when inputs arrive in a different order. Capture manifests and repeat references are also canonicalized.

Repeated occurrences inside the same capture do not create extra originating-source votes. Across captures, the first literal occurrence in each additional capture is retained as a repeat reference. The raw documents preserve all occurrences for later inspection. These references show where text was captured, not that the sources are independent or that a statement is true.

Use `validate_packet_spans(packet, documents)` to compare canonical and repeated citations with normalized source text. It rechecks capture identity, normalized-text hashes and exact substrings. Callers must obtain `documents` through checksum-checked extraction of the saved raw bytes; a caller-supplied text/hash pair alone does not establish truth. A complete packet replay requires every capture document, no parser truncation, and exact coverage of every distinct 400-character line chunk in each capture, including repeated-span attribution across captures. A valid positive quote cannot conceal an omitted counterstatement. Complete packets also reject stale captures, including captures with no cited observation. The packet builder invokes the same span check before returning.

## Coverage and decision boundaries

The default budget remains eight unique observations and 2,400 quote characters. A page repeating one paragraph many times can now fit; a page with too many distinct statements remains incomplete. Exact counterstatements such as “want repair” and “do not want repair” are distinct and remain visible. No fuzzy/semantic deduplication is used.

Stale captures, parser truncation, unprocessed artifacts and omitted distinct content still mark coverage incomplete. Duplication cannot hide those conditions. Existing assessment guards still abstain on incomplete evidence, unresolved identity and unsupported language. Deduplication does not validate event dates, infer urgency or turn a page's HTTP-looking text into an actual transport measurement.

v3 adds manifest/ownership consistency checks, including rejection of future manifest captures, unknown capture references, duplicate canonical quotes, inconsistent normalized-text hashes, invalid repeat references and mismatched capture URL/hash/time. Span replay additionally rejects a changed quote or shifted reference that passes structural length checks.

## Compatibility and handoff

Existing v1/v2 packets remain readable. Absent v3 fields are omitted during serialization so saved legacy packet fingerprints and service feature hashes remain unchanged. A fixed synthetic v2 fixture generated before the v3 implementation tests that compatibility. Unknown packet policy versions and v3 provenance attached to a legacy policy are rejected.

New packets carry policy v3 and therefore produce new feature hashes. A's score-job processing recipe must include that policy/extractor revision when enqueueing refreshes; an already completed old recipe must not be treated as a fresh v3 assessment. The existing score-job wire schema and applied database migrations are unchanged. Normal inputs still arrive automatically from acquisition captures; replay helpers are not a dataset-import step.

New extraction uses `normalized-text-v2`. Inline emphasis, links and comments no longer split a sentence into disconnected observations: `<p>We do <strong>not</strong> want repair.</p>` becomes one negative statement. Source whitespace inside HTML text flows collapses to spaces; source block elements and explicit breaks remain separators so repeated paragraphs can still deduplicate. The traversal is iterative to handle deeply nested inline markup. This remains static source interpretation; CSS, visibility, JavaScript and rendered layout are not measured.

The additive `text_extractors` map is omitted from old packets, preserving their hashes. New observation IDs include each document's actual extractor revision, and replay rejects a revision mismatch even when text bytes happen to be identical. To replay a saved capture, pass `extractor_version=packet.text_extractors.get(artifact.artifact_id, "normalized-text-v1")` to `extract_capture`, then validate its document against the packet. The explicit v1 path retains the old split behavior solely for historical reproduction. A fixed pre-change v3 HTML fixture verifies old text, spans, packet fingerprint and service feature hash; the earlier v2 fixture remains unchanged. Refreshing old results with v2 extraction requires a new scoring recipe/fingerprint rather than relabeling the existing snapshot.

This improves bounded evidence coverage and provenance. Claim-specific refinement for genuinely long/distinct material, rendered/browser findings, dated-claim reasoning and independent claim-quality audits remain separate unfinished work.
