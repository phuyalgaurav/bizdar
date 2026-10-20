# Person B bug audit and fixes

The 20 October audit reproduced four classes of failure in evidence extraction, replay and job processing. Each fix includes regression coverage and was pushed separately on PR #4. The [verification record](../evaluation/reports/person-b-bugfix-verification-2026-10-20.json) identifies the tested source commit, file hashes, commands and limits.

| Problem and consequence | Corrected behavior | Verification |
|---|---|---|
| Replay accepted a packet claiming complete coverage after a counterstatement or another capture's repeated-span attribution was removed. It also accepted complete claims over truncated text or stale uncited captures. A valid positive quotation could mask incomplete evidence. | Complete replay requires all capture documents, no truncation and every distinct source chunk represented for each capture. Structural validation rejects stale captures in complete manifests before inference/ranking. | Four formerly failing replay cases; existing exact-span, deduplication, deterministic ordering and legacy hash checks remain passing. |
| A non-object `bizdar.intelligence` extension passed the generic JSON type boundary and then raised `AttributeError` in saved-assessment validation. Consumers expecting a validation error could crash. | The semantic boundary checks the namespace is an object before reading its fields and rejects malformed metadata with `ValueError`. | Null, array, string, number and boolean cases. |
| The score worker treated artifact read/write `OSError` as permanent invalid input. Temporary storage failures could discard legitimate leads. | Read/write failures reschedule with backoff; current eligibility is rechecked on retry, and queue attempt limits and lease fencing remain authoritative. Hash/size/schema corruption remains permanent. | PostgreSQL read/write outage-and-recovery cases, persistent full-disk exhaustion at three attempts, and permanent checksum rejection. |
| HTML text extraction split every inline text node into its own observation. `We do <strong>not</strong> want repair.` became three pieces, and exact deduplication could disconnect negation from the claim. | `normalized-text-v2` preserves inline sentence context and source block boundaries. Packets record extractor revisions; old v1 text remains explicitly reproducible without relabeling historical snapshots. | Inline emphasis/link/comment cases, 100 repeated positive paragraphs plus a negative statement, block endings/breaks/table cells, deep nesting, revision mismatch and a pre-change v3 replay/hash fixture. |

## Verification

- `make check`: 219 Python nonintegration tests, Go vet/tests and 27 shared contract fixtures pass; generated schemas unchanged.
- `make check-intelligence`: 169 boundary tests pass. This is a subset of the 219 tests above.
- `make test-model`: seven actual pinned K2 tests pass on existing local weights.
- Explicitly enabling `BIZDAR_MODEL_DIR` for `make test-integration`: 46 tests pass on disposable PostgreSQL 18.3, including an actual K2 queued HTML assessment and provisional rank. The [fresh model record](../evaluation/reports/score-worker-bugfix-k2-2026-10-20.json) was produced from a clean source revision and replayed after execution.
- Package build and lock checks pass. Shared wire schemas, applied migrations, dependencies and Go workers remain unchanged by this audit.

The audit adds 17 nonintegration cases and four PostgreSQL cases. The model and database acceptance fixtures are synthetic; these checks establish code behavior on those inputs. They do not establish independent business-quality accuracy, autonomous acquisition, persisted rank publication, K2/Laya superiority or commercial lift.

## Replay and integration requirements

Consumers must replay raw captures with the extractor revision saved in `packet.text_extractors`; absent entries mean `normalized-text-v1`. A text/hash pair supplied by a caller is not a substitute for checksum-checked raw capture extraction. New scoring refreshes must include `normalized-text-v2` in their recipe/fingerprint so an old completed job is not mistaken for refreshed output. See [capture provenance and replay](../evidence/capture-provenance-and-deduplication.md).

Static HTML interpretation still does not establish rendered visibility, transport measurements, dated-claim truth or independence of copied claims. Long distinct material still requires refinement, and C must perform validated transactional publication and current-context suppression/export checks. The [completion checklist](three-person-completion-checklist.md) remains the acceptance contract for the full three-person build.
