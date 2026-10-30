# Pipeline benchmarks

Each entry records the checkout actually measured. Results are from a live,
already-populated runtime with warm services and caches, unless stated otherwise.
The 100-second limit covers baseline collection, stage processes, and the final
database snapshot. Preparation, reporting, and restoring background research are
outside that window. No test fixtures or invented prospects enter the live run.

## 2026-10-25 01:39:12 NPT, IFM/K2-Type-0.9B, 500ef7934781bd3dc72d9bf149e36364c219e57a

| Accuracy | Speed | Ranking accuracy |
|---|---|---|
| N/A — no independent labelled holdout; 0 businesses independently judged | 61.459 seconds within a 100-second cap; 0 new businesses/s; 1 completed identity job; 5 audit events | N/A — 0 ranked entries produced and no independent relevance labels |

**Result: incomplete end-to-end pipeline.** Acquisition and identity research
reached their stage time limits. Scoring and ranking had no queued inputs. The
discovery-to-K2-to-ranked-list handoff is not connected in this application
version. This run does not establish model accuracy or ranking quality.

Configured model revision: `0648c43e30d20d85b621e3604c397f8af4d5b1de`.
Benchmark-triggered K2 decisions: **0**. The model was available but not exercised.
Runtime profile: `deep`; checkout was clean at the start. Existing resource
allowances and storage guards were retained.

| Count | Before | After | Net change |
|---|---:|---:|---:|
| Distinct businesses | 1,390 | 1,390 | 0 |
| Source records | 2,648 | 2,648 | 0 |
| Policy-qualified “worth-it” candidates | 0 | 0 | 0 |
| Published ranking runs | 0 | 0 | 0 |
| Ranked entries | 0 | 0 | 0 |
| Model predictions | 0 | 0 | 0 |
| Registered evidence artifacts | 2,683 | 2,686 | +3 |

“Worth-it” here is only the system's current repair-qualification proxy. Actual
commercial worth and independently verified good rankings remain unmeasured.
Zero output is not 0% accuracy. The 1,390 existing businesses are not credited as
new results from this run. Five audit events can include reused retained evidence;
they do not establish five fresh website inspections.

| Stage | Time | Result |
|---|---:|---|
| Acquisition and ingestion | 25.013 s | Interrupted at its 25 s allocation; no new business/source records |
| Identity research | 30.017 s | Interrupted at its 30 s allocation; 1 job succeeded with a verified outcome |
| Customer-path audits | 5.213 s | Completed; 5 audit events, all `no_confirmed_fault` |
| Repair qualification | 0.514 s | Completed; 0 qualified candidates; the former Pump Shop target remained excluded |
| K2 score worker | 0.293 s | No score job available; no inference |
| Rank publication | 0.298 s | No rank-publication input; no published list |

The remaining time covers snapshots and process overhead. The run stopped after
all six stage attempts; it did not idle until 100 seconds. Allocations were
25/30/25/5/3/3 seconds, leaving 9 seconds for snapshots and cleanup. Interrupted
process groups were stopped; uncertain budget reservations were not refunded.
Background research was paused for attribution and restored afterward, with a
fresh matching heartbeat and login startup enabled.

Private raw snapshots, stage logs, and the driver are retained under
`data/benchmarks/2026-10-25-first-100s/`. They remain excluded from Git. See
[evaluation](docs/evaluation.md) for the independent quality requirements.

## 2026-10-25 08:26:51 NPT, IFM/K2-Type-0.9B, 407cbc1d0b395a1ce86c7c1bc84bb267bf460800

| Accuracy | Speed | Ranking accuracy |
|---|---|---|
| N/A — no independent labelled holdout; 0 businesses independently judged | 17.392 s within the 100 s cap; 0 new businesses/s; 2 score jobs completed with retained K2 responses | N/A — 0 ranked entries and no independent relevance labels |

**Result: all five bounded stage attempts completed, including the production
K2-to-rank handoff. Useful yield remains unproven.** A newly acquired business
was not followed through the whole pipeline: acquisition produced no new rows,
identity/audit work reused retained evidence, and one score job remained pending.
The published ranking was empty. This is not a successful lead-quality benchmark.

Configured model revision: `0648c43e30d20d85b621e3604c397f8af4d5b1de`.
Actual K2 requests: **2**; completed score assessments with retained model
responses: **2**, both `unknown`. One completed a pre-existing retry from an
earlier producer recipe; one belonged to the current recipe and entered its
ranking cohort. Neither became a target. No model predictions were inserted
into the relational ranking tables because no assessment was selected.

Runtime: `deep`, clean checkout, warm services and retained captures. Protocol v2
uses smaller durable batches than the first entry; the timings are **not a
like-for-like throughput comparison**. Source/wheel packaging and the new module's
wheel inclusion were verified before timing. Resource policies remained intact.

| Count | Before | After | Net change |
|---|---:|---:|---:|
| Distinct businesses | 1,390 | 1,390 | 0 |
| Source records | 2,648 | 2,648 | 0 |
| Policy-qualified “worth-it” candidates | 0 | 0 | 0 |
| Published ranking runs, including empty runs | 2 | 3 | +1 |
| Ranked entries | 0 | 0 | 0 |
| Relational model predictions | 0 | 0 | 0 |
| Registered evidence artifacts | 3,281 | 3,281 | 0 |

The baseline includes earlier development/debug activity; none of it is credited
to this run. “Worth-it” remains the repair-qualification proxy, with commercial
value unmeasured. An empty ranking is zero ranked businesses, not a good ranking.
The Pump Shop remained excluded from current repair qualification.

| Stage | Time | Result |
|---|---:|---|
| Acquisition and ingestion | 3.232 s | 1 durable catalog checkpoint completed; 0 distribution captures, ingestion jobs, or new businesses; remaining discovery can resume |
| Identity research | 2.260 s | 2 verified outcomes reused retained identities; 0 newly corroborated sites; 97 obsolete queued inputs superseded |
| Customer-path audits | 0.839 s | 2 audit events reused retained HTTP observations; both `no_confirmed_fault` |
| Repair qualification | 0.517 s | 0 qualified candidates |
| K2 scoring and rank publication | 10.375 s | 2 real K2 responses, 1 empty ranking published; 1 score job pending at the final snapshot |

The remaining 0.169 s covers snapshots and orchestration overhead. No phase was
interrupted. Allocations were 35/15/18/3/22 seconds, reserving 7 seconds for
snapshots/cleanup. Audit captures retained their original 24 October timestamps;
their speed does not establish fresh network-audit throughput. No frozen human
labels were available, so accuracy, precision/recall, NDCG@10, and precision@10
remain N/A rather than inferred from policy compliance or model output.

Raw snapshots, logs, and the driver remain private under
`data/benchmarks/2026-10-25-connected-100s/`. The owned background controller was
paused for attribution, then restored and verified running with a fresh heartbeat
and login startup enabled. Its later work is outside these counts.

## 2026-10-25 09:48:56 NPT, IFM/K2-Type-0.9B, 7a687fc3ac4f6189056b72c2a4adb6d6dca05305

| Accuracy | Speed | Ranking accuracy |
|---|---|---|
| N/A — no independent labelled holdout; both returned homepages were separately inspected as a development check | **6.850 s; 2 newly visible website-build leads** from retained real captures; 0 new imported businesses | N/A — 0 model-ranked entries; build leads have a deterministic name ordering |

This was the first nonzero visible lead yield: two corroborated businesses with
explicit placeholder homepages. Captures predated the timer; reviewing them did
not renew their timestamps. Both businesses already existed in the corpus, but
had not appeared as leads. Buying intent and commercial worth remain unknown.

Counts: businesses 1,390→1,390; visible build leads 0→2; confirmed repair prospects
0→0; artifacts 3,469→3,470; ranking runs 25→26, with an empty new run; ranked
entries and predictions stayed at zero. All five stage attempts completed:
acquisition 1.224 s, identity 2.009 s, audit 0.814 s, qualification 0.500 s,
readiness/score/rank 1.752 s. The score stage reviewed 50 current captures and
claimed two score jobs, but both abstained before inference because their
packets exceeded the context coverage limit. **Fresh K2 responses: 0.** This
exposed the score-admission issue fixed in the subsequent commit.

Protocol v3 preserves v2's stage allocations and adds production visible-lead
snapshots. No fixture businesses or hardcoded candidate IDs were inserted.
Private raw report/driver: `data/benchmarks/2026-10-25-useful-leads-100s/`.

## 2026-10-25 09:57:49 NPT, IFM/K2-Type-0.9B, 475531d972f3e83b8eee649a01587f917e36a591

| Accuracy | Speed | Ranking accuracy |
|---|---|---|
| N/A — no independent holdout; current evidence-gap leads retained | **54.255 s; 2 current leads, 0 new distinct leads**; 1 retained K2 response | N/A — 0 model-ranked entries |

The admission fix held oversized evidence before queueing. Acquisition completed
in 30.697 s; identity hit its 15 s cap; audit took 0.729 s, qualification 0.513 s,
and scoring/ranking 6.742 s. Thus this run had incomplete stage coverage.
Businesses stayed at 1,390; source records at 3,277; artifacts at 3,470; visible
leads stayed at 2. Two score jobs completed, including **1 genuine K2 response**.
The new assessment was unknown, with no prediction or ranked entry admitted.
Ranking runs 27→28 added another empty run. One score job remained pending.
Private raw report/driver: `data/benchmarks/2026-10-25-scorable-leads-100s/`.

## 2026-10-25 10:05:56 NPT, IFM/K2-Type-0.9B, 8892dfe0c2eda336b123c4cc135baaf2538d05bc

| Accuracy | Speed | Ranking accuracy |
|---|---|---|
| N/A — independent service-need/lead-quality holdout absent; 2 first-party placeholder problems supported and separately inspected | **13.989 s; 2 current problem-backed leads; 2 fresh K2 responses**; 0 new distinct businesses/leads | N/A — 0 model-ranked entries; alphabetical build-lead order has no commercial ranking meaning |

**Nonzero concrete-problem list, with all five bounded stage attempts completed.**
The stricter website-readiness policy v2 admits short, corroborated placeholder
homepages with no product/service route, form, app control or embedded product.
Hidden navigation, fragment routes and operating alternatives exclude admission.
A missing directory field, failed fetch or inconclusive search never proves that
an existing business has no website or digital presence. Buying intent stays
unknown; these findings establish a website gap, not a sale or supplier request.

| Count | Before | After | Net change |
|---|---:|---:|---:|
| Distinct imported businesses | 1,390 | 1,390 | 0 |
| Source records | 3,277 | 3,277 | 0 |
| Current website-gap leads under policy v2 | 0 | 2 | +2 requalified |
| Previously unseen lead businesses | — | — | **0** |
| Current confirmed repair prospects | 0 | 0 | 0 |
| Registered evidence artifacts | 3,502 | 3,506 | +4 |
| Published ranking runs | 30 | 31 | +1 empty run |
| Ranked entries / predictions | 0 / 0 | 0 / 0 | 0 / 0 |

The two lead businesses were first found in the 09:48 run. Their older-policy
proofs did not pass current-version replay at baseline; the score stage
requalified both against v2. **They are not counted as new discoveries again.**
The timer includes baseline/final production read-model snapshots. Services and
real retained captures were warm. The Pump Shop remained outside the lead list.

| Stage | Time | Result |
|---|---:|---|
| Acquisition / ingestion | 2.267 s | Completed; no new business/source records |
| Identity research | 0.668 s | Completed; 2 unresolved checks; 1 superseded job drained |
| Customer-path audits | 5.758 s | Completed; 2 checks; no repair targets |
| Repair qualification | 0.511 s | Completed; 0 current qualified repair candidates |
| Readiness / score / rank handoff | 4.176 s | 50 readiness assessments; 2 current website gaps; 2 retained K2 responses; empty rank published |

Both fresh K2 assessments were unknown. The seven replayed assessments in the
score-stage report include earlier work; only two were new responses in this
window. One score job remained pending. The automatic model rank still covers
repair assessments; the website-build list uses separate explicit evidence.
This run does not demonstrate a newly imported business completing the full
pipeline, a validated commercial ranking, or general lead-detection accuracy.
Private report/driver: `data/benchmarks/2026-10-25-concrete-gap-100s/`.

## 2026-10-25 10:59:19 NPT, IFM/K2-Type-0.9B, ee42b93b4af64014c75d114728da7cfd5453f14a

| Accuracy | Speed | Ranking accuracy |
|---|---|---|
| N/A — no independent labelled holdout | **48.472 s; 2 current website-gap leads; 0 new distinct leads; 2 fresh K2 responses** | N/A — 0 model-ranked entries |

**Partial run:** the website-audit stage exceeded its 18-second allocation. The
other four stages completed, and the driver attempted every stage within the
100-second cap. This is not a fresh-cohort end-to-end success. Identity research
corroborated two further sites, but neither became a new problem-backed lead.

Counts: businesses 1,390→1,390; source records 3,277→3,277; artifacts 3,705→3,707;
current website-gap leads 2→2; ranking runs 57→58, adding an empty run; ranked
entries and predictions stayed at zero. Acquisition took 5.727 s, identity
7.773 s, audits 18.016 s before interruption, qualification 0.527 s, and
score/rank 15.669 s. The scoring producer held three context-limited candidates
and admitted two scorable ones; both produced retained K2 responses. The stage's
61 replayed assessments include earlier runs; they are not 61 new model calls.
One score job remained pending.

The measured checkout adds daily refresh admission for unchanged businesses and
requires a new capture when placeholder evidence expires. Its next-day behavior
was exercised in real-PostgreSQL regression tests; the live benchmark did not
advance the system clock or artificially expire production evidence. Current
pending retries, shared budgets, original timestamps and earlier job inputs are
preserved. Warm services and retained evidence were used. Raw report/driver:
`data/benchmarks/2026-10-25-continuous-refresh-100s/`.

## 2026-10-25 11:13:31 NPT, IFM/K2-Type-0.9B, 936230196e8eb4a5b1304d28dd1a4065884eac50

| Accuracy | Speed | Ranking accuracy |
|---|---|---|
| N/A — no independent labelled holdout; the two existing homepage problems remain supported | **18.604 s; 2 current website-gap leads; 0 new distinct leads; 2 fresh K2 responses** | N/A — 0 model-ranked entries |

All five bounded stage attempts completed. Acquisition took 2.148 s, identity
6.119 s, audits 0.484 s, qualification 0.429 s, and score/rank 8.867 s. Businesses
and source records did not increase; two evidence artifacts and an empty ranking
run were added. The scoring queue drained. The two new responses in the timer
were unknown website-repair assessments. Four assessments in the stage summary
include two earlier creation assessments; they are not four new responses.

The measured code connects explicit placeholder findings to `website_creation`
instead of assessing every site as repair, and supports both matching measured
problems in fenced research publication. A separate live preflight sent the two
real placeholder captures to K2 as creation cases; both responses were unknown.
The model's confidence threshold was not lowered to manufacture ranked entries.
The visible evidence-gap list and model-ranked list continue to have distinct
meanings. No newly imported cohort completed the full pipeline in this run.

The source-policy correction exposed the current direct Belfast catalog's feed
for real acquisition. Outside the timer, policy-aware replay reached that
advertised CSV URL, but it returned HTTP 404; no Belfast businesses or leads were
credited. Previously captured permitted metadata remains replayable after a
reviewed policy changes. This fixes a coordinator omission, not the dead external
feed. Source licensing was checked against the current primary catalog record.

Warm services and real retained evidence were used. Disposable database
validation ran concurrently, so timing is not an isolated host-performance
measurement. No fixture rows entered the live runtime. Raw snapshots, per-stage
logs, service counts and driver: `data/benchmarks/2026-10-25-build-service-100s/`.

## 2026-10-25 11:50:21 NPT, IFM/K2-Type-0.9B, bafad0824a3a741a610aab1dc6bc1bcbcec456bd

| Accuracy | Speed | Ranking accuracy |
|---|---|---|
| N/A — no frozen independent labels | 22.357 s within 100 s; 0 new businesses/s | N/A — 0 ranked entries and no independent relevance labels |

**All five bounded stage attempts completed. No new useful-lead yield demonstrated.**
Businesses: 1,390 → 1,390. Current leads: 2 → 2, both existing placeholder
homepages. New distinct leads: 0. Missing-website findings: 0. New predictions:
0. One empty ranking was published; it is not a good ranked result.
Reported new K2 calls: 2; completed assessments with retained model responses:
2. Assessment counts do not imply the same number of fresh calls.

| Acquisition | Identity research | HTTP audits | Qualification | K2/rank handoff |
|---|---|---|---|---|
| 0.547 s | 8.709 s | 0.594 s | 0.440 s | 11.498 s |

Clean checkout, warm existing runtime, ordinary resource guards, no concurrent
disposable test suite. Allocations: 35/15/18/3/22 s plus snapshot reserve.
No newly imported cohort was demonstrated through assessment. Retained captures,
query results and prior work may be reused; their original times and charges
remain authoritative. Background research was restored after timing. The Pump
Shop remains excluded. Private raw results: `data/benchmarks/2026-10-25-presence-100s/`.

## 2026-10-25 11:53:44 NPT, IFM/K2-Type-0.9B, e53cdcf14f3a3752a09bffc60ff01d3f3b88ae4b

| Accuracy | Speed | Ranking accuracy |
|---|---|---|
| N/A — no frozen independent labels | 12.339 s within 100 s; 0 new businesses/s | N/A — 0 ranked entries and no independent relevance labels |

**All five bounded stage attempts completed. No new useful-lead yield demonstrated.**
Businesses: 1,390 → 1,390. Current leads: 2 → 2, both existing placeholder
homepages. New distinct leads: 0. Missing-website findings: 0. New predictions:
0. One empty ranking was published; it is not a good ranked result.
Reported new K2 calls: 2; completed assessments with retained model responses:
2. Assessment counts do not imply the same number of fresh calls.

| Acquisition | Identity research | HTTP audits | Qualification | K2/rank handoff |
|---|---|---|---|---|
| 0.580 s | 4.547 s | 0.381 s | 0.425 s | 5.843 s |

Clean checkout, warm existing runtime, ordinary resource guards, no concurrent
disposable test suite. Allocations: 35/15/18/3/22 s plus snapshot reserve.
No newly imported cohort was demonstrated through assessment. Retained captures,
query results and prior work may be reused; their original times and charges
remain authoritative. Background research was restored after timing. The Pump
Shop remains excluded. Private raw results: `data/benchmarks/2026-10-25-presence-v2-100s/`.

## 2026-10-25 11:56:33 NPT, IFM/K2-Type-0.9B, 5f00d37fb9a91af356385b95c198c9e18938f1be

| Accuracy | Speed | Ranking accuracy |
|---|---|---|
| N/A — no frozen independent labels | 21.761 s within 100 s; 0 new businesses/s | N/A — 0 ranked entries and no independent relevance labels |

**Partial run: identity research reached its 15-second stage allocation. No new useful-lead yield demonstrated.**
Businesses: 1,390 → 1,390. Current leads: 2 → 2, both existing placeholder
homepages. New distinct leads: 0. Missing-website findings: 0. New predictions:
0. One empty ranking was published; it is not a good ranked result.
Reported new K2 calls: 1; completed assessments with retained model responses:
2. Assessment counts do not imply the same number of fresh calls.

| Acquisition | Identity research | HTTP audits | Qualification | K2/rank handoff |
|---|---|---|---|---|
| 0.571 s | 15.022 s (interrupted) | 0.363 s | 0.417 s | 4.811 s |

Clean checkout, warm existing runtime, ordinary resource guards, no concurrent
disposable test suite. Allocations: 35/15/18/3/22 s plus snapshot reserve.
No newly imported cohort was demonstrated through assessment. Retained captures,
query results and prior work may be reused; their original times and charges
remain authoritative. Background research was restored after timing. The Pump
Shop remains excluded. Private raw results: `data/benchmarks/2026-10-25-presence-v3-100s/`.

## 2026-10-25 12:55:36 NPT, IFM/K2-Type-0.9B, eb6989937d1525a8607280d9aba1e6d4d3979fe3

| Accuracy | Speed | Ranking accuracy |
|---|---|---|
| Post-run source check: 1/1 new directory finding corroborated; held-out accuracy N/A | 28.954 s within 100 s; 1 new lead from retained evidence | N/A — 0 model-ranked entries; the new directory lead has no model rank |

**All five bounded stage commands completed. One new missing-website lead was
published.** This passes the nonzero new-lead check for this run; ranking quality
and a newly imported cohort remain unproven. One score job was still pending at
the final snapshot.

| Count | Before | After | Net change |
|---|---:|---:|---:|
| Distinct businesses | 1,390 | 1,390 | 0 |
| Current leads | 2 | 3 | +1 |
| Explicit missing-website listings | 0 | 1 | +1 |
| New model predictions | — | — | 0 |
| Ranked entries | 0 | 0 | 0 |
| Registered evidence artifacts | 3820 | 3828 | +8 |

The new lead is **Limlaw Well Drilling Inc.** Its captured iBegin record explicitly
states “Website URL: n/a” and matches the full phone in the Ontario contractor
source. The complete retained counter-search contains matching listing providers
and no possible company site. This is an explicit missing-field finding, with
original capture age and one-day expiry; it does not turn a blank registry field
or failed request into a target. The two existing placeholder leads remain.
The Pump Shop stays excluded.

After timing, the new claim was corroborated against the
[iBegin record](https://www.ibegin.com/directory/ca/ontario/eganville/michael-limlaw-well-drilling-rr-4/),
[YellowPages listing](https://www.yellowpages.ca/bus/Ontario/Eganville/Limlaw-Well-Drilling-Inc./960576.html)
and the retained
[Ontario 2026 contractor file](https://files.ontario.ca/moe_mapping/downloads/2Water/Well_Contractors/Water_Well_Contractors_EN_2026b.csv).
This one-item, post-selection source check is not population accuracy or a frozen
independent holdout. It does not establish purchasing intent.

| Stage | Time | Result |
|---|---:|---|
| Acquisition/ingestion | 0.534 s | Completed; no new business or source-record rows |
| Identity research | 18.049 s | 2 unresolved outcomes; 46 obsolete jobs superseded; 1 retained-query reuse |
| HTTP audits | 0.374 s | Completed; no newly corroborated site cohort |
| Repair qualification | 0.433 s | Completed; no new repair lead |
| K2/rank handoff and retained directory review | 8.932 s | 50 retained unresolved records reviewed; 1 new directory lead; 2 K2 calls, 1 completed assessment with a retained response; 1 pending score job; 1 empty ranking |

Protocol v4 uses 20/40/10/3/22-second allocations plus 5 seconds for snapshots.
The changed allocations and qualification path prevent a like-for-like speed
comparison with prior entries. Runtime: clean checkout, `deep`, warm local
services and retained evidence; no concurrent disposable test suite. The model
revision remains `0648c43e30d20d85b621e3604c397f8af4d5b1de`.

The new qualification replayed an earlier directory capture and metered search.
Its network collection is not credited as fresh work in this run. The directory
lead currently appears in Opportunities without a model assessment/rank because
the automatic model producer requires a first-party website capture. All source,
accounting, suppression and storage gates remain in force. Automatic research
was restored and its heartbeat verified after timing. Raw evidence, the driver
and post-run source check remain private under
`data/benchmarks/2026-10-25-explicit-directory-100s/`.

## 2026-10-25 13:40:24 / 13:42:02 NPT, IFM/K2-Type-0.9B, 09bc8a4236e59b4b48ac01d6189d2f96cab9aec8

| Accuracy | Speed | Ranking accuracy |
|---|---|---|
| N/A — no frozen independent labels; 0 newly judged businesses | Warm v4: **13.472 s**; overlapped v5: **21.171 s**; both within 100 s; **0 new useful leads** | N/A — 0 new ranked entries and no relevance labels |

Both clean-checkout runs completed their bounded stage commands with `--ram-gb 16
--workers 8`. The v4 run used the existing 20/40/10/3/22-second allocations and
two-business stages: two retained-search identity results and two audits. It
retired 11 obsolete recipe jobs. The v5 run used 20 seconds for acquisition and
75 seconds for one production `run_batch`, overlapping a 12-business research
window with eight audits, delivery and scoring. The research and audit pools each
admitted four workers. Eight audits completed; research completed one unresolved
business, deferred three searches and left 11 jobs pending. Ten evidence artifacts
were registered; registration does not establish ten fresh network measurements.

Each run left 1,390 businesses and three current problem-review leads unchanged.
No new model calls, predictions or ranks were produced. Neither run passes the
new-useful-lead yield gate. These are different warm cohorts, with different
amounts of model/cache work from earlier entries; elapsed time alone does not
establish a paired speedup. The first v5 attempt collided with a still-running
background audit because the stop had not completed. It was excluded, retained
privately, and repeated only after the engine's stopped state was confirmed.

Private evidence: `data/benchmarks/2026-10-25-parallel-16gb-100s/`,
`data/benchmarks/2026-10-25-parallel-batch-100s/` (excluded collision), and
`data/benchmarks/2026-10-25-parallel-batch-100s-r2/`.

## 2026-10-25 13:45:46 NPT, IFM/K2-Type-0.9B, 5328bf0b8ad4d220821b9f7e932b4eef43f63b76

| Accuracy | Speed | Ranking accuracy |
|---|---|---|
| N/A — no frozen independent labels | **23.453 s** within 100 s; 3 completed identity results and 8 audits; **0 new useful leads/s** | N/A — 0 new ranked entries and no independent relevance labels |

Clean source; pinned model revision
`0648c43e30d20d85b621e3604c397f8af4d5b1de`; same v5 overlap protocol as above.
The 16 GiB concurrency budget admitted eight I/O workers, divided four/four across
research and audits. Acquisition completed in 1.292 seconds and the overlapping
batch in 21.500 seconds; the remainder covers snapshots/overhead. All bounded
stage commands returned successfully. Research enqueued 12 current-recipe jobs,
completed three (two retained-search hits), deferred two searches and left nine
pending. The queue's actual next deadline was reported. Scoring had no new model
input: **0 K2 calls, 0 new predictions and 0 new ranks**.

| Count | Before | After | Change |
|---|---:|---:|---:|
| Distinct businesses | 1,390 | 1,390 | 0 |
| Source records | 3,906 | 3,906 | 0 |
| Current concrete-problem reviews | 3 | 3 | 0 |
| New distinct useful leads | — | 0 | 0 |
| Registered evidence artifacts | — | — | +5 |
| Ranked entries | 0 | 0 | 0 |

The larger window did not process 12 completed businesses: nine remained pending.
Audits can reuse retained transport evidence. No new imported cohort completed the
full discovery-to-model-to-ranking path. Commercial worth and ranking quality
remain unmeasured, and **new lead yield is still unacceptable**. This run measures
one batch; the new one-second continuation cadence is covered by controller/queue
tests and subsequent engine status, not by pretending a single batch measured an
all-day rate. Shared budgets, cooldowns and exclusion rules were unchanged.

Private evidence: `data/benchmarks/2026-10-25-parallel-continuous-100s/`.

## 2026-10-25 13:57:46 / 14:00:14 NPT, IFM/K2-Type-0.9B, 8f15fed311f91efee82e3795df91db4b384aebe5

| Accuracy | Speed | Ranking accuracy |
|---|---|---|
| N/A — no independent frozen labels; no new lead to judge | Overlapped batch: **42.089 s**, 4 first-time identity checks; controller cycle: **27.549 s**, 3 first-time identity checks; **0 new useful leads** | N/A — 0 new ranked entries and no independent relevance labels |

These clean-source runs test fresh, balanced intake with the 16 GiB budget and
eight-worker cap. Intake prioritizes never-checked businesses ahead of repeated
unresolved work, after expired concrete-gap refreshes. It interleaves declared
websites and phone/search work and accounts for both lanes already waiting in
the bounded queue. The first-time counts compare business IDs against all
pre-baseline identity events; they are identity checks, not K2 assessments or new
business imports.

| Measurement | v5 overlapping batch | v6 actual controller cycle |
|---|---:|---:|
| Distinct businesses in database | 1,390 → 1,390 | 1,390 → 1,390 |
| First-time identity checks | 4 | 3 |
| Verified first-party sites | 2 | 1 |
| Completed website audits | 0 | 1 |
| Registered evidence artifacts added | 10 | 5 |
| Current problem reviews | 3 → 3 | 3 → 3 |
| New distinct useful leads | 0 | 0 |
| New model predictions / ranked entries | 0 / 0 | 0 / 0 |

The v5 run retains the 20-second acquisition / 75-second overlapping-batch
allocations, using 12 research slots and at most eight audits. It superseded 11
obsolete jobs, completed four identity results and left eight pending. Auditing
and scoring ran before the new identities finished, so this one batch does not
prove their downstream handoff.

The v6 protocol runs one actual `daily run --businesses 8 --batches 1 --ram-gb 16
--workers 8` controller cycle with a 95-second process allowance and five seconds
for snapshots. It includes the final audit/scoring pass after research and
returned `batch_limit_reached`, with seven research jobs and one scoring job still
pending. Acquisition may be skipped by the controller when its source state is
current. **Zero new K2 calls were reported and zero completed model assessments
were recorded during either run.** A successful bounded command is not completion
of all queued work. The full newly imported business-to-ranked-output path and
new useful-lead yield remain unproven. Neither run meets acceptance.

The disposable integration suite was running concurrently; available RAM still
admitted the configured worker windows. These different cohorts/protocols are not
a paired latency comparison. Existing budgets, source/identity checks, complete
counter-search requirements and working-website exclusions were preserved.

Private evidence: `data/benchmarks/2026-10-25-fresh-intake-100s/` and
`data/benchmarks/2026-10-25-fresh-controller-100s/`.

## 2026-10-25 14:12:05 NPT, IFM/K2-Type-0.9B, production source 8f15fed311f91efee82e3795df91db4b384aebe5 — continuous observation

| Accuracy | Speed | Ranking accuracy |
|---|---|---|
| N/A — post-discovery source check supports one concrete homepage problem; not a frozen human-labelled holdout | New Lunara Finance review visible **86.573 s after identity enqueue**; model job complete at **126.787 s** | N/A — model decision unknown; no ranked entry |

This is a retrospective latency observation from the automatic running engine,
**outside both timed runs above**. It does not change their zero-new-lead results
or establish a prospective full-pipeline run under 100 seconds. The production
research recipe is unchanged from the tested source commit above.

The engine newly checked LUNARA FINANCE INC. and captured its declared
[homepage](https://lunara.finance/) at 08:27:04.977 UTC. Its identity job was queued
at 08:25:38.613 UTC, and its concrete-problem review was published at
08:27:05.186 UTC. The 1,250-byte page declares “Coming Soon”, offers no links/forms,
and names Lunara Finance Inc. with business details. The retained
[FINTRAC register](https://fintrac-canafe.canada.ca/msb-esm/reg-eng.xlsx), captured
October 24, lists that declared website, registration N300002028, status Registered
and foreign indicator No. A separate bounded HTTP read after discovery returned
200 and the same visible placeholder/name. This supports a homepage-not-launched
review; it does not establish buying intent or independently verified trading.

Current problem reviews increased **3 → 4**. The later score job completed at
08:27:45.400 UTC, retained a real 4.8-second K2 response and returned **unknown**.
Its prediction was not promoted to a ranked entry. Queue and stage waiting account
for much more elapsed time than inference itself; the full model handoff still
exceeds the requested 100 seconds. The next performance work must address that
waiting without turning the unknown model response into invented confidence.

Private proof, job timestamps, original capture checksum and source-check limits:
`data/benchmarks/2026-10-25-fresh-controller-100s/post-run-new-lead.json`.

## 2026-10-25 14:45:29 NPT, IFM/K2-Type-0.9B, 31d0cea7dce61f0f4d380116e63572402069b9dc

| Accuracy | Speed | Ranking accuracy |
|---|---|---|
| N/A — no frozen independent labels | 57.679 s within the 100 s cap; 4 first-time identity checks, 0 new businesses, 0 new useful leads | N/A — 0 new ranked entries and no independent relevance labels |

**Result: fails new useful-lead yield.** The controller used one RAM-aware pool
of up to eight I/O workers, streaming completed research into downstream work.
The live commands completed; a newly acquired cohort did not reach a completed
model assessment or ranking inside this run. The four existing review leads
remained visible and are not counted as new output.

| Stage | Time | Result |
|---|---:|---|
| Acquisition and ingestion | 1.346 s | Completed; 0 new businesses or source records |
| One streamed controller cycle | 55.621 s | 4 identity jobs: 2 verified, 2 unresolved; 8 research jobs pending |
| Snapshots and process overhead | 0.712 s | Final snapshot taken before the deadline |

Businesses stayed at 1,390; source records at 3,906; current concrete-problem
review leads at 4. Registered artifacts increased by 3. The 100 audit events
comprised 98 `no_confirmed_fault`, 1 `inconclusive`, and 1 `confirmed_fault`.
These include retained measurements and do not prove 100 fresh network audits.
The fault alone did not qualify a lead; working alternatives still exclude the
Pump Shop. No new prediction, published ranking run, or ranked entry appeared.

The whole-cycle counters report **1 attempted model call**, 1 claimed score job,
and 4 scoring passes. Independent immutable-result checks found **0 newly
completed score jobs and 0 new retained model responses** by the final snapshot;
one job remained pending. Its later completion is outside this benchmark.
Configured K2 revision: `0648c43e30d20d85b621e3604c397f8af4d5b1de`.

Protocol `warm-live-acquisition-controller-v7` allocated 20/75/5 seconds to
acquisition/controller/snapshots. The clean tested checkout used `--ram-gb 16
--workers 8`, with a measured shared peak of 8 active I/O tasks and one serial
model worker. The RAM value is an admission budget, not an OS memory limit.
Earlier protocols and cohorts differ, so this is not a paired speedup result.
Background research was stopped before baseline collection and restored after
the snapshot. Private driver, logs, snapshots and restoration status are in
`data/benchmarks/2026-10-25-streamed-controller-100s/`.

## 2026-10-25 20:24:03 NPT, IFM/K2-Type-0.9B, dbf32882abc73927f91a4cf6fd20a216d92bcb60

| Accuracy | Speed | Ranking accuracy |
|---|---|---|
| N/A — no frozen independent labels | 40.423 s; 0 new businesses, 0 new useful leads | N/A — 0 new ranked entries and no relevance labels |

**Result: fails useful-lead yield.** Acquisition took 1.144 s; the
24-business controller cycle took 38.475 s. The catalogue
request returned HTTP 429 and downloaded no distributions; import and lead counts
did not change. 1 identity job(s) completed, including
1 first-time checks. Attempted model calls: 0; new completed
score jobs and retained model responses: 0. No predictions or ranks appeared.

Both commands returned within the overall 100-second cap, but that does not
establish successful upstream acquisition or full-cohort completion. Current
review leads stayed at 4 and are not new results. RAM admission: 16 GiB, worker
ceiling: 8. The model revision remains
`0648c43e30d20d85b621e3604c397f8af4d5b1de`.
Private driver, snapshots, logs and engine-restoration result:
`data/benchmarks/2026-10-25-licensed-business-intake-100s/`.

## 2026-10-25 20:31:15 NPT, IFM/K2-Type-0.9B, 55f945769e27b04d7ecc27a3489bef71c0b02544

| Accuracy | Speed | Ranking accuracy |
|---|---|---|
| N/A — no frozen independent labels | 53.606 s; 0 new businesses, 0 new useful leads | N/A — 0 new ranked entries and no relevance labels |

**Result: fails useful-lead yield.** Acquisition took 0.766 s; the
24-business controller cycle took 52.030 s. The catalogue
request returned HTTP 429 and downloaded no distributions; import and lead counts
did not change. 4 identity job(s) completed, including
1 first-time checks. Attempted model calls: 1; new completed
score jobs and retained model responses: 0. No predictions or ranks appeared.

Both commands returned within the overall 100-second cap, but that does not
establish successful upstream acquisition or full-cohort completion. Current
review leads stayed at 4 and are not new results. RAM admission: 16 GiB, worker
ceiling: 8. The model revision remains
`0648c43e30d20d85b621e3604c397f8af4d5b1de`.
Private driver, snapshots, logs and engine-restoration result:
`data/benchmarks/2026-10-25-licensed-business-intake-100s-r2/`.

## 2026-10-25 20:34:42 NPT, IFM/K2-Type-0.9B, 10c6bd2bf90d005c499a84743fc1d3f27add783a

| Accuracy | Speed | Ranking accuracy |
|---|---|---|
| N/A — no frozen independent labels | 41.125 s; 231 new businesses, 0 new useful leads | N/A — 0 new ranked entries and no relevance labels |

**Result: fails useful-lead yield.** Acquisition took 5.506 s; the
24-business controller cycle took 34.838 s. One actual source CSV
was downloaded and fully ingested: 675 rows, 231 new businesses/source records
and 444 quarantined rows. The business total rose from 1,390 to 1,621. Imported
rows retain unresolved identity and do not qualify as leads. Four pre-existing
identity jobs completed; zero new-cohort businesses reached assessment in this
window. No new predictions, rankings or retained model responses appeared.

The plain-text Ontario catalogue query succeeded; metadata named Government and
Consumer Services with licence `OGL-ON-1.0`. The earlier quoted query failed.
The source policy now matches the captured publisher. This run used protocol v9
with one permitted preview instead of v8's three-preview ceiling.

Both commands returned within the overall 100-second cap, but that does not
establish successful upstream acquisition or full-cohort completion. Current
review leads stayed at 4 and are not new results. RAM admission: 16 GiB, worker
ceiling: 8. The model revision remains
`0648c43e30d20d85b621e3604c397f8af4d5b1de`.
Private driver, snapshots, logs and engine-restoration result:
`data/benchmarks/2026-10-25-licensed-business-intake-100s-r3/`.

These runs allocate 30/65/5 seconds to synchronous production catalogue
acquisition, one controller cycle, and snapshots. They differ from earlier
protocols and are not paired speed comparisons. A subsequent local health check
found no listener on K2's configured port; failed calls do not measure inference
latency. Model recovery is outside these recorded windows.

## 2026-10-25 20:45:29 NPT, IFM/K2-Type-0.9B, 8f59cf4562a52f4a3df4bc73dc71161057eb18ed

| Accuracy | Speed | Ranking accuracy |
|---|---|---|
| N/A — no frozen independent labels | 61.959 s; 3 identity jobs, 20 completed K2 assessments, 0 new useful leads | N/A — 10 published empty ranking runs, 0 new ranked entries |

**Result: model processing restored; useful-lead yield still fails.** The pinned
local model was ready at both snapshots. Twenty actual model calls produced
20 newly completed score jobs with 20 retained raw model responses. The ranking
handoff completed ten times, each with an empty list. None of this establishes
model accuracy or good rankings.

Acquisition took 4.856 s; the controller took 56.201 s. It used up to eight
24-business batches with shared 16 GiB/eight-worker I/O admission and serial K2.
This differs from the earlier single-batch protocols. It completed before the
100-second cap with 24 research jobs still pending. Two businesses reached their
first identity assessment; one belongs to the 231-business licence cohort imported
in the preceding run. No newly acquired cohort completed a full pipeline here.

Business count remained 1,621; rechecking the same source created 231 source
records under a new captured release, not 231 new businesses. Current review
leads remained at 4. Registered artifacts rose by 6; no new relational prediction
or ranking entry appeared. The local integration test runner was started near
the beginning, then paused during this live run and resumed afterward; this is
not an isolated or paired throughput measurement. No test fixtures entered the
live database. Native K2 recovery happened before timing.

Protocol `live-model-ready-controller-v10` allocates 10/85/5 seconds to acquisition,
controller and snapshots. Model revision:
`0648c43e30d20d85b621e3604c397f8af4d5b1de`. Driver, snapshots, logs and restoration:
`data/benchmarks/2026-10-25-model-restored-controller-100s/`.

## 2026-10-25 20:54:24 NPT, IFM/K2-Type-0.9B, 51c5c2cc28f11608dace316375794b9b03c3f26a

| Accuracy | Speed | Ranking accuracy |
|---|---|---|
| N/A — no frozen independent labels | 90.995 s; 59 new businesses, 28 first-time identity assessments, 0 new distinct useful leads | N/A — 6 published empty ranking runs, 0 new ranked entries |

**Result: more real inputs reached assessment; useful-lead yield still fails.**
The reviewed source's 81 website values were all bare hostnames. A versioned
binding now turns valid public hostnames into HTTPS candidates while retaining
the original declaration. Older strict-URL bindings keep their replay behavior.
Actual acquisition took 4.931 s, importing 59 additional businesses and 290
source records; business count rose from 1,621 to 1,680. These are not 59 leads.
The 290-row release combines earlier businesses with the newly admissible rows.

The controller completed 29 identity jobs, including 28 first-time checks, before
its 85 s allocation expired. It was stopped at that boundary, so the cycle is
partial. Fourteen score jobs completed with 13 retained actual K2 responses;
one completed assessment did not require a model response. The aggregate command
JSON was unavailable after interruption: total attempted model calls are **N/A**,
not zero. The local model was ready at both snapshots. No new relational prediction
or ranking entry appeared; registered artifacts increased by 47.

Protocol `live-registry-hostname-controller-v11` allows eight 50-business batches,
with 16 GiB/eight-worker shared I/O admission and one serial model worker.
Allocations are 10/85/5 seconds. Batch sizes, source admission and cohorts differ
from previous entries; there is no paired speedup claim. The final snapshot still
showed four current review leads. A later dashboard check showed six, including
two older findings already present in the baseline's historical IDs. Those are
not new discoveries and are excluded from yield. The interrupted process group
was stopped; background research was restored with the same 50-business/eight-batch
configuration after the snapshot. Model revision remains
`0648c43e30d20d85b621e3604c397f8af4d5b1de`.

Private snapshots, driver, logs and original/corrected interruption counters:
`data/benchmarks/2026-10-25-registry-hostnames-100s/`.

## 2026-10-25 21:50:11 NPT, IFM/K2-Type-0.9B, c47f661caaf3ce8841052205526f614a2f5ec850

| Accuracy | Speed | Ranking accuracy |
|---|---|---|
| N/A — no independent human-labelled holdout; the new candidate's literal field and registry match were source-checked | 91.387 s; first new useful review lead at 27.681 s; 1 new distinct website-gap lead | N/A — 4 empty ranking publications, 0 ranked entries |

**Result: passes the primary new-lead bar; model ranking and new-cohort full-cycle
acceptance remain incomplete.** Current review leads increased from 6 to 7. The
new business is Steve Rosenburg Custom Plumbing, licence 6291. Its name and full
phone match the primary registry and the captured iBegin business card. That
card explicitly says `Website URL: n/a`; the complete retained business-specific
counter-search returned directory/social profiles, including N49's third-party
business profile. A Facebook profile is present. This is an owned-website review
lead, not a claim of zero digital presence or willingness to buy.

The two generic gap queries select research candidates from exact registry
name/full-phone matches; snippets never qualify a lead. Three registry records
were suggested. Limlaw was already historical output and is not new yield.
The existing captured-field, identity/source freshness, complete-search and
counterevidence checks still control admission. Presence v3 and directory v1
proofs retain their original replay behavior; new versions recognize scoped
N49 `/biz/` directory profiles. Unknown company hosts still prevent absence claims.

| Stage/result | Measurement |
|---|---|
| Actual catalogue acquisition and source recheck | 5.333 s; 0 new businesses, 290 source records under a new captured release |
| Streamed controller | 85.151 s; interrupted at its allocation |
| Identity processing | 5 completed jobs, including 2 first-time assessments |
| New useful output | 1 new distinct directory-backed website-gap review lead |
| Model processing | 6 completed score jobs, all with retained real K2 responses |
| Ranking | 4 published empty runs; 0 new predictions or ranked entries |
| Evidence | 12 additional registered artifacts |

Business count remained 1,680. K2 was ready at both snapshots, revision
`0648c43e30d20d85b621e3604c397f8af4d5b1de`. The no-website review finding itself
did not reach K2/ranking: the current producer expects a corroborated website.
Other retained businesses exercised those downstream stages. Total attempted
model calls are N/A because the interrupted controller did not emit aggregate
JSON; six retained responses establish completed inference separately.

Protocol `live-gap-first-controller-v12` allocates 10/85/5 seconds to acquisition,
controller and snapshots, using 16 GiB/eight-worker shared I/O and up to eight
50-business batches. Generic discovery reports and business-specific searches
were retained before timing; the new directory HTML capture and qualification
occurred within the window. This is a warm run, with changed intake/policy and
no paired speedup claim. Shared allowances were not reset or enlarged.
The owned process group was stopped at the stage deadline and background research
was restored afterward. The final snapshot was taken within 100 seconds.

An agent source check, frozen before the run, corroborated the contractor against
its current registry row, iBegin field and the 2025–2026 trade directory. This is
a development case review, not independent held-out accuracy, verified trading,
buying intent or a commercial-quality percentage. The Pump Shop remained excluded.
Private inputs, snapshots, logs, new-lead source check and restoration receipt:
`data/benchmarks/2026-10-25-gap-first-100s/`.

## 2026-10-26 02:40:32 NPT, IFM/K2-Type-0.9B, 8bf83c95e460fc8a2ce9c8bc60dcbbda5aa8069f

| Accuracy | Speed | Ranking accuracy |
|---|---|---|
| N/A — no independent held-out labels | 17.821 s for the normal controller; 0 new businesses and 0 new distinct leads | N/A — 0 ranked entries and no independent ordered relevance labels |

**Result: the directory-to-model handoff runs, but the useful-yield and ranking
bars still fail.** The controller completed with `budget_held`; discovery stayed
within the existing acquisition byte allowance. It submitted the two current
explicit directory gaps to the real local K2 service. Inside the timer one job
completed with a retained model response and `unknown` assessment; the other
inference attempt failed and remained pending for its normal retry. Two model
calls were attempted. One empty rank snapshot was published; an empty snapshot
is not a good ranking.

| Count | Before | After | Change |
|---|---:|---:|---:|
| Distinct businesses | 1,680 | 1,680 | 0 |
| Source records | 5,577 | 5,577 | 0 |
| Predictions / ranked entries | 0 / 0 | 0 / 0 | 0 / 0 |
| Completed directory score jobs | 0 | 1 | +1 |
| Newly discovered distinct useful leads | — | — | 0 |

Protocol `live-retained-directory-score-v13`; clean checkout; warm retained
registry/search/directory captures; 16 GiB RAM budget and eight shared I/O workers.
No network allowances or job attempts were reset or enlarged. The timed scope
includes baseline and final SQL snapshots; report analysis is outside it. The
17.821 s run is not a fresh acquisition-to-new-lead benchmark and is not directly
comparable to the earlier 91.387 s discovery run.

After the measured window, the pending job completed on its normal retry and
also returned `unknown`. Neither result establishes buying intent or supports a
model rank under the unchanged confidence gates. The handoff distinguishes a
corroborated registered business (`business_verified`) from an owned website;
official URL/domain remain empty, third-party evidence remains third-party, and
original counter-search proof expiry carries through to ranking.

Validation: 688 unit tests, 341 disposable PostgreSQL integration tests (14
explicit skips), 34 Python/Go contract fixtures, Go tests/vet, documentation checks,
and source/wheel build. Private receipts:
`data/benchmarks/2026-10-26-directory-score-100s/`.

## 2026-10-26 03:07:55 NPT, IFM/K2-Type-0.9B, 58fc61ba9f684101260d4aefb64fde752dc415f1

| Accuracy | Speed | Ranking accuracy |
|---|---|---|
| N/A — no independent held-out labels | 8.702 s; 2 retained identity assessments and 2 real K2 responses; 0 new businesses or distinct leads | N/A — 0 ranked entries and no independent relevance labels |

**Result: faster retained-work execution; useful-yield and ranking bars still
fail.** Protocol `live-gap-query-rotation-v14` ran research followed by the normal
controller, with a clean checkout, warm retained evidence, 16 GiB RAM and eight
I/O workers. This differs from the preceding controller-only protocol and is not
a controlled speed comparison. Research completed in 1.530 s and the controller
in 7.023 s; baseline/final SQL snapshots are included in the total. Both commands
completed, but fresh network discovery remained budget-held.

| Count | Before | After | Change |
|---|---:|---:|---:|
| Distinct businesses | 1,680 | 1,680 | 0 |
| Source records | 5,577 | 5,577 | 0 |
| Predictions / ranked entries | 0 / 0 | 0 / 0 | 0 / 0 |
| Published rank snapshots | 275 | 276 | +1 empty snapshot |
| Current useful review leads | 7 | 7 | 0 |
| New distinct useful leads | — | — | 0 |

Two existing business-specific searches and directory captures were reused;
these are not new leads or fresh acquisition. Both retained model responses were
unknown. The run superseded 42 jobs belonging to an older research recipe and
left 48 current-recipe jobs pending. Superseded jobs are not completed businesses.
All resource-budget rows were unchanged across the window.

The new planner recorded the two cached bootstrap scopes with their original
capture timestamps and expiry. It can continue to registry-derived city/trade
scopes instead of repeating those two scopes forever, while retaining matched
hints when the bounded intake queue is occupied. No city search was dispatched
in this window; live city-search yield remains unverified. Database regressions
exercise rotation, zero-query reuse while intake is full, unchanged-cohort
replay, original expiry, and ordinary-research fallback.

The new partial-index lookup took 0.028 ms for an empty current-cohort history,
versus a 6.875 ms scan over 15,789 audit rows before indexing. These are individual
query measurements, not whole-pipeline throughput or lead-quality measurements.
Validation: 699 unit tests, 58 focused disposable PostgreSQL regressions, 34 shared
Python/Go contract fixtures, Go tests/vet, docs and source/wheel build. Private
receipts: `data/benchmarks/2026-10-26-query-rotation-100s/`.

## 2026-10-26 04:28:03 NPT, IFM/K2-Type-0.9B, 5221f7a9ac47b3ceb7e6e43c292295938abf89e9

| Accuracy | Speed | Ranking accuracy |
|---|---|---|
| N/A — no independent held-out labels | 9.730 s; 0 new businesses or distinct useful leads; 2 retained identity assessments and 2 real K2 responses | N/A — 0 ranked entries and no independent relevance labels |

**Result: the new bounded-search transport is deployed; lead yield and ranking
still fail.** Protocol `live-bounded-search-v15` used clean production main,
16 GiB RAM and eight I/O workers, with the existing warm model and retained
captures. Research took 3.439 s and the normal controller took 6.155 s. Baseline
and final SQL snapshots are included in the total; report serialization is not.
The managed engine was stopped for timing and restored afterward. This is a
retained-work run under an exhausted byte allowance, not a measured fresh-search
speedup or a complete new-business pipeline pass.

| Count | Before | After | Change |
|---|---:|---:|---:|
| Distinct businesses | 1,680 | 1,680 | 0 |
| Source records | 5,577 | 5,577 | 0 |
| Predictions / ranked entries | 0 / 0 | 0 / 0 | 0 / 0 |
| Published rank snapshots | 290 | 291 | +1 empty snapshot |
| New distinct useful leads against historical IDs | — | — | 0 |

Research submitted 50 tasks, with eight peak outstanding futures; only two
retained identity jobs completed and 48 remained pending. Both completed jobs
reused existing business-specific searches and directory captures. These are
historical businesses, not new leads. Two city/trade scopes (Owen Sound and
Bracebridge plumbing) were held without network dispatch; their audit entries
are not completed searches. Two real model responses were retained, both
unknown. There was one admitted model worker. No predictions or nonempty ranks
were published. The post-run authenticated discovery API still showed seven
website-build review candidates, including two explicit directory website gaps,
and zero confirmed repair candidates. PumpShop was absent from prospects.
These review counts are separate from model-supported rankings.

Every resource-budget row was identical before and after. The current window
had 314,672 bytes remaining, below even the new search reservation, and resets
at 2026-10-26 00:00 UTC / 05:45 NPT. No allowance, attempt or expiry was reset,
refunded or enlarged. Thus live provider capture with the new profile and its
actual lead throughput remain unverified in this window.

The deployed image now enforces provider body/header bounds, rejects redirects
and extra engine requests, and exposes a checked profile before query funding.
New two-engine captures reserve 6,815,745 bytes instead of 18,874,368 bytes;
legacy captures retain their original receipts and expiry. This is conservative
accounting, not measured wire bytes. Actual-image tests used networking disabled
and local fixture servers, proving overflow/redirect/retry/subrequest rejection
without external provider calls. They are transport regressions, not business
quality evidence. Validation: 708 unit tests, 348 disposable PostgreSQL tests
with 14 explicit skips, 34 shared contract fixtures, Go tests/vet, docs and
source/wheel build. Production readiness verified the new profile, both enabled
search engines, pinned model availability and 25 migrations without a provider
query. PostgreSQL and Valkey container identities were unchanged on deployment.
Private run receipts: `data/benchmarks/2026-10-26-bounded-search-100s/`;
transport/test/deployment receipts:
`data/acceptance/bounded-search-2026-10-26/`.

## 2026-10-26 10:20:55 NPT, IFM/K2-Type-0.9B, e733407605e017b3365516f05c6dfe5628384ca4

| Accuracy | Speed | Ranking accuracy |
|---|---|---|
| N/A — no independent held-out labels | 74.423 s; 5 completed identity jobs; 0 new businesses or distinct useful leads | N/A — 0 ranked entries and no independent relevance labels |

**Result: the authorized allowance increase is applied, but useful yield and
ranking still fail.** Protocol `live-continuous-allowance-v16` used clean main,
16 GiB RAM and eight I/O workers. Research completed in 9.143 s. The controller
was stopped at its 65 s stage deadline; its graceful exit code was zero, but the
stage is correctly recorded as interrupted. SQL baseline/final snapshots are
inside the total. The managed engine was stopped for timing and restored in a
finally block. The model remained warm. This differs from earlier budget-held
runs and is not a controlled speed comparison.

The operator requested sizing for continuous leads. The operating ceiling changed
from 8 to 64 GiB and from 500 to 5,000 search pages per UTC day. The active window
kept its original ID and timestamps, 753 committed requests, 1,074,487,618 committed
bytes and all kind usage. All 616 reservation rows had identical before/after
fingerprints at application; no spending was refunded. The change was audited
before the benchmark. The total request, HTML/catalog, per-host, response-size
and storage limits were retained.

| Count | Before | After | Change |
|---|---:|---:|---:|
| Distinct businesses | 1,680 | 1,680 | 0 |
| Source records | 6,496 | 6,496 | 0 |
| Predictions / ranked entries | 0 / 0 | 0 / 0 | 0 / 0 |
| Published rank snapshots | 374 | 375 | +1 empty snapshot |
| New distinct useful leads against historical IDs | — | — | 0 |

Five identity jobs completed during the window. Two newly completed score jobs
retained real K2 responses, both unknown; aggregate attempted model calls are N/A
because the interrupted controller did not emit its final counters. One city
scope produced a retained partial search with no matched businesses; three other
scopes were held. Four scope audit entries do not mean four dispatched searches.
The current budget committed another 95 requests and 29,311,886 bytes across
acquisition work, not 95 newly discovered businesses. No new business completed
the full pipeline.

The broader same-day live transport audit found 139 retained v2 search captures,
including 28 DuckDuckGo CAPTCHA reports and 17 Brave rate-limit/suspension reports.
This proves live bounded-profile use, not acceptable result quality. Provider
protection failures are a separate blocker from the former allowance ceiling;
partial responses remain ineligible as website-absence proof. Private receipts:
`data/benchmarks/2026-10-26-continuous-allowance-100s/` and
`data/acceptance/continuous-allowance-2026-10-26/`.

## 2026-10-26 10:31:43 NPT, IFM/K2-Type-0.9B, 1ce7cd4a8e4361991657f4e0106009a8ac0dab01

| Accuracy | Speed | Ranking accuracy |
|---|---|---|
| N/A — no independent held-out labels | 74.246 s; 5 completed identity jobs; 0 new businesses or distinct useful leads | N/A — 0 ranked entries and no independent relevance labels |

**Result: lead yield and ranking still fail.** Protocol
`live-provider-backoff-v17` tested clean main with the 64 GiB/5,000-search operating
allowance, warm K2, 16 GiB RAM and eight I/O workers. Research completed in
9.017 s; the controller was interrupted at its 65 s stage deadline despite its
graceful zero exit status. Baseline/final snapshots are inside the total. The
managed engine was stopped for timing and restored afterward.

Businesses remained 1,680, source records 6,496, predictions zero and ranked
entries zero. Published rank snapshots rose from 375 to 376, an empty snapshot.
Five identity jobs completed. Two score jobs retained real K2 responses, both
unknown, for historical directory cases. Aggregate attempted model calls are
N/A because the interrupted controller did not emit its final counters.

Two fresh v2 searches were retained inside the window, both reporting no
unresponsive engines. The run committed another 16 requests and 16,330,059
conservatively accounted bytes across acquisition. No allowance, attempt or
deadline was reset. The new long provider-protection backoff was not triggered
in this window; its cross-controller, correct-provider and pre-funding behavior
is covered by Go regressions and the race detector. This run therefore does not
claim live long-backoff verification, a concurrency speedup, or a new-business
full-cycle pass. Private receipts:
`data/benchmarks/2026-10-26-provider-backoff-100s/`.

## 2026-10-26 11:08:46 NPT, IFM/K2-Type-0.9B, 3b79b0d22a043687e4dedbc12295d9c626531801

| Accuracy | Speed | Ranking accuracy |
|---|---|---|
| N/A — no independent held-out labels | 67.453 s; 4 completed identity jobs; 0 new businesses or distinct useful leads | N/A — 0 ranked entries and no independent relevance labels |

**Result: website-discovery counterevidence is improved; lead yield and ranking
still fail.** Protocol `live-directory-site-hints-v18` used clean main, the
unchanged 64 GiB/5,000-search allowance, warm pinned K2, 16 GiB RAM and eight I/O
workers. Research completed in 2.256 s; the controller was interrupted at its
65 s stage deadline despite a graceful zero exit status. Baseline/final snapshots
are included. The managed engine was stopped for timing and restored afterward.

Businesses remained 1,680. Source records rose from 6,786 to 7,415 (+629 refreshed
records for existing businesses), while predictions and ranked entries stayed
zero. Published rank snapshots rose from 377 to 378, an empty snapshot. The four
completed identity jobs had no embedded website hints: two reused historical
directory captures and two remained unresolved after exhausted/blocked candidate
captures. No business completed a new-lead full cycle. Two real retained K2
responses were unknown; attempted calls are N/A because the interrupted
controller did not emit its final counters. The window committed four requests
and 181,031 conservatively accounted bytes; no usage or deadline was reset.

Separate read-only analysis found website candidates for 72 businesses in 335
fresh retained initial queries. A post-window live check followed one such
candidate through three ordinary captured pages and verified the registered
phone plus captured ownership declaration. That check made no canonical identity
publication and earns no new-business, lead or timed-window credit. Snippets
alone establish neither identity nor absence. The v5 absence fence also rejects
embedded website links when replaying legacy findings. Validation: 735 unit
tests, Go checks, 34 shared fixtures, 348 disposable PostgreSQL tests with 17
explicit opt-in skips, three final focused SQL regressions, docs and package build.
Private receipts: `data/benchmarks/2026-10-26-site-hints-100s/` and
`data/acceptance/directory-site-links-2026-10-26/`.

## 2026-10-26 11:42:15 NPT — preserved directory discovery URLs

Model: `IFM/K2-Type-0.9B` @ `0648c43e30d20d85b621e3604c397f8af4d5b1de`

Commit: `92cb69517dc9b7759c6b71533d3412cbecc70be4` (clean main)

| Accuracy | Speed | Ranking accuracy |
|---|---|---|
| N/A — no independent held-out labels | 39.357 s; 4 identity jobs; 0 new businesses or distinct useful leads | N/A — 0 ranked businesses and no independent relevance labels |

**Result: lead yield and ranking still fail.** Protocol
`live-directory-handoff-v19` retained the v18 stage/batch limits, warm pinned K2,
16 GiB budget, eight I/O workers and the 64 GiB/5,000-search daily allowance.
Research completed in 4.282 s and the controller in 34.919 s. Both exited normally;
baseline/final snapshots are inside the timer. The managed engine was stopped
for timing and restored afterward, with a fresh running heartbeat.

All four completed jobs carried immutable directory hints. Two previously missed
listings were captured and two historical listings reused. Subsequent read-only
field replay confirmed matching directory website fields reading `Website URL: n/a`;
the two new captures still failed the independent counter-search gate. They are
not qualified leads. Businesses, source records and predictions were unchanged.
Ten published rank snapshots contained zero ranked entries. Twenty real model
calls produced twenty retained responses, all unknown under the unchanged gates.
The window committed five requests and 83,477 conservatively accounted bytes.
No charges, deadlines, history or capture ages were reset. A pre-window read-only
check replayed five existing hints without searches or canonical publication;
this is a warm-cache result and provides no paired concurrency speedup claim.

The post-window API showed seven existing website-build review candidates,
including two directory gaps, zero confirmed repairs, and no Pump Shop target.
These seven are not new-lead yield. Validation: 735 unit tests, Go checks, 34 shared
fixtures, 355 disposable PostgreSQL tests with 17 explicit opt-in skips, docs and
package build. Private receipts: `data/benchmarks/2026-10-26-directory-handoff-100s/`
and `data/acceptance/directory-handoff-2026-10-26/`.

## 2026-10-26 12:04:35 NPT — scoped third-party profiles

Model: `IFM/K2-Type-0.9B` @ `0648c43e30d20d85b621e3604c397f8af4d5b1de`

Commit: `93a224840806311aa109778f9ff94ccb46651d8e` (clean main)

| Accuracy | Speed | Ranking accuracy |
|---|---|---|
| N/A — source corroboration is not held-out accuracy | 47.926 s; 2 new distinct qualified review leads; 0 new businesses | N/A — 0 ranked businesses and no independent relevance labels |

**Result: this window passes the primary nonzero useful-lead bar; model ranking
still fails.** Protocol `live-scoped-profiles-v20` kept the v19 commands and stage
limits, 16 GiB budget, eight I/O workers, warm pinned K2 and 64 GiB/5,000-search
allowance. Research finished in 2.509 s and the controller in 45.264 s. Both exited
normally; baseline/final snapshots are inside the timer. The managed engine was
stopped for deployment/timing and restored afterward. The dashboard was reloaded
and checked after the measured run.

New lead IDs belong to Marleau Well Drilling and Robert Ruth Well Drilling Ltd.
Both received new versioned directory-gap qualifications from captured matching
name/full-phone/country fields reading `Website URL: n/a`, with complete original
business counter-searches under presence v6. The scoped publisher classification
recognizes third-party profiles while embedded company links still block absence.
The two directory captures and search responses predate the timer; qualification
was new within the window. These are existing registered businesses, so this does
not prove a newly discovered business's full acquisition-to-rank cycle.
Historical lead IDs were retained; old leads were not counted again.

Four identity jobs completed, reusing three directory captures and making one
fresh capture for a historical lead. Businesses, source records and predictions
were unchanged. Both new leads reached real K2 assessment, which returned unknown.
All twenty model calls had retained responses, all unknown under the unchanged
gates; ten rank snapshots contained zero entries. The window committed six
requests and 13,681,702 conservatively accounted bytes. No usage, deadline or age
was reset. Post-window API replay showed nine current website-build review leads,
four explicit directory gaps, zero repairs, both new IDs visible, and Pump Shop
excluded. Nine current candidates are not nine new leads.

Independent pre-window source review found association-directory corroboration;
a Robert Ruth directory “Website” link resolved to Facebook. These support
standalone-website review, not zero digital presence or buying intent, and are not
frozen held-out labels. Validation: 777 unit tests, Go checks, 34 shared fixtures,
357 disposable PostgreSQL tests with 17 explicit opt-in skips, docs and package
build. Private receipts: `data/benchmarks/2026-10-26-scoped-profiles-100s/` and
`data/acceptance/profile-classification-2026-10-26/`.

## 2026-10-26 12:38:01 NPT — evidence review priority

Model: `IFM/K2-Type-0.9B` @ `0648c43e30d20d85b621e3604c397f8af4d5b1de`

Commit: `311eff8410fa4189ffeda8d67d2092367a6f0acc` (clean main)

| Accuracy | Speed | Ranking accuracy |
|---|---|---|
| N/A — no independent frozen labels | 38.378 s; 9 current prioritized reviews; 0 new distinct leads or businesses | N/A — evidence priority is a declared rule; 0 K2-ranked entries |

**Result: the qualified review queue has a usable proof-bound order; new-lead
throughput and model ranking still fail this window.** Protocol
`live-review-priority-v21` kept the v20 stage commands, limits, warm K2, 16 GiB/eight
worker setup and 64 GiB/5,000-search allowance. Research took 2.965 s and the
controller 34.399 s; both exited normally. This protocol additionally reads the
live authenticated discovery API in baseline/final snapshots inside the timer.
The owned engine was stopped for deployment/timing and restored with a fresh
heartbeat and login startup enabled. The dashboard was reloaded before timing.

The same nine existing lead IDs were current at baseline and final snapshot.
All nine have separate `evidence_review` positions under
`website-review-priority-v1`, with unique business IDs, original qualification
proof references and expiry. Its SHA-256 manifest replays. Problem indicators,
measured repair breadth, original proof expiry and stable IDs decide the order;
these are research positions, not K2 severity, buyer intent or probability.
No old review was counted as a new lead. Four identity jobs completed. Business
and source-record counts and predictions were unchanged; ten model rank snapshots
contained zero entries. Twenty real K2 calls produced twenty retained responses,
all unknown under unchanged confidence gates. The window committed three requests
and 6,841,385 conservatively accounted bytes. No usage, deadline or age was reset.

The post-window API confirmed nine prioritized reviews and excluded Pump Shop;
the served JavaScript includes priority display. Rendered browser interaction was
not exercised. Validation: 784 unit tests, Go checks, 34 shared fixtures, 357
disposable PostgreSQL tests with 17 explicit opt-in skips, JavaScript syntax,
docs and package build. The ordering checks establish policy replay, not empirical
commercial relevance accuracy. Private receipts:
`data/benchmarks/2026-10-26-review-priority-100s/` and
`data/acceptance/review-priority-2026-10-26/`.

## 2026-10-27 04:23:32 NPT — plant intake and queue progress

Model: `IFM/K2-Type-0.9B` @ `0648c43e30d20d85b621e3604c397f8af4d5b1de`

Commit: `3656e0943e964762a4cdd682994fb7a32bbd842e` (clean main)

| Accuracy | Speed | Ranking accuracy |
|---|---|---|
| N/A — no independent frozen labels | 72.422 s; 456 new establishment records; 0 new distinct qualified leads | N/A — 0 K2-ranked entries; 6 current evidence-prioritized reviews |

**Result: fresh acquisition works; useful new-lead throughput and model ranking
still fail this window.** Protocol `live-plant-intake-v22` used the v21 commands,
16 GiB/eight workers and unchanged 64 GiB/5,000-search operating allowance.
Research completed in 5.736 s. The controller was interrupted at its 65-second
stage deadline (65.096 s elapsed), despite returning zero after graceful shutdown.
The complete timed baseline/stages/final snapshot took 72.422 s. This is not a
completed controller cycle or a demonstrated fresh-cohort end-to-end pass.

The normal catalog query, source policy, CSV capture, mapping and ingestion path
increased business/source-record counts by 456, from 1,680 to 2,136 businesses.
The complete public Ontario licensed meat-plant register contains 458 establishment
rows; mapping v5 quarantined two with insufficient country evidence. These are
establishment records, not 456 distinct legal companies or leads. Overlapping
subset exports are excluded. No missing website column was treated as absence.
The catalog metadata and file had been privately inspected before timing, but
had not been ingested into canonical business tables. The Go binary was compiled
and the dashboard reloaded before timing; K2 and retained caches were warm.

Five identity jobs completed, all for previously retained businesses; none of
the newly acquired plant cohort completed identity inside the window. Four
current reviews became six through renewal of old qualifications, with zero new
distinct lead IDs. New-lead credit requires an ID absent from all historical
qualifications and still qualified at the final snapshot. Three retained actual
K2 responses were all unknown under unchanged gates. Predictions were unchanged;
two new model rank snapshots contained zero entries. Attempted model requests
are N/A because the interrupted controller emitted no final inference aggregate.
Six gap-query checks were recorded. Committed usage increased by 38 requests and
6,962,278 conservatively accounted bytes; no allowance, retry deadline, original
capture age or charge was reset. Original query age survives a changed source
cohort, and exact phone matching now uses an index.

The owned engine was paused during rollout/timing, then restored and verified
with a fresh running heartbeat, 16 GiB/eight workers and login startup enabled.
The immediate start receipt was `heartbeat_unverified`; the later live status
confirmed it running. Model health was retained before and after the run.
The remaining bottleneck is downstream research throughput, not new-source intake.
Validation: 795 Python unit tests, Go checks/tests, 34 shared fixtures, 359
disposable PostgreSQL tests with 17 explicit opt-in skips, documentation checks
and source/wheel builds. Browser interaction and independently labelled quality
were not exercised. Private receipts:
`data/benchmarks/2026-10-27-plant-intake-100s/` and
`data/acceptance/plant-source-2026-10-26/`.

## 2026-10-27 04:51:41 NPT — ready-work drain and provider fallback

Model: `IFM/K2-Type-0.9B` @ `0648c43e30d20d85b621e3604c397f8af4d5b1de`

Commit: `3916ee3235c05aaff041fda3f3f9c3b5df7489c8` (clean main)

| Accuracy | Speed | Ranking accuracy |
|---|---|---|
| N/A — no independent frozen held-out labels; 2 known negative sanity cases stayed excluded | 90.901 s; 5 identity jobs completed; 0 new distinct qualified leads | N/A — 0 K2-ranked entries; 6 existing evidence-prioritized reviews |

**Result: new-lead yield and model ranking still fail.** Protocol
`live-ready-drain-v23` gives one production controller 90 seconds, without the
separate research pre-pass used by v22. It reached that stage deadline at
90.102 s and returned zero after graceful interruption; the full baseline/run/
final snapshot took 90.901 s. This is not a completed controller cycle or a
paired speed comparison. Runtime remained 16 GiB/eight workers, warm K2/caches,
and the unchanged 64 GiB/5,000-search allowance. No usage or host deadline reset.

Five identity jobs completed. Two used single-provider discovery responses:
3A Food Products and Marleau Well Drilling, both unresolved. This demonstrates a
previously acquired plant record reaching identity, not a newly qualified lead.
Single-provider results remain ineligible for absence and explicit-directory
qualification. Business/source counts and predictions were unchanged; two model
rank snapshots contained zero entries. One retained actual K2 response was unknown;
attempted calls are N/A because interruption prevented the final aggregate.
Seven gap-query checks were recorded. Committed usage rose by seven requests and
9,596,819 conservatively accounted bytes. The same six historical review IDs were
current before and after; none was counted as a new lead.

Two nonrandom negative cases were frozen before timing, SHA-256
`712c5ba8840c9e5a5f1f101623aa6adeeca437e827f0a58f041c1a7ac7e208ce`.
Independent primary-page inspection confirmed published service/contact content
at [Pump Shop](https://www.thepumpshop.ca/) and
[Graf's Plumbing](https://grafsplumbinginc.jobbersites.com/). Both remained excluded
from missing/unlaunched-website leads in the timed API snapshots. These historical
regression cases are not a held-out sample and establish no overall accuracy.
Post-run inspection found Brave rate-limit failures in recent retained responses;
its shared cooldown remained active. The engine was restored and verified running
with a fresh heartbeat, 16 GiB/eight workers and login startup enabled; K2 was ready.
Validation: 802 unit tests, Go checks/tests, 34 shared fixtures, 362 disposable
PostgreSQL tests with 17 explicit opt-in skips, documentation and source/wheel
builds. Private receipts: `data/benchmarks/2026-10-27-ready-drain-100s/` and
`data/acceptance/research-profile-2026-10-27/`.

## 2026-10-27 05:31:11 NPT, IFM/K2-Type-0.9B, 12d96d8bb33eb36a98c1b066e074910efb243e30

| Accuracy | Speed | Ranking accuracy |
|---|---|---|
| N/A — no independent held-out labels; 2 historical working-site negatives stayed excluded | 90.919 s; 8 completed identity jobs; 0 new businesses and 0 new distinct qualified leads | N/A — 0 K2-ranked entries; no independent ordered relevance labels |

**Result: failed the new-lead bar.** Protocol `live-domain-ceiling-v24` used one
production controller with a 90 s stage allocation, 16 GiB and eight workers.
It was interrupted at 90.102 s; its graceful zero exit does not establish a
completed cycle. Warm services/caches and the clean tested checkout were used.
The same six historical evidence-prioritized reviews remained current. They are
research work positions, not six new leads or model ranks.

Business/source counts stayed 2,136/8,500. Eight identity jobs completed, seven
gap-query checks were recorded, and one actual retained K2 response was unknown.
Attempted model calls are N/A because the interrupted controller did not emit its
aggregate. Two empty ranking runs added zero entries and zero predictions.
Committed usage increased by 23 requests and 15,721,300 conservatively accounted
bytes. The 64 GiB/5,000-search allowance and provider deadlines were unchanged.

The fix removed the research caller's hardcoded eight-page maximum. In the timed
snapshots, `canadaplumberspot.com` advanced from 8 reserved/8 ceiling to 14/20 on
the same UTC refresh day, through normal durable promotion toward the configured
50-page deep ceiling. The iBegin counter stayed 6/8. No counters were reset or
refunded. This proves configured stage promotion, not a paired speed improvement
or a successful lead qualification. Pump Shop and Graf remained excluded under
the same historical negative manifest as v23; these are not held-out accuracy.

Private receipts: `data/benchmarks/2026-10-27-domain-ceiling-100s/`. Bing/Google
provider experiments were outside this measured run and were rejected: Bing's
captured results failed relevance checks, and the tested Google route returned
403. Neither experimental provider was deployed. Validation of the tested fix:
806 unit tests, Go tests/checks, 34 shared fixtures, 362 disposable PostgreSQL
tests with 17 explicit opt-in skips, documentation checks and source/wheel builds.

## 2026-10-28 20:57:46 NPT, IFM/K2-Type-0.9B, 731765be026b5dbdf8c3c8f2210a68dde504d91e

| Accuracy | Speed | Ranking accuracy |
|---|---|---|
| N/A — no independent held-out labels; 2 historical working-site negatives stayed excluded | 68.924 s; 1 completed identity job; 0 new businesses and 0 new distinct qualified leads | N/A — 0 K2-ranked entries; no independent ordered relevance labels |

**Result: failed the new-lead bar.** Protocol `live-directory-research-v26`
completed all eight production-controller batches in 67.876 s. Baseline, final
snapshot persistence and orchestration brought the measured window to 68.924 s.
The tested main checkout was clean, using deep mode, 16 GiB/eight workers and
warm local services/caches. No synthetic input, new provider or account was used.

Business/source counts, predictions and ranked entries were unchanged. Ten
ranking runs were empty. There were 17 attempted model calls and 17 newly
completed assessments with retained actual K2 responses; none produced a rank.
Berube Poultry reached unresolved identity research through Brave alone: one
candidate capture failed and two were blocked. It is not a qualified lead.
Two gap-query checks were recorded. Committed usage increased by five requests
and 5,809,116 conservatively accounted bytes. Five historical unlaunched-homepage
reviews were current at both snapshots; none was newly found in this run.

The capture fix permits gathering a supported directory's website field before
absence qualification, including from a partial search. This run did not establish
new useful directory yield. Complete two-provider coverage and working-site
counterevidence still govern qualification. Pump Shop and Graf stayed excluded
under the unchanged two-case historical manifest; that is not overall accuracy.
The 64 GiB/5,000-search allowance, usage history and provider cooldowns were kept.

The preceding v25 attempt on the same commit was killed at its outer 105 s runner
limit before saving final results. Its controller log reports eight completed
batches, but its unsaved final attribution is not credited. The driver rebuilt a
large identity-history map for every succeeded job; v26 builds it once and saves
timed baseline/final snapshots immediately. Reporting is outside the measured
pipeline window. This runner correction is not an application throughput speedup.
Both attempts are retained privately under
`data/benchmarks/2026-10-28-directory-research-100s/` and
`data/benchmarks/2026-10-28-directory-research-linear-100s/`.

Background research was restored and verified with a fresh running heartbeat,
16 GiB/eight workers and login startup enabled. K2, PostgreSQL and the bounded
local search service were ready; health probes do not establish provider query
success. Validation of the tested application: 806 unit tests, Go tests/checks,
34 shared fixtures, 370 disposable PostgreSQL tests with 17 explicit opt-in skips,
documentation checks and source/wheel builds. A separate manual Qwant preflight
returned HTTP 403 with a verification frame; it was rejected without retries,
challenge solving, account creation or production deployment. Tavily was abandoned
at the operator's request and was never integrated.

## 2026-10-29 00:22:41 NPT, IFM/K2-Type-0.9B, 2b89075eaff68f49bd88cd1719fc99b7d92c5a2e

| Accuracy | Speed | Ranking accuracy |
|---|---|---|
| N/A — no independent held-out labels; 2 historical working-site negatives stayed excluded | 33.792 s; 2 completed identity jobs; 0 new businesses and 0 new distinct qualified leads | N/A — 0 K2-ranked entries; no independent ordered relevance labels |

**Result: failed lead yield and incomplete controller cycle.** Protocol
`live-independent-coverage-v27` measured a clean main checkout in deep mode,
16 GiB/eight workers and warm local services/caches. The process returned zero
after 32.506 s, but its application result was `held` with `RuntimeError` after
one completed batch, rather than eight completed batches. A zero process exit
must not override this failed application state. Timed snapshot persistence and
orchestration brought elapsed time to 33.792 s.

Two retained identities completed unresolved: Uncle Jim's Meat Market and Belle
Vallee. Neither became a lead. One attempted directory capture advanced iBegin's
same-day reserved counter from 5 to 6 under its eight-page stage; this was not
an exhausted publisher allowance. No newly completed identity used a separate
provider bundle in this window, so the tested mechanism has no demonstrated live
lead-yield improvement yet. Four gap-query checks and 50 directory backfill checks
were reported, with no new findings.

Business/source counts, predictions and ranked entries were unchanged. Three
ranking runs were empty. Six newly completed assessment jobs retained model
responses, all unknown. The last fully merged intelligence aggregate records four
model calls; the held batch left the total attempt count incomplete, so the total
is **N/A**, not four. A retained raw response alone does not prove a new inference
request. Five historical unlaunched-homepage reviews remained current at both
snapshots. Committed usage increased by 23 requests and 6,315,656 conservatively
accounted bytes. No provider deadline, budget or evidence age was reset.

The new policy retains complete independent Brave/DuckDuckGo receipts for the
same query, replays each original reservation and checks every raw result. A
held second provider leaves the listing capture reusable under the current job's
fenced retry. Partial or single-provider evidence alone still cannot qualify.
The frozen Pump Shop/Graf regression cases stayed excluded; those two historical
negatives are not held-out accuracy. Background research was restored with a fresh
running heartbeat and login startup enabled; local service health was ready.

Validation: 819 unit tests, Go tests/checks, 34 shared fixtures, 377 disposable
PostgreSQL integration tests with 17 explicit opt-in skips, documentation checks
and source/wheel builds. The six independent-provider integration cases were
rerun with worker-helper-to-API assertions. Private timed receipts and a correction
for the incomplete aggregate are under
`data/benchmarks/2026-10-29-independent-coverage-100s/`. A separate bounded diagnostic
run in `data/acceptance/runtime-hold-2026-10-29/` did not reproduce the RuntimeError
before its 90 s stop; it is not credited to this benchmark and does not establish
that the controller hold is fixed.

## 2026-10-29 00:47:53 NPT, IFM/K2-Type-0.9B, 021a4c6cf91a7ab743e0ec8063c23f1eefa66a1f

| Accuracy | Speed | Ranking accuracy |
|---|---|---|
| N/A — no independent held-out labels; 2 historical working-site negatives stayed excluded | 91.313 s; 4 completed identity jobs; 0 new businesses and 0 new distinct qualified leads | N/A — 0 K2-ranked entries; no independent ordered relevance labels |

**Result: failed the new-lead bar; controller deadline interrupted.** Protocol
`live-capture-retries-v28` used a clean main checkout, deep mode, a configured
16 GiB/eight-worker limit and warm local services/caches. The controller remained
active until its 90 s allocation; bounded cleanup required killing its owned
process group, exit -9. Baseline, final snapshot persistence and final model
health brought the measured window to 91.313 s. There was no final application
aggregate, so this is not a completed eight-batch cycle or a paired speedup.

Four identity jobs completed: Hammers Well Drilling was corroborated against its
working website; Belle Vallee, Blue Jay Wholesale and Uncle Jim's Meat Market
remained unresolved. None was a new lead. One retry outcome was logged while
other research continued. Eight newly completed assessments retained model
responses, all unknown; total inference attempts are N/A because the interrupted
controller emitted no final aggregate. Four ranking snapshots were empty, with
zero new predictions or ranked entries. Seven gap-query checks were recorded.
Five historical unlaunched-homepage reviews remained current at both snapshots.
Committed usage increased by 44 requests and 15,978,947 conservatively accounted
bytes; original usage, host holds and domain counters were not reset.

The live trace preceding this fix identified an unavailable acquisition report
escaping its identity worker and halting the whole batch. The new typed failure
retries that job while preserving uncertain charges; audits retain earlier proof
without turning missing reports into faults. Regression tests verify this path.
This timed run still establishes no useful lead yield. Its captured work includes
unnecessary directory About/Contact pages and unrelated company sites, which need
capture-admission improvements without discarding website counterevidence.

Pump Shop and Graf remained excluded under the unchanged two-case historical
negative manifest; those cases are not held-out accuracy. Background research was
restored and verified running with a fresh heartbeat, 16 GiB/eight workers and
login startup enabled; local services were ready. Validation: 825 unit tests,
Go tests/checks, 34 shared fixtures, 379 disposable PostgreSQL tests with 17 explicit
opt-in skips, documentation checks and source/wheel builds. Private receipts:
`data/benchmarks/2026-10-29-capture-retries-100s/`; the reproduced pre-fix trace is
in `data/acceptance/runtime-hold-watch-2026-10-29/`. Diagnostic work is outside the
measured window and is not credited as benchmark output. No Tavily, API account,
key or paid provider was used.

## 2026-10-29 01:23:57 NPT, IFM/K2-Type-0.9B, 8e065fdbf1c7e7edcd4c2d592103b9c1c22f136e

| Accuracy | Speed | Ranking accuracy |
|---|---|---|
| N/A — no independent held-out labels; 2 historical working-site negatives stayed excluded | 91.273 s; 3 completed identity jobs; 0 new businesses and 0 new distinct qualified leads | N/A — 0 K2-ranked entries; no independent ordered relevance labels |

**Result: failed the new-lead bar; controller deadline interrupted.** Protocol
`live-capture-selection-v29` used a clean main checkout, deep mode, a configured
16 GiB/eight-worker limit and warm local services/caches. The controller reached
its 90 s allocation and exited gracefully after termination at 90.139 s. Its final
application state was `stopped`; the zero exit does not establish a completed
cycle. Snapshots and final model health brought the measured window to 91.273 s.

Charles Quality Meats, Cease Bailiff Services and Uncle Jim's Meat Market finished
unresolved. None became a lead. Ten assessment jobs completed: nine retained
unknown model responses and one was held from inference for unsupported language.
Total model attempts are N/A because no final intelligence aggregate was emitted.
Four rank snapshots were empty; business/source counts, predictions and ranked
entries were unchanged. Seven gap-query checks were recorded. Five historical
unlaunched-homepage reviews remained current at both snapshots.

The log records 575 local search-stage attempts and 13 web-stage attempts, while
SQL usage increased by 15 conservatively committed requests and 12,557,537 bytes
across acquisition. Local stage attempts are not successful upstream queries or
wire-traffic measurements. This identifies repeated dispatch into provider holds
as another performance issue. Usage, provider deadlines and original evidence
age were kept. Differences from v28 are not a paired speed or accuracy comparison.

The tested change prioritizes business-bound website candidates, skips reviewed
publisher profile paths, and stops untrusted contact-page expansion without a
matching ownership declaration. Generic-title fallback sites can still reach a
contact page when they name the owner; all raw results remain counterevidence.
The unit/SQL cases verify those paths, but this run demonstrates no useful live
lead-yield improvement. Its inputs differed from the earlier Belle Vallee/Blue Jay
examples. Offline primary-report replay was not a complete worker replay and is
not counted as measured savings.

Pump Shop and Graf stayed excluded under the unchanged historical negative
manifest; they are not a held-out accuracy sample. Background research was
restored and verified with a fresh heartbeat, 16 GiB/eight workers and login
startup enabled; local services were ready. Validation: 845 unit tests, Go checks,
34 shared fixtures, 381 disposable PostgreSQL tests with 17 explicit opt-in skips,
docs and source/wheel builds; the wheel contains the new selector. Private receipts:
`data/benchmarks/2026-10-29-capture-selection-100s/`. No Tavily, external search
account, API key or paid provider was used.

## 2026-10-29 01:46:52 NPT, IFM/K2-Type-0.9B, 7b4ffadb2689bfcf7b053c69aac8751279c9cd99

| Accuracy | Speed | Ranking accuracy |
|---|---|---|
| N/A — no independently labelled holdout; 2 historical working-site negatives stayed excluded | 91.212 s; 3 completed identity jobs; 0 new businesses and 0 new distinct qualified leads | N/A — 0 ranked entries and no independent ordered relevance labels |

**Result: failed the new-lead bar; controller deadline interrupted.** Protocol
`live-provider-cooldowns-v30` tested clean main with warm services/caches and a
16 GiB/eight-worker limit. The controller used 90.099 s, received termination at
its allocation and returned zero with application state `stopped`. That is not a
completed eight-batch cycle. The final snapshot was persisted at 91.195 s; final
model health brought the measured time to 91.212 s. Actual admitted parallel task
counts are unavailable because the final controller aggregate was not emitted.

Uncle Jim's Meat Market, Corporate Civil Recovery and D & J Sausage Factory
completed unresolved. Failed/blocked sites and publisher listings did not become
leads. Businesses stayed at 2,136, source records at 14,606, predictions at zero,
rank snapshots at 972, and rank entries at zero. No assessment job completed and
no new raw model response was retained; total inference attempts remain N/A
without the interrupted aggregate. Seven gap-query checks were recorded. Five
historical unlaunched-homepage reviews remained current; they are not new leads.

There were 21 local search-stage attempts and 13 web-stage attempts. SQL usage
increased by 15 conservatively committed requests and 9,964,051 bytes across
acquisition. These stage launches are not successful upstream queries or wire
measurements. The previous run observed 575 search-stage attempts, but inputs,
provider state and caches differed: this is not a paired speedup or accuracy
comparison. The change caches only explicit Go host deferrals, checks valid
retained search responses first, isolates runtime/origin/provider combinations,
and preserves the original deadline. It grants no traffic permission and creates
no business evidence. Daily allowances and provider holds were not reset.

A separate diagnostic of the latest 40 unresolved reports found 38 single-Brave
primary responses and two combined responses. These may repeat businesses and
are not a quality sample. Incomplete provider coverage remains inconclusive;
unknown result hosts also remain counterevidence. No new directory membership or
absence policy was introduced to inflate output.

Pump Shop and Graf stayed excluded under the unchanged historical negative
manifest. The automatic engine was restored with a fresh heartbeat, 16 GiB/eight
workers and login startup enabled; local services were ready. Validation: 859
unit tests, Go tests/vet, 34 shared fixtures, 382 disposable PostgreSQL tests with
17 explicit opt-in skips, docs/lint and source/wheel builds. The real Go/SQL test
verifies one host hold defers 30 other queries without more dispatch, charges or
deadline changes, while valid immutable capture replay still works. Private
receipts: `data/benchmarks/2026-10-29-provider-cooldowns-100s/`. No Tavily, external
account, API key or paid provider was used.

## 2026-10-29 09:15:34 NPT, IFM/K2-Type-0.9B, b18775da85dd13e49cd70fbc4aeaca67e9a085db

| Accuracy | Speed | Ranking accuracy |
|---|---|---|
| N/A — no independently labelled holdout; 2 historical working-site negatives stayed excluded | 60.334 s; 8 controller batches completed; 1 completed identity job; 0 new businesses and 0 new distinct qualified leads | N/A — 10 empty rank snapshots, 0 ranked entries and no independent relevance labels |

**Result: completed the configured controller run, but failed the new-lead bar.**
Protocol `live-name-formatting-v31` tested clean main with warm local services and
retained evidence, a 16 GiB budget and eight-worker limit. The controller returned
`batch_limit_reached` after all eight configured batches in 59.187 s. The final
snapshot was persisted at 60.307 s; final model health brought the measured window
to 60.334 s. This run was not deadline-interrupted. Its final empty-batch parallel
snapshot does not establish run-wide admitted concurrency; no paired speedup is
claimed against earlier runs with different provider, cache and queue states.

Uncle Jim's Meat Market completed unresolved, with failed/blocked site captures.
It did not become a lead. Nineteen assessment jobs completed: seventeen retained
unknown model responses and two were unsupported-language outcomes. The complete
controller aggregate reported 18 model calls across ten scoring passes. No
predictions or ranked entries were added. Businesses stayed at 2,136 and source
records at 15,351; rank snapshots increased from 973 to 983, all new ones empty.
Five historical unlaunched-homepage reviews remained current. Five gap-query
checks were recorded. Registrations, unresolved identities, unknown assessments
and old reviews are not credited as new useful leads.

The log records nine local search-stage attempts and ten web-stage attempts.
Shared SQL usage increased by nine conservatively committed requests and
2,307,402 bytes across acquisition. Stage launches are not successful upstream
queries or measured wire traffic. Existing host cooldowns, usage history, budgets
and capture expiry were preserved.

The tested change recognizes explicitly declared operating/trading aliases joined
to a legal suffix (`LTD.O/A`) and joined words (`WellDrilling`). Identity v3,
presence v8 and directory proof v5 preserve historical versions' original name and
query semantics. Phone/ownership checks, independent-provider coverage and all
company-site counterevidence remain required. Offline replay recovered one
previously missed directory-routing result; that business did not complete in
this measured window and is not a new lead or an accuracy sample.

Pump Shop and Graf stayed excluded under the unchanged historical negative
manifest. The automatic engine was restored with a fresh heartbeat, 16 GiB/eight
workers and login startup enabled; local services were ready. Validation includes
the standard unit suite, Go tests/vet, 34 shared fixtures, 382 disposable
PostgreSQL tests with 17 explicit opt-in skips, six additional historical SQL
replay cases, docs/lint and source/wheel builds. Private receipts:
`data/benchmarks/2026-10-29-name-formatting-100s/`.

A separate anonymous Exa MCP preflight found Pump Shop and Graf's hosted company
site, but also returned unrelated companies on other queries. Those requests are
outside the timer and are not production discovery, leads or accuracy evidence.
Exa was not integrated or counted in this run. No Tavily, signup, API key or paid
provider was used. Preflight receipts: `data/acceptance/exa-source-2026-10-29/`.

## 2026-10-29 10:29:30 NPT, IFM/K2-Type-0.9B, 7dcf9cce6953ad9889af8a2938e08fb3fddfd148

| Accuracy | Speed | Ranking accuracy |
|---|---|---|
| N/A — no independently labelled holdout; 2 historical legitimate-site negatives stayed excluded | 91.912 s; 7 completed identity jobs; 629 additional source records; 0 new businesses and 0 never-before-qualified leads | N/A — 4 empty new rank snapshots, 0 ranked entries and no independent relevance labels |

**Result: failed the new-lead bar; controller deadline interrupted.** Protocol
`live-exa-coverage-v32` tested clean main with warm services/caches, a 16 GiB
budget and eight-worker limit. The controller reached its 90 s allocation,
returned zero after termination at 90.132 s, and reported application state
`stopped`. That is not a completed eight-batch cycle. The final snapshot was
persisted at 91.893 s; final model health brought elapsed time to 91.912 s.

Businesses stayed at 2,136; source records rose from 16,725 to 17,354. These 629
additional source records are not new businesses or leads. Predictions remained
zero; ranking runs increased from 1,064 to 1,068 with no new ranked entry. Seven
identity jobs completed, all unresolved: Steve Rosenburg Custom Plumbing,
Marleau Well Drilling, Uncle Jim's Meat Market, Noto Bros., Dixie Trading,
Limlaw Well Drilling and Robert Ruth Well Drilling. Six gap-query checks were
recorded. Eight completed assessment jobs retained unknown K2 responses; total
inference attempts are N/A because the interrupted run emitted no aggregate.
The model's unknown support/evidence decisions were not overridden.

Seven evidence reviews were already visible at the baseline: five historical
unlaunched-homepage reviews and two explicit-directory missing-website reviews
(Marleau and Steve Rosenburg). All seven stayed current. The two directory
businesses first qualified during automatic operation before this timed window,
under v5, and cannot be credited again when v6 republishes their proof. Their
review positions are separate from saved K2 ranks. Post-run review of Steve's
publisher listing and association entry supports further website-presence review;
it is not a held-out label or proof of global absence/buying intent. Independent
opening of Marleau's listing was unavailable. Development review is retained
separately from quality measurements.

There were five local search-stage attempts and 99 web-stage attempts. The search
ledger records two new settled anonymous Exa reservations, and its durable
40-attempt/24-hour window advanced from one used attempt to three. Total shared
usage across acquisition increased by 107 conservatively committed requests and
35,663,092 bytes. Local stage launches are not successful upstream queries or
wire-traffic measurements. Existing allowances, original capture age and all
provider cooldowns were preserved; no signup, key, Tavily or paid service was used.

The tested changes add bounded native Exa transport and offline replay, current
Brave/Exa explicit-directory coverage (presence v9 / proof v6), ready-provider
routing for discovery-only snippets, and a specific inconclusive hold for
external audit redirects. Old proof versions retain original semantics; all raw
company-site results and embedded website links still block absence findings.
Two actual Exa captures completed, but their businesses did not qualify: the
transport improvement is not a live lead-yield or accuracy improvement.

Pump Shop and Graf stayed excluded under the unchanged historical negative
manifest. Automatic research was restored with a fresh heartbeat, 16 GiB/eight
workers and login startup enabled; local service health was ready. Validation:
898 final unit tests, Go/vet and native transport race tests, 34 shared fixtures,
395 disposable SQL tests with 17 explicit opt-in skips, 77 final coverage/discovery
SQL cases and 51 audit/daily SQL cases, docs and source/wheel builds. Private
receipts: `data/benchmarks/2026-10-29-exa-coverage-100s/`; funded native preflight
and reproduced redirect failure: `data/acceptance/exa-native-2026-10-29/`.

## 2026-10-29 10:49:58 NPT, IFM/K2-Type-0.9B, 221dde32d6ddd77b0e37d409295b0c6fa7ce8a8c

| Accuracy | Speed | Ranking accuracy |
|---|---|---|
| N/A — no independent holdout; 2 historical legitimate-site negatives stayed excluded | 53.461 s; 4 completed identity jobs; 0 new businesses and 0 never-before-qualified leads | N/A — 10 empty new rank snapshots, 0 ranked entries and no independent relevance labels |

**Result: failed the fresh-lead bar.** Protocol `live-fresh-publishers-v33`
tested clean main with warm services/caches, the same 16 GiB budget, eight-worker
limit and production `daily run --businesses 50 --batches 8`. The controller
completed its eight configured research batches and final drain, returning
`batch_limit_reached` in 51.865 s. Baseline/final snapshots and health brought
elapsed time to 53.461 s; the final snapshot was persisted at 53.444 s. This is a
completed bounded run, unlike v32's interrupted controller. It is not a paired
speed comparison because provider/cache/queue state changed.

Businesses and source records stayed unchanged. Four identity jobs completed,
all unresolved: Belle Vallee, Dixie Trading, Uncle Jim's Meat Market and Noto
Bros. Six discovery-query checks recorded one capture and five holds. There were
four local search-stage attempts and eight web-stage attempts. Of two new search
reservations, one settled and one remained held, both for Brave. Shared acquisition
usage increased by 10 conservatively committed requests and 9,821,778 bytes.
Anonymous Exa stayed at four attempts in the existing 40-attempt daily window;
no additional Exa capture ran. Local attempts are not successful upstream queries.

Twenty model calls completed with twenty retained unknown responses for distinct
businesses. No prediction was accepted, and ten published ranking snapshots were
empty. Those unknown decisions were preserved. Eight evidence reviews were
current at the final snapshot versus seven initially: Robert Ruth's historical
missing-website review was recovered by presence v10 / directory proof v7.
Its original expiry stayed unchanged. Robert first qualified on October 26, so
this recovery is neither a new qualification nor a fresh lead. Review positions
remain separate from saved K2 ranks and independent ranking accuracy.

The tested change recognizes narrowly reviewed directory publisher paths and
focuses fresh discovery hints on never-qualified businesses. Unknown result URLs
and embedded company-site links still block absence. Post-run diagnosis found
held original search providers prevented additional discovery, while the Exa
route was only enabled after a directory hint existed. It also found incomplete
name/identity evidence and unknown URL counterevidence for the completed cases;
none was promoted to manufacture yield. This diagnosis is outside the measured run.

The automatic engine resumed with a fresh heartbeat, 16 GiB/eight workers and
login startup enabled. Local service health was ready; browser UI acceptance was
not run. Validation: 932 unit tests, 402 disposable PostgreSQL tests with 17
explicit opt-in skips, Go/vet, 34 shared contract fixtures, docs and source/wheel
builds. Private receipts: `data/benchmarks/2026-10-29-fresh-publishers-100s/` and
`data/acceptance/audit-cadence-2026-10-29/`.

## 2026-10-29 11:01:17 NPT, IFM/K2-Type-0.9B, 8e47429d5e09bbbd7cdb743e18728d9e51da1877

| Accuracy | Speed | Ranking accuracy |
|---|---|---|
| N/A — no independent holdout; 2 historical legitimate-site negatives stayed excluded | 78.091 s; 4 completed identity jobs; 0 new businesses and 0 never-before-qualified leads | N/A — 10 empty new rank snapshots, 0 ranked entries and no independent relevance labels |

**Result: failed the fresh-lead bar.** Protocol `live-exa-discovery-v34` tested
clean main with warm services/caches, the same 16 GiB budget, eight-worker limit
and `daily run --businesses 50 --batches 8`. The controller completed its bounded
cycle as `batch_limit_reached` in 76.428 s. The final snapshot was persisted at
78.073 s; final health brought measured elapsed time to 78.091 s. This is not a
paired speed comparison with v33: it performed additional provider requests and
started with different cache/queue state.

Businesses stayed at 2,136 and source records at 17,354. Four identity jobs
completed, all unresolved: Dixie Trading, Noto Bros., Belle Vallee and Uncle Jim's
Meat Market. Eighteen model calls retained eighteen unknown responses. Two other
assessment jobs completed with unsupported-language outcomes and no model
response. No prediction was accepted; ten new rank snapshots were empty. Eight
historical evidence reviews remained current, with no new qualification or
never-before-qualified business. Their research positions are not K2 ranks.

The new discovery fallback was exercised: six discovery-query checks produced
four captured Exa responses and two holds, with zero registry-matched explicit-gap
hints. The original providers' holds were preserved. The durable anonymous Exa
window advanced from four to nine used attempts out of forty: four Exa
reservations settled and one remained held; one additional DuckDuckGo reservation
remained held. Shared acquisition usage increased by 14 conservatively committed
requests and 21,911,779 bytes. There were nine local gap-discovery stage attempts
and eight web-stage attempts. Local attempts, settled captures, quota attempts
and conservative charges are distinct measurements.

Post-run inspection found that the captured Exa snippets omitted the explicit
`Website URL: n/a` field required by the current discovery matcher. A separate
phone/name-only diagnostic found two results for one registered business,
Greater Sudbury Plumbing; those matches establish neither a missing website nor
a useful lead. Other returned businesses did not match this registry cohort.
These are development diagnostics outside timing, not newly acquired evidence
or independent accuracy labels. No absence or ranking gate was relaxed to turn
these results into benchmark output.

The automatic engine resumed with a fresh heartbeat, 16 GiB/eight workers and
login startup enabled. Local health was ready; browser UI acceptance was not run.
Validation: 932 unit tests, 404 disposable PostgreSQL tests with 17 explicit
opt-in skips, Go/vet, 34 shared contract fixtures, docs and source/wheel builds.
Private receipts: `data/benchmarks/2026-10-29-exa-discovery-100s/` and
`data/acceptance/audit-cadence-2026-10-29/`.

## 2026-10-29 11:20:25 NPT, IFM/K2-Type-0.9B, 18aaca63fe478c92af9716e85c94de28f50d6bfe

| Accuracy | Speed | Ranking accuracy |
|---|---|---|
| N/A — no independent holdout; 2 historical legitimate-site negatives stayed excluded | 92.145 s; 4 completed identity jobs; 0 new businesses and 0 never-before-qualified leads | N/A — 6 empty new rank snapshots, 0 ranked entries and no independent relevance labels |

**Result: failed the fresh-lead bar; controller deadline interrupted.** Protocol
`live-registry-profiles-v35` tested clean main with warm services/caches, the same
16 GiB budget and eight-worker limit. The controller used its 90 s allocation,
was terminated at 90.086 s and returned zero with application state `stopped`.
That is not a completed eight-batch cycle. The final snapshot was persisted at
92.127 s; final health brought measured elapsed time to 92.145 s.

Businesses stayed at 2,136 and source records at 17,354. Four identity jobs
completed, all unresolved; no prediction was accepted. Fourteen completed
assessment jobs retained unknown model responses. Total inference attempts are
N/A because the interrupted controller did not emit its aggregate. Six new rank
snapshots were empty. Eight historical evidence reviews remained current; there
was no new qualification or never-before-qualified business.

Discovery tried six registered name/full-phone profile lookups. One Exa response
was captured and five checks remained held; none yielded a registry-matched
hint. The captured credit-adjuster response contained unrelated companies and
category pages, so it was not promoted. Six new Exa reservations comprised one
settlement and five held reservations. The durable anonymous quota advanced from
12 to 18 attempts in the original 40-attempt/24-hour window. Shared acquisition
usage increased by 14 conservatively committed requests and 21,370,865 bytes.
There were nine local gap-discovery stage attempts and eight web-stage attempts.
Local attempts, conservative charges and completed upstream captures are distinct.

The tested changes prioritize registry-backed profile queries and permit an
omitted snippet website field to select capture only. They did not weaken the
captured missing-field, identity, funding or independent counter-search gates.
Post-run diagnosis reproduced a native Exa framing failure on a retained HTTP 200
production receipt: a horizontal rule inside opaque page text was mistaken for
a result boundary. Offline normalization can preserve all ten original results
and ten unique URLs. That development replay is outside this timed run; it does
not settle the original failed reservation, publish a lead or retrospectively
improve these results. The main business lookup also still required a directory
hint before using Exa; its effect on fresh yield was not established by this run.

Automatic research was restored with a fresh heartbeat, 16 GiB/eight workers and
login startup enabled; local health was ready. Browser UI acceptance was not run.
Validation of the tested commit: 934 unit tests, Go/vet, 34 shared contract
fixtures, docs and source/wheel builds. The broad disposable SQL run had 405
passes, 17 opt-in skips and one obsolete replay-test expectation; after correcting
that expectation, all 27 affected discovery/native-Exa SQL tests passed. Private
receipts: `data/benchmarks/2026-10-29-registry-profile-100s/`,
`data/acceptance/registry-discovery-*`, and the separate post-run parser diagnosis
in `data/acceptance/exa-framing-2026-10-29/`.

## 2026-10-29 11:47:41 NPT, IFM/K2-Type-0.9B, 8b6d046b22e2ca3a196c7c1e59ac0c5c96f769ef

| Accuracy | Speed | Ranking accuracy |
|---|---|---|
| N/A — no independent holdout; 2 historical legitimate-site negatives stayed excluded | 94.307 s; 14 completed identity jobs; 1 first-ever verified website; 0 new businesses and 0 never-before-qualified leads | N/A — 1 empty new rank snapshot, 0 ranked entries and no independent relevance labels |

**Result: failed the fresh-lead bar; controller deadline interrupted.** Protocol
`live-exa-framing-v36` tested clean main with warm services/caches, the same 16 GiB
planning budget and eight-worker limit. The baseline snapshot completed at
3.128 s. The controller used its 90 s allocation, was terminated at 90.153 s and
returned zero with application state `stopped`. That is not a completed cycle.
The final snapshot was persisted at 94.281 s; final health brought measured
elapsed time to 94.307 s.

Businesses stayed at 2,136. Source records increased by 456, from 17,354 to
17,810, through one admitted ingestion job; these are not new businesses or
leads. Fourteen identity jobs completed: thirteen unresolved and one verified,
L'Orignal Packing. Its website at `https://lorignalpacking.ca/en/` matched the
registered name and full business phone. No earlier verified identity event
existed for that business at baseline, and this was not a reused identity.
It reached assessment, which retained an unknown K2 response. The verified
website supplied no qualifying website problem and was correctly not promoted
to a lead. Total inference attempts remain N/A because the interrupted controller
emitted no aggregate. No prediction was accepted; the new rank snapshot was empty.
Eight historical evidence reviews remained current at both timed snapshots.

Twenty-two new Exa reservations comprised fourteen settlements and eight holds.
Its original daily quota advanced from eighteen to forty used attempts out of
forty. Brave had one additional settled reservation and one held reservation.
Shared acquisition usage increased by 67 conservatively committed requests and
92,007,331 bytes. There were 29 local search-stage attempts, five gap-discovery
stage attempts and 41 web-stage attempts; these are distinct from successful
upstream requests and wire traffic. Two gap-query checks were recorded. No quota,
host hold, budget, original capture age or historical qualification was reset.

The tested changes preserve page text around embedded Markdown rules in Exa
responses and permit registry-backed positive website discovery without a prior
directory hint. Exa-first missing-website captures still require an independently
funded complete Brave counterpart; a hold keeps that job pending at its actual
deadline. All raw company-site results and embedded links remain counterevidence.
The original failed receipts retain their charges and are not retroactively
settled. More completed identity work did not establish useful new-lead yield,
paired speed improvement, general accuracy or ranking accuracy.

Automatic research resumed with a fresh heartbeat, 16 GiB/eight workers and login
startup enabled. Local health was ready; browser UI acceptance was not run.
Validation: 934 unit tests, 410 disposable PostgreSQL tests with 17 explicit
opt-in skips, Go/vet, native transport/CLI race tests, 34 shared contract fixtures,
docs and source/wheel builds passed. Private receipts:
`data/benchmarks/2026-10-29-exa-framing-100s/` and
`data/acceptance/exa-framing-2026-10-29/`.

Post-run provider research is separate from acquisition and quality credit.
[Mojeek requires authorized API use for automation](https://www.mojeek.com/about/terms.html); the installed web adapter
solves a CAPTCHA and was not adopted. [Mwmbl's published terms](https://mwmbl.org/terms) make its indexed dataset noncommercial, and a bounded known-business query returned no
result. A bounded Bing RSS check returned unrelated Chrome support pages for the
known company query and was also rejected. Browser use was disabled in Work
settings, so a browser comparison was unavailable. No signup, paid provider or
bypass was used. Primary-source references and private receipts are retained in
`data/acceptance/free-provider-research-2026-10-29/`.

## 2026-10-30 01:20:35 NPT, IFM/K2-Type-0.9B, baa9db0863459278ff5d03cdd00ae0e76cf68c16

| Accuracy | Speed | Ranking accuracy |
|---|---|---|
| N/A — no independent holdout; 2 historical legitimate-site negatives stayed excluded | 92.807 s; 975 new business entities, 25 completed identity jobs, 7 newly verified websites, 0 fresh qualified leads | N/A — 3 empty new rank snapshots, 0 ranked entries and no independent relevance labels |

**Result: failed the fresh-lead bar; controller deadline interrupted.** Protocol
`live-york-source-v37` tested clean main with the pinned K2 revision
`0648c43e30d20d85b621e3604c397f8af4d5b1de`, a 16 GiB planning budget and an
eight-worker ceiling. The timed baseline completed at 1.502 s, the controller
was interrupted at 90.213 s and required SIGKILL after its graceful deadline
(return code -9). The final snapshot was saved at 92.787 s; measured elapsed
was 92.807 s. This was not a completed controller cycle.

The York Region 2024 directory supplied two complete bounded partitions through
one catalog checkpoint, two captured distributions and two successful ingestion
jobs. Acquisition took 9.833 s within the timed run. Businesses increased from
2,136 to 3,111; source records increased by 975. A conservative country and
normalized business-phone/name key comparison found 961 new contact keys; these
are duplicate-screening keys, not 961 verified distinct companies. Blank or
invalid required source fields remained quarantined. The source's declared
websites did not become identity proof, and missing survey websites did not
become leads. One 482-row partition had been downloaded during funded preflight;
its raw bytes could be warm. No canonical businesses or qualifications were
seeded before timing, and neither capture time nor spending was reset.

Twenty-five identity jobs completed: eighteen unresolved and seven verified.
Twenty-three completed jobs, including all seven verified sites, belonged to
newly imported business entities. The verified businesses were Air Tree Water
Quality, 7 Tones Art, Akex Solutions, Ace Bakery, Accounting by Computer,
Accord Plastics and All Star Driving School. All seven readiness checks found
no supported website gap. Accounting by Computer reached an unknown K2
assessment; its selected severity and evidence probabilities did not meet
acceptance. Air Tree Water Quality produced an unsupported-language assessment.
There was one retained raw model response; total inference attempts remain N/A
because the interrupted controller produced no completed aggregate. No accepted
prediction or ranked entry was published. Five historical evidence reviews
remained current; they are neither fresh leads nor model ranks.

The run published 64 audit results, but **none was for a newly imported
business**. Sixty-two found no confirmed fault, one was inconclusive and one
replayed The Pump Shop's retained broken link. The Pump Shop stayed excluded
because its working contact alternative remains counterevidence. This exposed
a scheduling bottleneck: after a recipe update, older audits consume the initial
wave before fresh identities reach their checks. A subsequent scheduling change
must be benchmarked separately; it is not credited to this run. There were also
101 held score inputs with incomplete evidence packets, which are not model
calls or accepted predictions.

Shared acquisition usage increased by 54 conservatively committed requests and
38,990,059 bytes. These totals include held allowances and are not wire-byte
measurements. The original Exa quota stayed at 40/40 used attempts in its existing
window. Two gap-query checks were recorded. Host holds, per-site pacing, daily
allowances, source rights, original evidence expiry and counterevidence guards
were retained. No Tavily, signup, paid API, CAPTCHA workaround or quota reset
was used.

Automatic research resumed with a fresh heartbeat, 16 GiB/eight-worker settings
and login startup enabled. API/service readiness was checked; browser UI
acceptance was unavailable. Source-change validation passed 952 unit tests,
411 disposable PostgreSQL tests with 17 explicit opt-in skips, Go/vet, targeted
Go race tests, 34 shared fixtures, docs and source/wheel builds. Private receipts:
`data/benchmarks/2026-10-29-york-source-100s/` (directory prepared on October 29;
actual timed run date above) and `data/acceptance/york-source-2026-10-29/`.

## 2026-10-30 01:31:57 NPT, IFM/K2-Type-0.9B, e44df263e9190ecf2c1c0779e2d196271778f07f

| Accuracy | Speed | Ranking accuracy |
|---|---|---|
| N/A — no independent holdout; 2 historical legitimate-site negatives stayed excluded | 92.405 s; 98 completed identity jobs, 26 first-ever verified websites, 0 new businesses and 0 fresh qualified leads | N/A — 3 empty new rank snapshots, 0 ranked entries and no independent relevance labels |

**Result: failed the fresh-lead bar; controller deadline interrupted.** Protocol
`live-fresh-audit-priority-v38` tested clean main with the same pinned K2 revision,
16 GiB planning budget, eight-worker limit and 50-business/eight-batch controller
profile. The timed baseline took 1.164 s; the controller was terminated at
90.133 s and returned zero with application state `stopped`. The final snapshot
was saved at 92.387 s and measured elapsed was 92.405 s. This was not a completed
controller cycle. Services and previously imported source data were warm.

Seventy-two identity jobs ended unresolved and twenty-six verified a website.
None of the twenty-six had an earlier verified identity event at baseline.
The scheduling change reached **18 identities verified inside the timed run**
with customer-path audits, compared with zero in the preceding run. All 31
completed audits found no confirmed fault; all 26 readiness checks found no
supported website gap. Four retained K2 responses ended unknown, and two other
assessments held unsupported languages. No prediction was accepted. Inference
attempt totals remain N/A because the interrupted controller emitted no complete
aggregate. Five current historical evidence reviews are not fresh leads or model
ranks. The larger completed-job count is observed throughput on a different live
cohort with different cache state, not a controlled speedup or accuracy claim.

Businesses stayed at 3,111, with no new source records. Acquisition replayed one
failed catalog checkpoint, captured no distributions and admitted no ingestion
jobs. The source backlog therefore still needs work even though retained
businesses progressed through identity and audit. Four gap-query checks were
recorded. Shared usage increased by 223 conservatively committed requests and
106,018,482 bytes; held allowances are included, so these are not wire traffic
measurements. Exa stayed at 40/40 attempts in its original quota window. Host
holds, per-site pacing, budgets, source rights, original evidence expiry and
counterevidence checks were preserved. No signup or paid provider was used.

Automatic research resumed with a fresh heartbeat and login startup enabled;
local service readiness was healthy. Browser UI acceptance was unavailable.
The tested change passed 953 unit tests, 412 disposable PostgreSQL tests with
17 explicit opt-in skips, Go/vet, 34 shared fixtures, docs and source/wheel builds.
Private receipts: `data/benchmarks/2026-10-30-audit-priority-100s/` and
`data/acceptance/audit-priority-2026-10-30/`.

## 2026-10-30 01:42:45 NPT, IFM/K2-Type-0.9B, c6043c21c1588cd5d4a2cd0fceabe5071f844829

| Accuracy | Speed | Ranking accuracy |
|---|---|---|
| N/A — no independent holdout; 2 historical legitimate-site negatives stayed excluded | 92.494 s; 1,025 new business entities, 74 completed identity jobs, 21 verified website hosts, 0 fresh qualified leads | N/A — 2 empty new rank snapshots, 0 ranked entries and no independent relevance labels |

**Result: failed the fresh-lead bar; controller deadline interrupted.** Protocol
`live-preview-continuation-v39` tested clean main with the pinned K2 revision,
16 GiB planning budget and eight-worker ceiling. Services, earlier source data
and caches were warm. The baseline took 1.152 s, the controller was interrupted
at 90.219 s and required SIGKILL after its graceful deadline (return code -9).
The final snapshot was persisted at 92.470 s; measured elapsed was 92.494 s.
This was not a completed controller cycle.

Permitted preview continuation now resumed before the older metadata replay
backlog. Acquisition captured two more complete York partitions and completed
two ingestion jobs in 8.988 s. Businesses increased from 3,111 to 4,136, and
source records increased by 1,025. Country and normalized phone/name comparison
found 1,002 new contact keys; these are conservative duplicate-screening keys,
not verified distinct companies or leads. No businesses or qualifications were
seeded for this run. Declared websites and source missingness retained their
original discovery-only meaning.

All 74 completed identity jobs belonged to newly imported entities: 53 unresolved
and 21 verified, with 21 distinct owned-site hosts and no reused identity result.
Eleven of these businesses reached customer-path audits inside the timer.
All 23 completed audits found no confirmed fault, and all 21 readiness checks
found no supported website gap. The four completed raw K2 responses were unknown;
no prediction was accepted. All four assessed different Tim Hortons branch
records using the same official URL and identical captured content hash. They
were repeated inference work, not four independent site examples. Total model
attempts remain N/A because the interrupted controller emitted no aggregate.
Five historical evidence reviews remained current; fresh leads stayed at zero.

Four gap-query checks were recorded. Shared acquisition usage increased by 160
conservatively committed requests and 83,589,186 bytes, including held allowances;
these totals are not wire traffic measurements. Provider holds, per-site pacing,
the original Exa quota window, budgets, source rights, original proof expiry and
counterevidence rules were retained. No signup, paid API or Tavily was used.
Automatic research resumed with a fresh heartbeat and login startup enabled;
local services were ready. Browser UI acceptance was unavailable. Validation:
953 unit tests, 413 disposable PostgreSQL tests with 17 explicit opt-in skips,
Go/vet, 34 shared fixtures, docs and source/wheel builds. Private receipts:
`data/benchmarks/2026-10-30-preview-priority-100s/` and
`data/acceptance/preview-priority-2026-10-30/`.

## 2026-10-30 11:54:37 NPT, IFM/K2-Type-0.9B, 803713bed742f149dbe80e10b43af288d413c175

| Accuracy | Speed | Ranking accuracy |
|---|---|---|
| N/A — no independent holdout; 2 historical legitimate-site negatives stayed excluded | 92.544 s; 96 completed identity jobs, 29 verified websites, 0 new business entities and 0 fresh qualified leads | N/A — 1 empty new rank snapshot, 0 ranked entries and no independent relevance labels |

**Result: failed the fresh-lead bar; controller deadline interrupted.** Protocol
`live-distinct-site-scoring-v40` tested clean main with the pinned K2 revision,
16 GiB planning budget and eight-worker ceiling. Services/caches were warm and
the continuous engine had imported additional records between benchmarks. The
baseline took 1.208 s; the controller was interrupted at 90.212 s and returned
zero with application state `stopped`. The final snapshot was saved at 92.517 s;
measured elapsed was 92.544 s. This was not a completed controller cycle.

Businesses stayed at 9,383. Two captured partitions and two successful ingestion
jobs added 975 source records for existing businesses, not new businesses or
leads. Acquisition took 5.994 s. Of 96 completed identity jobs, 67 ended unresolved
and 29 verified a website. Nineteen identities verified during the timer reached
audits. All 56 completed audits found no confirmed fault, and all 29 readiness
checks found no supported website gap.

Six completed raw K2 responses assessed Dollarama, Classic Greek, Fantastic
Kitchens, Discount RV & Marine, Chocolada and Evviva. The six official URLs and
captured content hashes were distinct. Every assessment ended unknown; no
prediction or rank entry was accepted. No duplicate-input scheduling marker was
recorded during this window, so this run does **not** establish a live speedup or
saved inference from the deduplication change. The real-SQL regression tests
exercise that behavior, including fifty repeated branch pages ahead of a distinct
page. Total inference attempts remain N/A because the interrupted controller
emitted no completed aggregate.

Six evidence reviews were already current at baseline and stayed current. One is
IRM Technologies, whose retained first-party homepage says it is under
construction. Its review was generated by background research before this timed
run; it is not credited as a fresh benchmark lead. Current trading status and
buying intent remain unknown. Five other current reviews are historical financial
business placeholder sites. Evidence ordering is separate from K2 ranking and
independent quality labels.

Three gap-query checks were recorded. Shared acquisition usage increased by 219
conservatively committed requests and 105,408,563 bytes, including held allowances;
these are not wire traffic measurements. Exa had already consumed 40/40 attempts
in the naturally advanced quota window starting 2026-10-30T05:46:04.930188Z.
Brave/DuckDuckGo access holds, per-site pacing, budgets, source rights, original
proof expiry and counterevidence checks were retained. No signup, paid API,
Tavily or allowance reset was used.

Automatic research resumed with a fresh running heartbeat and login startup
enabled; API/service readiness was healthy. Browser UI acceptance was unavailable.
Validation passed 953 unit tests, 422 disposable PostgreSQL tests with 17 explicit
opt-in skips, Go/vet, 34 shared fixtures, docs and source/wheel builds. Private
receipts: `data/benchmarks/2026-10-30-distinct-scoring-100s/` and
`data/acceptance/distinct-scoring-2026-10-30/`.

## 2026-10-30 12:35:17 NPT, IFM/K2-Type-0.9B, 86dccfb65de9cad1f3cb171e69f7ed3490a1d54d

| Accuracy | Speed | Ranking accuracy |
|---|---|---|
| N/A — no independent holdout; 2 historical legitimate-site controls stayed excluded | 92.861 s; 102 identity jobs, 24 verified websites, 0 new businesses and 0 fresh qualified leads | N/A — 4 empty rank snapshots, 0 entries and no ordered relevance labels |

**Result: failed; acquisition failed and controller deadline interrupted.** Clean
main protocol `live-brampton-source-v41` retained the 16 GiB/eight-worker profile,
50-business batches and existing warm services/caches. Baseline took 1.428 s;
the controller was interrupted after 90.151 s, returning zero with application
state `stopped`. Final snapshot was saved at 92.844 s. No complete cycle is credited.

Production acquisition failed with `AcquisitionReportUnavailable` before ingesting
any records. The Brampton adapter passed direct capture, but durable frontier
restoration had a separate family list that rejected the new source. Thus this
run does not demonstrate Brampton intake. The follow-up fix shares family
validation and adds a save/restore regression over every shipped source.

Existing work continued: 78 identity jobs ended unresolved and 24 verified sites;
20 identities verified during the timer reached audits. Of 86 audits, 84 found
no confirmed fault and two were inconclusive. All 24 readiness checks found no
supported gap. Eight retained model responses all ended unknown, with zero
accepted predictions or ranking entries. Six evidence reviews were already
present at baseline and are not fresh leads. Six gap-query checks were recorded.
Shared usage increased by 209 conservatively committed requests and 87,684,938
bytes; these are accounting totals, not measured wire traffic.

A funded preflight downloaded one complete 291-row Brampton partition, staging
289 and quarantining two, without canonical inserts or qualifications. Raw bytes
may have been warm. The publisher's service edit time is not per-business
freshness, and operational status is a source declaration. Existing host holds,
quotas, budgets, source rights and evidence checks remained intact. No Tavily,
signup, paid API, allowance reset or manually seeded business was used.

The source change passed 976 unit tests, 423 disposable PostgreSQL tests with
17 optional skips, Go/vet, 34 contract fixtures and docs checks. Automatic
research resumed with a fresh heartbeat. API checks do not establish browser UI
acceptance. Private receipts: `data/benchmarks/2026-10-30-brampton-source-100s/`
and `data/acceptance/fresh-directory-research-2026-10-30/`.

## 2026-10-30 12:39:58 NPT, IFM/K2-Type-0.9B, c6ad8e79c7c7c505eefc8023c376eaac0145d9ef

| Accuracy | Speed | Ranking accuracy |
|---|---|---|
| N/A — no independent holdout; 2 historical legitimate-site controls stayed excluded | 92.769 s; 576 new business entities, 68 fresh-import identity checks, 34 verified websites and 0 fresh qualified leads | N/A — 3 empty rank snapshots, 0 entries and no ordered relevance labels |

**Result: intake recovered; fresh-lead benchmark still failed.** Clean main
protocol `live-brampton-checkpoint-v42` used the pinned K2 revision
`0648c43e30d20d85b621e3604c397f8af4d5b1de`, 16 GiB planning budget and eight-worker
ceiling, with unchanged 50-business/eight-batch configuration and warm services.
Baseline took 1.220 s. The controller exceeded its 90 s allowance, required the
owned process-group kill after the graceful stop interval, and returned -9.
Its stage elapsed was 90.221 s. The final snapshot was saved at 92.734 s; measured
elapsed was 92.769 s. No completed controller aggregate or full cycle is credited.

The durable frontier fix let production capture metadata, admit two complete
Brampton distributions and finish two ingestion jobs without reported failures
in 6.342 s. Businesses increased from 10,449 to 11,025 and source records by 576.
The added entities represented 563 new country/contact keys relative to baseline;
these keys are deduplication hints, not independently verified distinct firms.
No source record or operational flag is counted as a lead.

All 68 completed identity jobs belonged to businesses imported during this timer:
34 verified a website and 34 ended unresolved. Thirty-three of those new-import
businesses reached audits. All 48 completed audits found no confirmed fault;
all 34 readiness checks found no supported website gap. Six assessment jobs
completed: four retained actual model responses and ended unknown; two were
unsupported-language dispositions without inference. No prediction or rank entry
was accepted. Total model attempts remain N/A because the interrupted controller
emitted no complete aggregate. Six historical evidence reviews remained current
before and after, with zero new qualification IDs. Six gap-query checks were
recorded. Shared usage grew by 206 conservatively committed requests and
56,930,537 bytes, not measured wire traffic.

The same 291-row preflight partition may have left warm raw artifacts, but it
inserted no canonical businesses or qualifications. Background work between runs
is included in this run's baseline, not its fresh output. Publisher service edit
time does not establish per-business recency. Original evidence expiry, host
holds, Exa quota and shared budget history remain intact. No signup, paid API,
Tavily, quota reset or manually seeded business was used. Pipeline stage
handoffs now have live fresh-cohort evidence through audits; useful lead
qualification, accepted predictions and nonempty ranks remain unproven.

The frontier change passed full Go tests and vet, including a real serialization
round trip for every shipped root. The source change passed 976 unit tests,
423 disposable PostgreSQL tests with 17 optional skips, 34 contract fixtures and
documentation checks. The continuous engine was restored with a fresh running
heartbeat and login startup enabled, and local API checks passed. Browser UI
acceptance was unavailable. Private receipts:
`data/benchmarks/2026-10-30-brampton-checkpoint-100s/` and
`data/acceptance/brampton-checkpoint-2026-10-30/`.

## 2026-10-30 13:02:33 NPT, IFM/K2-Type-0.9B, c02bb0c41bd1be7fd847f8fd994b68952b45dd9f

| Accuracy | Speed | Ranking accuracy |
|---|---|---|
| N/A — no independent holdout; 2 historical legitimate-site controls stayed excluded | 93.110 s; 644 new business entities, 62 fresh-import identity checks, 33 verified sites and 0 fresh qualified leads | N/A — 1 empty rank snapshot, 0 entries and no ordered relevance labels |

**Result: failed the fresh-lead bar; controller deadline interrupted.** Clean-main
`live-placeholder-notices-v43` retained the pinned K2 revision, 16 GiB/eight-worker
profile, 50-business/eight-batch configuration and warm services. Baseline took
1.473 s, the controller was interrupted after 90.131 s and returned zero with
application state `stopped`; final snapshot was saved at 93.081 s. No completed
cycle is credited. Two complete distributions and ingestion jobs added 644 source
records in 7.639 s, representing 618 new country/contact keys, not independently
verified firms. All 62 identity checks belonged to newly imported businesses:
33 verified sites and 29 unresolved. Twenty-six new-import businesses reached audits.

Of 46 audits, 45 found no confirmed fault and one reported repeated HTTP 404.
That diagnostic belonged to Audi Brampton's test-drive link with a trailing
space, requested as `%20`. Working alternatives kept it out of qualified leads.
A funded post-run capture of the browser-normalized endpoint returned HTTP 200;
this diagnostic was misleading and motivates the URL-normalization follow-up.
It is not a useful lead or independent accuracy estimate.

Readiness v3 recorded 183 checks: 176 without a supported gap and seven pre-launch
reviews. Six were previously known; Espresso Coffee Italiano was a pre-inspected
development recovery using its original capture, not a fresh timed discovery.
The policy transition left no v3 reviews at baseline; that does not make old
reviews new. ASAP Towing was an offline development case and was not current in
the final review set. Five raw model responses all ended unknown; one further
assessment was unsupported-language without inference. Predictions and ranked
entries stayed at zero. Total model attempts remain N/A after interruption.
Four gap-query checks were recorded. Shared accounting grew by 219 conservatively
committed requests and 59,099,033 bytes, not measured wire traffic.

The change passed 992 unit tests, 424 disposable PostgreSQL tests with 17 optional
skips, Go/vet, 34 contract fixtures and docs checks. Offline replay changed only
the two inspected cases among 85 retained signal pages; this is development
coverage, not held-out accuracy. No manually seeded records, quota resets,
provider changes, signup or paid API were used. Original proof ages were retained.
Continuous research resumed with a fresh heartbeat and API checks passed; browser
UI acceptance was unavailable. Private receipts:
`data/benchmarks/2026-10-30-placeholder-notices-100s/` and
`data/acceptance/lead-yield-analysis-2026-10-30/`.

## 2026-10-30 13:17:28 NPT, IFM/K2-Type-0.9B, 477ce0bf2430dc91256b1bdec4417f91cc9f2bb5

| Accuracy | Speed | Ranking accuracy |
|---|---|---|
| N/A — no independent holdout; 2 historical legitimate-site controls stayed excluded | 93.302 s; 652 new business entities, 82 identity checks, 39 verified sites and 0 fresh qualified leads | N/A — 1 empty rank snapshot, 0 entries and no ordered relevance labels |

**Result: failed the fresh-lead bar; controller deadline interrupted.** Clean-main
`live-url-normalization-v44` retained the pinned K2 revision, 16 GiB/eight-worker
profile, 50-business/eight-batch configuration and warm services. Baseline took
1.576 s; the controller stopped after interruption at 90.149 s and returned zero
with application state `stopped`. Final snapshot was saved at 93.286 s. This was
not a completed cycle. Acquisition completed two distributions and two ingestion
jobs in 7.159 s, adding 652 source records. Businesses grew from 14,222 to 14,874;
621 new country/contact keys are deduplication hints, not independently verified firms.

Of 82 completed identity jobs, 39 verified sites and 43 ended unresolved; 58 jobs
belonged to new-import entities. Thirty identities verified during the window
reached audits, including 23 new-import businesses. All 41 audits found either
no confirmed fault (39) or inconclusive evidence (2). All 189 readiness checks
found no supported new gap. Eight historical/development reviews stayed current
before and after; none is credited as fresh output. Five retained model responses
ended unknown and Espresso Coffee Italiano had an unsupported-language disposition
without inference. Predictions and ranked entries stayed at zero. Total inference
attempts remain N/A because the interrupted aggregate is incomplete.

The Audi Brampton normalized endpoint returned HTTP 200 in a separately funded
preflight. Offline replay rejected its old whitespace-mismatched measurements.
Neither is benchmark lead credit, and the aggregate audit count does not prove
that this particular business was revisited during the timed run. Four gap-query
checks were recorded; existing provider holds and Exa quota were retained. Shared
usage increased by 232 conservatively committed requests and 59,974,600 bytes,
not measured wire traffic. No canonical seeds, quota resets, signup or paid API
were used. Original evidence expiry and identity/qualification gates remained.

Validation passed 1,003 unit tests, 424 disposable PostgreSQL tests with 17 optional
skips, Go/vet, 34 shared fixtures and docs checks. The engine resumed with a fresh
heartbeat. Later status showed a managed retry after `StaleLeaseError`, not an
unattended completed cycle. API readiness is not browser UI acceptance. Private
receipts: `data/benchmarks/2026-10-30-url-normalization-100s/` and
`data/acceptance/audit-url-normalization-2026-10-30/`.

## 2026-10-30 23:09:22 NPT, IFM/K2-Type-0.9B, b298125b307f99fc076bb25336edb3217533d68e

| Accuracy | Speed | Ranking accuracy |
|---|---|---|
| N/A — no independent holdout; 2 legitimate-site controls stayed excluded | 95.761 s; 0 new entities, 1 unresolved identity check, 16 existing-site audits, 0 fresh qualified leads | N/A — 1 empty rank snapshot, 0 entries, no ordered relevance labels |

**Failed: zero fresh leads; controller deadline interrupted.** Clean-main
`live-identity-lanes-v45` used the pinned K2 revision, warm services, 16 GiB/eight
workers and 50-business/eight-batch controller. Baseline took 1.761 s; the
controller was interrupted after 90.203 s and reported `stopped`, despite exit
code zero. Final snapshot was saved at 95.744 s. No full cycle completed.
Acquisition captured no new distributions and ingested no records. All 16 audits
found no confirmed fault; there were no new readiness checks. Two retained K2
responses were unknown. Eight historical/development reviews remained current;
none counted as new. Total inference attempts remain N/A for the interrupted run.

The queue fix gives direct-site and phone/search work independent buffers of at
most 100 pending/running jobs each. It preserves batch size, eight active I/O
workers, provider deadlines, attempts, funding and evidence gates. Immediately
before the fix, all 100 pending identity jobs were phone/search work and only one
never-researched business with a declared website remained in current releases.
A later 17:37 UTC audit found the shared host index at its 10,000-entry limit,
with 9,997 expired deadlines and three future holds. New-host requests were failing
before dispatch. Therefore, the earlier inference of exhausted usable website
coverage was incorrect: “already researched” included failed capture attempts.
The v45 measurements above are unchanged.
Four gap-query checks increased conservative committed usage by 4 requests and
7,416,569 bytes, not measured wire traffic. No signup, paid API, canonical seeds,
allowance reset or evidence renewal was used.

Validation: 1,003 unit tests, Go/vet, 34 shared fixtures and docs; 426 disposable
PostgreSQL tests passed with 17 opt-in skips. After expanding the intake fixture,
all seven intake tests passed again. The engine resumed with a fresh heartbeat.
No challenger was deployed: a separate development-only rewrite of the four-part
assessment failed, including a false actionable classification from the 4B
challenger. Its earlier 12/12 literal-status result is not full-pipeline or ranking
accuracy. Private receipts: `data/benchmarks/2026-10-30-identity-lanes-100s/`,
`data/acceptance/current-yield-2026-10-30/` and
`data/acceptance/factual-assessment-2026-10-30/`.

## Prompt for the next benchmark

Copy this prompt into the next benchmark request:

```text
Benchmark the current Bizdar application and append a dated entry to benchmark.md.

Use a maximum of 100 seconds of monotonic wall time for the measured pipeline.
Keep existing entries. Record Nepal date/time, full tested Git commit, dirty-tree
status, model ID/revision, runtime profile, and warm/cold/cache conditions.

Before timing, check service readiness and save the research controller's state.
Pause its owned background job and wait for active stages to finish or stop, so
other workers cannot inflate this run's counts. Restore it in a finally block and
verify a fresh running heartbeat afterward. Do not restart healthy services just
to manufacture a cold run.

Inside the timer, snapshot business/qualified-candidate/ranking IDs and counts,
source records, artifacts, predictions, and queue status. Include authenticated
GET /api/discovery in both timed snapshots. Preserve its evidence_review priority
manifest, original proof references/expiry and snapshot SHA-256. Report these
research positions separately from saved K2 rank entries; they are not empirical
relevance accuracy. Repeat the current
live-identity-lanes-v45 protocol with a 16 GiB budget and eight I/O workers:
Run daily run --businesses 50 --batches 8 --ram-gb 16 --workers 8 (90 s maximum).
Use the production controller's discovery, research, audit, delivery, model
assessment and rank-publication handoffs. Report which stages actually ran.
Use the repository's configured local runtime and restricted roles. Reserve the
remaining 10 seconds for baseline/final snapshots and bounded cleanup. Stop only
owned benchmark process groups when their time expires. Keep every stage inside
the overall deadline; record a timeout or unvisited stage instead of silently
extending it. A graceful zero exit after deadline interruption is still a timeout. Also inspect
the application state: held/failed/waiting is not a completed controller cycle,
even if the process exits zero. A failed batch can leave aggregate model counters
partial; report total attempts as N/A and preserve the last reported count separately.

Do not seed synthetic businesses, invent model inputs, bypass permissions, reset
budgets, refund uncertain requests, weaken storage guards, contact businesses,
or count existing records as newly found. Do not replace a missing production
handoff with a mock. Missing score/rank inputs mean end-to-end coverage is not
demonstrated. Record the actual local model health/revision at baseline and final snapshot.
Report model calls separately from model availability and completed inference;
a refused connection or expired model queue is not a successful decision.
Report successful assessments with a retained model response separately from
attempted model requests. An empty published list is zero ranked businesses.
Track whether newly acquired businesses actually reached each downstream stage;
processing previously retained businesses does not prove a new-cohort full cycle.
Disclose protocol and batch-size changes when comparing entries. Verify durable
catalog checkpoint replay for every configured source, not only direct metadata
capture. A service update timestamp is not per-business freshness. Keep publisher
operational declarations separate from independently supported current activity. Report selected
search engines and provider holds. Count local stage attempts separately from
funded upstream dispatch and cache replay; a spawned local process is not a lead
or a completed network query. Snapshot durable domain page counters before
and after (ceiling, reserved count and UTC refresh). Honor the configured deep
50-page maximum through normal 8/20/50 promotion; never reset those counters. Single-provider discovery can corroborate a
positive site, but cannot qualify absence alone. Presence v7 and directory proof
v4 may use complete, fresh independently funded captures from both providers for
the same query and settings. Replay every original receipt and inspect all raw
results; do not synthesize a combined report or renew original expiry. Keep the frozen historical negative
sanity cases separate from held-out accuracy and record their manifest SHA.

Count only concrete, evidenced service gaps. Missing directory/registry URLs,
failed captures and inconclusive searches are not proof of no website or no
digital presence. Keep uncertain businesses out of Opportunities. Preserve
working alternatives as counterevidence. Record current counts separately for
website-build gaps and confirmed repair prospects. Freeze the qualification
policy version. Separate explicit “No website listed” findings from search-only
“No website found” findings. The explicit path requires the captured scoped
website field, matching registry name/phone/country, and a complete counter-search;
quote the field and retain its original time. Post-run source corroboration is
not held-out accuracy. For “No website found,” report the policy version, source phone,
complete name/phone query coverage, matching provider count and visible full-phone
corroboration. Inspect every raw result for possible company sites; the ten-item
discovery shortlist cannot establish absence. Keep these findings separate from
first-party site identity, model ranks and independently labelled accuracy. Snapshot historical lead business IDs as well as current IDs so
policy changes, expiry and requalification cannot turn an old business into a
new discovery. Require new distinct IDs to remain qualified at the final snapshot.
Zero new distinct useful leads fails the throughput bar; report existing current
reviews separately. Registrations and establishment imports are not leads.

For parallel runs, record `--ram-gb`, the worker limit, actual admitted worker
counts, submitted tasks, and whether stages overlap. Count actual shared active
workers separately from per-stage outstanding futures. Accumulate model counters
across every scoring pass, and independently count newly completed score jobs
with retained raw model responses before the final snapshot. If an interrupted
controller never emitted its aggregate counters, report attempted model calls as
N/A with the completed-response lower bound; do not default missing totals to zero. Do not describe the RAM
budget as an OS-enforced memory cap. Freeze the protocol and cohort before a
paired serial/parallel comparison; warm-cache differences and absent model work
must not be reported as a concurrency speedup. Wait for the owned engine stop to
finish and verify stopped status before taking the baseline. Keep failed attempts
and actual completed/pending counts. Test continuous cadence separately from one
batch's elapsed time.

Take the final snapshot before the deadline. Report distinct new businesses,
new/lost/current qualified candidates, completed identity jobs, audit events,
new predictions, published ranking runs/entries, elapsed time, and stage results.
Disclose retained evidence/cache reuse. Do not call newly recorded audits fresh
network measurements without checking their original capture times.

For accuracy, use a frozen independently human-labelled holdout with both good
targets and legitimate non-targets, fixed before inspecting this run's outputs.
Report sample size, TP/FP/TN/FN, accuracy, precision, and recall. For ranking
accuracy, use independent relevance/actionability labels for the same frozen pool
and report NDCG@10 and precision@10 with the evaluated list size. Never use the
model's own output, rule compliance, or passing unit tests as ground truth.
If labels or ranked outputs are absent, write N/A and the reason; do not invent a
percentage or turn an empty output into 100% accuracy. Keep development regression
examples separate from held-out quality measurements.
For explicit directory gaps, separately count jobs enqueued, inference attempts,
retained responses, unknown assessments, and nonempty published need ranks. A
verified registered business is not a verified official website. An empty rank
snapshot and a later retry outside the measured window cannot pass that window.
Report cached bootstrap scopes separately from newly dispatched city/trade
queries, and planned scopes separately from businesses or leads.
For bounded-search runs, record the deployed profile and capture-report version.
Keep legacy reservations unchanged. A healthy profile probe is not a provider
query; a held scope is not a dispatched search. Report fresh v2 captures and
retained v1 cache hits separately. Count local acquisition-stage launches separately
from dispatched requests. Snapshot native Exa quota state and provider-specific
SQL reservations before/after; distinguish fresh Exa captures from retained
responses. Do not count preflight or outside-window automatic discoveries as new
timed output, and never reset an anonymous provider quota. Report cached scheduling deferrals as holds, never as
search responses or business evidence; retain their original host deadlines. Never reset a daily allowance to make the
benchmark pass; record its real remaining bytes and reset time. If the operator
authorizes a new operating allowance, record the old/new ceilings and unchanged
committed usage before timing. Disclose the configuration change and do not call
the result a comparison under equal budgets. Verify that
query rotation and reused hints preserve original capture expiry and do not
restart because a registry capture ID or identity-check outcome changed.

Use this entry format:
DATE/TIME NPT, Model, full tested commit hash
| Accuracy | Speed | Ranking accuracy |
|---|---|---|
| measured value or N/A with reason | elapsed time and new-result throughput | measured value or N/A with reason |

Below it include before/after counts, worth-it/good-ranking definitions, per-stage
times and failures, coverage gaps, and an ignored private raw-artifact location.
Publish only the aggregate report. Use linear-time job ID maps for history comparisons. Save timed baseline and
final snapshots immediately, and retain failed runner attempts without crediting
unsaved output. Keep reporting outside the measured pipeline window.
Use the tested commit, not the later commit that adds the benchmark results. Do not claim success if the pipeline is partial.
```
