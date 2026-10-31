# Pipeline benchmarks

## Reading the results

The acceptance bar is fresh, useful leads with a clear evidenced problem. Zero new qualified leads
fails that bar. Imported businesses, source rows, healthy-site audits, model calls, existing
reviews, and empty ranks are separate measures.

Runs use a populated local runtime with warm services/caches unless stated otherwise. The 100-second
cap includes baseline and final snapshots. A stopped or deadline-interrupted controller is
incomplete even if its exit code is zero. Accuracy and ranking accuracy are N/A without independent
frozen labels; regression cases and post-run corroboration are not held-out quality measurements.

All recorded runs below use `IFM/K2-Type-0.9B`, revision `0648c43e30d20d85b621e3604c397f8af4d5b1de`.
Commit hashes identify tested source, not the later reporting commit. Historical results retain
their original policy and protocol meaning; they are not current eligibility. The Pump Shop's
earlier target classification was rejected because working contact alternatives existed.

From v46, report both strict new-import-cohort leads and first-ever qualified leads from any
inventory, excluding prior qualified aliases and development cases. Requalification is not a new
lead. Evidence review order is separate from K2 ranks. The v45 diagnosis was also corrected: expired
host-admission records blocked new HTTP requests; apparent prior attempts did not establish
exhausted site coverage.

This file keeps every dated summary and its original metric row. Repeated patch narratives and test
inventories were removed. Full earlier narratives remain in [Git history at
8a5bb8d](https://github.com/phuyalgaurav/bizdar/blob/8a5bb8dd2fbbf95faada588fc6c04446dec455aa/benchmark.md).
Raw receipts stay private under ignored `data/benchmarks/`.

## Latest runs

### 2026-10-31 00:00:09 NPT, IFM/K2-Type-0.9B, 8a5bb8dd2fbbf95faada588fc6c04446dec455aa

| Accuracy | Speed | Ranking accuracy |
|---|---|---|
| N/A — no independent frozen labels | 93.772 s; 0 new businesses; 0 strict new-cohort leads; 0 first-ever qualified inventory leads | N/A — 0 K2-ranked entries; 8 historical evidence-prioritized reviews |

**Failed: zero fresh leads; controller deadline interrupted.** Acquisition failed with
`AcquisitionReportUnavailable`; one unresolved identity completed, eight healthy-site audits and
three retained unknown K2 responses produced no fresh lead. One assessment was held for unsupported
language. One empty rank snapshot was published. A later successful acquisition retry occurred
outside this window and earns no timed credit.

Protocol: `live-strathcona-source-v47`; clean source, warm services, 16 GiB/eight workers,
50-business/eight-batch controller with a 90-second stage allocation. Both snapshots fit within 100
seconds; the full cycle did not complete. Private receipts:
`data/benchmarks/2026-10-30-strathcona-source-100s/`.

### 2026-10-30 23:45:41 NPT, IFM/K2-Type-0.9B, 467d89b661ed49d2afd7d13235e641b1d429b885

| Accuracy | Speed | Ranking accuracy |
|---|---|---|
| N/A — no independent frozen labels | 93.610 s; 0 new businesses; 0 strict new-cohort leads; 0 first-ever qualified inventory leads | N/A — 0 K2-ranked entries; 8 historical evidence-prioritized reviews |

**Failed: zero fresh leads; controller deadline interrupted.** The host-admission repair allowed
normal transport to resume. Acquisition added 576 source records but no new businesses; no identity
job completed. Sixteen audits (15 healthy, one inconclusive), three retained unknown K2 responses
and one unsupported-language hold produced no fresh lead. Two empty rank snapshots were published.

Protocol: `live-host-retention-v46`; clean source, warm services, 16 GiB/eight workers,
50-business/eight-batch controller with a 90-second stage allocation. Both snapshots fit within 100
seconds; the full cycle did not complete. Private receipts:
`data/benchmarks/2026-10-30-host-retention-100s/`.

## Earlier runs

### 2026-10-30 23:09:22 NPT, IFM/K2-Type-0.9B, b298125b307f99fc076bb25336edb3217533d68e

| Accuracy | Speed | Ranking accuracy |
|---|---|---|
| N/A — no independent holdout; 2 legitimate-site controls stayed excluded | 95.761 s; 0 new entities, 1 unresolved identity check, 16 existing-site audits, 0 fresh qualified leads | N/A — 1 empty rank snapshot, 0 entries, no ordered relevance labels |

**Failed: zero fresh leads; controller deadline interrupted.** Clean-main `live-identity-lanes-v45`
used the pinned K2 revision, warm services, 16 GiB/eight workers and 50-business/eight-batch
controller. Baseline took 1.761 s; the controller was interrupted after 90.203 s and reported
`stopped`, despite exit code zero. Final snapshot was saved at 95.744 s. No full cycle completed.
Acquisition captured no new distributions and ingested no records. All 16 audits found no confirmed
fault; there were no new readiness checks. Two retained K2 responses were unknown. Eight
historical/development reviews remained current; none counted as new. Total inference attempts
remain N/A for the interrupted run.

Protocol: `live-identity-lanes-v45`. Private receipts:
`data/benchmarks/2026-10-30-identity-lanes-100s/`.

### 2026-10-30 13:17:28 NPT, IFM/K2-Type-0.9B, 477ce0bf2430dc91256b1bdec4417f91cc9f2bb5

| Accuracy | Speed | Ranking accuracy |
|---|---|---|
| N/A — no independent holdout; 2 historical legitimate-site controls stayed excluded | 93.302 s; 652 new business entities, 82 identity checks, 39 verified sites and 0 fresh qualified leads | N/A — 1 empty rank snapshot, 0 entries and no ordered relevance labels |

**Result: failed the fresh-lead bar; controller deadline interrupted.**

Protocol: `live-url-normalization-v44`. Private receipts:
`data/benchmarks/2026-10-30-url-normalization-100s/`.

### 2026-10-30 13:02:33 NPT, IFM/K2-Type-0.9B, c02bb0c41bd1be7fd847f8fd994b68952b45dd9f

| Accuracy | Speed | Ranking accuracy |
|---|---|---|
| N/A — no independent holdout; 2 historical legitimate-site controls stayed excluded | 93.110 s; 644 new business entities, 62 fresh-import identity checks, 33 verified sites and 0 fresh qualified leads | N/A — 1 empty rank snapshot, 0 entries and no ordered relevance labels |

**Result: failed the fresh-lead bar; controller deadline interrupted.**

Protocol: `live-placeholder-notices-v43`. Private receipts:
`data/benchmarks/2026-10-30-placeholder-notices-100s/`.

### 2026-10-30 12:39:58 NPT, IFM/K2-Type-0.9B, c6ad8e79c7c7c505eefc8023c376eaac0145d9ef

| Accuracy | Speed | Ranking accuracy |
|---|---|---|
| N/A — no independent holdout; 2 historical legitimate-site controls stayed excluded | 92.769 s; 576 new business entities, 68 fresh-import identity checks, 34 verified websites and 0 fresh qualified leads | N/A — 3 empty rank snapshots, 0 entries and no ordered relevance labels |

**Result: intake recovered; fresh-lead benchmark still failed.**

Protocol: `live-brampton-checkpoint-v42`. Private receipts:
`data/benchmarks/2026-10-30-brampton-checkpoint-100s/`.

### 2026-10-30 12:35:17 NPT, IFM/K2-Type-0.9B, 86dccfb65de9cad1f3cb171e69f7ed3490a1d54d

| Accuracy | Speed | Ranking accuracy |
|---|---|---|
| N/A — no independent holdout; 2 historical legitimate-site controls stayed excluded | 92.861 s; 102 identity jobs, 24 verified websites, 0 new businesses and 0 fresh qualified leads | N/A — 4 empty rank snapshots, 0 entries and no ordered relevance labels |

**Result: failed; acquisition failed and controller deadline interrupted.**

Protocol: `live-brampton-source-v41`. Private receipts:
`data/benchmarks/2026-10-30-brampton-source-100s/`.

### 2026-10-30 11:54:37 NPT, IFM/K2-Type-0.9B, 803713bed742f149dbe80e10b43af288d413c175

| Accuracy | Speed | Ranking accuracy |
|---|---|---|
| N/A — no independent holdout; 2 historical legitimate-site negatives stayed excluded | 92.544 s; 96 completed identity jobs, 29 verified websites, 0 new business entities and 0 fresh qualified leads | N/A — 1 empty new rank snapshot, 0 ranked entries and no independent relevance labels |

**Result: failed the fresh-lead bar; controller deadline interrupted.**

Protocol: `live-distinct-site-scoring-v40`. Private receipts:
`data/benchmarks/2026-10-30-distinct-scoring-100s/`.

### 2026-10-30 01:42:45 NPT, IFM/K2-Type-0.9B, c6043c21c1588cd5d4a2cd0fceabe5071f844829

| Accuracy | Speed | Ranking accuracy |
|---|---|---|
| N/A — no independent holdout; 2 historical legitimate-site negatives stayed excluded | 92.494 s; 1,025 new business entities, 74 completed identity jobs, 21 verified website hosts, 0 fresh qualified leads | N/A — 2 empty new rank snapshots, 0 ranked entries and no independent relevance labels |

**Result: failed the fresh-lead bar; controller deadline interrupted.**

Protocol: `live-preview-continuation-v39`. Private receipts:
`data/benchmarks/2026-10-30-preview-priority-100s/`.

### 2026-10-30 01:31:57 NPT, IFM/K2-Type-0.9B, e44df263e9190ecf2c1c0779e2d196271778f07f

| Accuracy | Speed | Ranking accuracy |
|---|---|---|
| N/A — no independent holdout; 2 historical legitimate-site negatives stayed excluded | 92.405 s; 98 completed identity jobs, 26 first-ever verified websites, 0 new businesses and 0 fresh qualified leads | N/A — 3 empty new rank snapshots, 0 ranked entries and no independent relevance labels |

**Result: failed the fresh-lead bar; controller deadline interrupted.**

Protocol: `live-fresh-audit-priority-v38`. Private receipts:
`data/benchmarks/2026-10-30-audit-priority-100s/`.

### 2026-10-30 01:20:35 NPT, IFM/K2-Type-0.9B, baa9db0863459278ff5d03cdd00ae0e76cf68c16

| Accuracy | Speed | Ranking accuracy |
|---|---|---|
| N/A — no independent holdout; 2 historical legitimate-site negatives stayed excluded | 92.807 s; 975 new business entities, 25 completed identity jobs, 7 newly verified websites, 0 fresh qualified leads | N/A — 3 empty new rank snapshots, 0 ranked entries and no independent relevance labels |

**Result: failed the fresh-lead bar; controller deadline interrupted.**

Protocol: `live-york-source-v37`. Private receipts: `data/benchmarks/2026-10-29-york-source-100s/`.

### 2026-10-29 11:47:41 NPT, IFM/K2-Type-0.9B, 8b6d046b22e2ca3a196c7c1e59ac0c5c96f769ef

| Accuracy | Speed | Ranking accuracy |
|---|---|---|
| N/A — no independent holdout; 2 historical legitimate-site negatives stayed excluded | 94.307 s; 14 completed identity jobs; 1 first-ever verified website; 0 new businesses and 0 never-before-qualified leads | N/A — 1 empty new rank snapshot, 0 ranked entries and no independent relevance labels |

**Result: failed the fresh-lead bar; controller deadline interrupted.**

Protocol: `live-exa-framing-v36`. Private receipts: `data/benchmarks/2026-10-29-exa-framing-100s/`.

### 2026-10-29 11:20:25 NPT, IFM/K2-Type-0.9B, 18aaca63fe478c92af9716e85c94de28f50d6bfe

| Accuracy | Speed | Ranking accuracy |
|---|---|---|
| N/A — no independent holdout; 2 historical legitimate-site negatives stayed excluded | 92.145 s; 4 completed identity jobs; 0 new businesses and 0 never-before-qualified leads | N/A — 6 empty new rank snapshots, 0 ranked entries and no independent relevance labels |

**Result: failed the fresh-lead bar; controller deadline interrupted.**

Protocol: `live-registry-profiles-v35`. Private receipts:
`data/benchmarks/2026-10-29-registry-profile-100s/`.

### 2026-10-29 11:01:17 NPT, IFM/K2-Type-0.9B, 8e47429d5e09bbbd7cdb743e18728d9e51da1877

| Accuracy | Speed | Ranking accuracy |
|---|---|---|
| N/A — no independent holdout; 2 historical legitimate-site negatives stayed excluded | 78.091 s; 4 completed identity jobs; 0 new businesses and 0 never-before-qualified leads | N/A — 10 empty new rank snapshots, 0 ranked entries and no independent relevance labels |

**Result: failed the fresh-lead bar.**

Protocol: `live-exa-discovery-v34`. Private receipts:
`data/benchmarks/2026-10-29-exa-discovery-100s/`.

### 2026-10-29 10:49:58 NPT, IFM/K2-Type-0.9B, 221dde32d6ddd77b0e37d409295b0c6fa7ce8a8c

| Accuracy | Speed | Ranking accuracy |
|---|---|---|
| N/A — no independent holdout; 2 historical legitimate-site negatives stayed excluded | 53.461 s; 4 completed identity jobs; 0 new businesses and 0 never-before-qualified leads | N/A — 10 empty new rank snapshots, 0 ranked entries and no independent relevance labels |

**Result: failed the fresh-lead bar.**

Protocol: `live-fresh-publishers-v33`. Private receipts:
`data/benchmarks/2026-10-29-fresh-publishers-100s/`.

### 2026-10-29 10:29:30 NPT, IFM/K2-Type-0.9B, 7dcf9cce6953ad9889af8a2938e08fb3fddfd148

| Accuracy | Speed | Ranking accuracy |
|---|---|---|
| N/A — no independently labelled holdout; 2 historical legitimate-site negatives stayed excluded | 91.912 s; 7 completed identity jobs; 629 additional source records; 0 new businesses and 0 never-before-qualified leads | N/A — 4 empty new rank snapshots, 0 ranked entries and no independent relevance labels |

**Result: failed the new-lead bar; controller deadline interrupted.**

Protocol: `live-exa-coverage-v32`. Private receipts:
`data/benchmarks/2026-10-29-exa-coverage-100s/`.

### 2026-10-29 09:15:34 NPT, IFM/K2-Type-0.9B, b18775da85dd13e49cd70fbc4aeaca67e9a085db

| Accuracy | Speed | Ranking accuracy |
|---|---|---|
| N/A — no independently labelled holdout; 2 historical working-site negatives stayed excluded | 60.334 s; 8 controller batches completed; 1 completed identity job; 0 new businesses and 0 new distinct qualified leads | N/A — 10 empty rank snapshots, 0 ranked entries and no independent relevance labels |

**Result: completed the configured controller run, but failed the new-lead bar.**

Protocol: `live-name-formatting-v31`. Private receipts:
`data/benchmarks/2026-10-29-name-formatting-100s/`.

### 2026-10-29 01:46:52 NPT, IFM/K2-Type-0.9B, 7b4ffadb2689bfcf7b053c69aac8751279c9cd99

| Accuracy | Speed | Ranking accuracy |
|---|---|---|
| N/A — no independently labelled holdout; 2 historical working-site negatives stayed excluded | 91.212 s; 3 completed identity jobs; 0 new businesses and 0 new distinct qualified leads | N/A — 0 ranked entries and no independent ordered relevance labels |

**Result: failed the new-lead bar; controller deadline interrupted.**

Protocol: `live-provider-cooldowns-v30`. Private receipts:
`data/benchmarks/2026-10-29-provider-cooldowns-100s/`.

### 2026-10-29 01:23:57 NPT, IFM/K2-Type-0.9B, 8e065fdbf1c7e7edcd4c2d592103b9c1c22f136e

| Accuracy | Speed | Ranking accuracy |
|---|---|---|
| N/A — no independent held-out labels; 2 historical working-site negatives stayed excluded | 91.273 s; 3 completed identity jobs; 0 new businesses and 0 new distinct qualified leads | N/A — 0 K2-ranked entries; no independent ordered relevance labels |

**Result: failed the new-lead bar; controller deadline interrupted.**

Protocol: `live-capture-selection-v29`. Private receipts:
`data/benchmarks/2026-10-29-capture-selection-100s/`.

### 2026-10-29 00:47:53 NPT, IFM/K2-Type-0.9B, 021a4c6cf91a7ab743e0ec8063c23f1eefa66a1f

| Accuracy | Speed | Ranking accuracy |
|---|---|---|
| N/A — no independent held-out labels; 2 historical working-site negatives stayed excluded | 91.313 s; 4 completed identity jobs; 0 new businesses and 0 new distinct qualified leads | N/A — 0 K2-ranked entries; no independent ordered relevance labels |

**Result: failed the new-lead bar; controller deadline interrupted.**

Protocol: `live-capture-retries-v28`. Private receipts:
`data/benchmarks/2026-10-29-capture-retries-100s/`.

### 2026-10-29 00:22:41 NPT, IFM/K2-Type-0.9B, 2b89075eaff68f49bd88cd1719fc99b7d92c5a2e

| Accuracy | Speed | Ranking accuracy |
|---|---|---|
| N/A — no independent held-out labels; 2 historical working-site negatives stayed excluded | 33.792 s; 2 completed identity jobs; 0 new businesses and 0 new distinct qualified leads | N/A — 0 K2-ranked entries; no independent ordered relevance labels |

**Result: failed lead yield and incomplete controller cycle.**

Protocol: `live-independent-coverage-v27`. Private receipts:
`data/benchmarks/2026-10-29-independent-coverage-100s/`.

### 2026-10-28 20:57:46 NPT, IFM/K2-Type-0.9B, 731765be026b5dbdf8c3c8f2210a68dde504d91e

| Accuracy | Speed | Ranking accuracy |
|---|---|---|
| N/A — no independent held-out labels; 2 historical working-site negatives stayed excluded | 68.924 s; 1 completed identity job; 0 new businesses and 0 new distinct qualified leads | N/A — 0 K2-ranked entries; no independent ordered relevance labels |

**Result: failed the new-lead bar.**

Protocol: `live-directory-research-v26`. Private receipts:
`data/benchmarks/2026-10-28-directory-research-100s/`,
`data/benchmarks/2026-10-28-directory-research-linear-100s/`.

### 2026-10-27 05:31:11 NPT, IFM/K2-Type-0.9B, 12d96d8bb33eb36a98c1b066e074910efb243e30

| Accuracy | Speed | Ranking accuracy |
|---|---|---|
| N/A — no independent held-out labels; 2 historical working-site negatives stayed excluded | 90.919 s; 8 completed identity jobs; 0 new businesses and 0 new distinct qualified leads | N/A — 0 K2-ranked entries; no independent ordered relevance labels |

**Result: failed the new-lead bar.**

Protocol: `live-domain-ceiling-v24`. Private receipts:
`data/benchmarks/2026-10-27-domain-ceiling-100s/`.

### 2026-10-27 04:51:41 NPT, IFM/K2-Type-0.9B, 3916ee3235c05aaff041fda3f3f9c3b5df7489c8 — ready-work drain and provider fallback

| Accuracy | Speed | Ranking accuracy |
|---|---|---|
| N/A — no independent frozen held-out labels; 2 known negative sanity cases stayed excluded | 90.901 s; 5 identity jobs completed; 0 new distinct qualified leads | N/A — 0 K2-ranked entries; 6 existing evidence-prioritized reviews |

**Result: new-lead yield and model ranking still fail.**

Protocol: `live-ready-drain-v23`. Private receipts: `data/benchmarks/2026-10-27-ready-drain-100s/`.

### 2026-10-27 04:23:32 NPT, IFM/K2-Type-0.9B, 3656e0943e964762a4cdd682994fb7a32bbd842e — plant intake and queue progress

| Accuracy | Speed | Ranking accuracy |
|---|---|---|
| N/A — no independent frozen labels | 72.422 s; 456 new establishment records; 0 new distinct qualified leads | N/A — 0 K2-ranked entries; 6 current evidence-prioritized reviews |

**Result: fresh acquisition works; useful new-lead throughput and model ranking still fail this
window.**

Protocol: `live-plant-intake-v22`. Private receipts:
`data/benchmarks/2026-10-27-plant-intake-100s/`.

### 2026-10-26 12:38:01 NPT, IFM/K2-Type-0.9B, 311eff8410fa4189ffeda8d67d2092367a6f0acc — evidence review priority

| Accuracy | Speed | Ranking accuracy |
|---|---|---|
| N/A — no independent frozen labels | 38.378 s; 9 current prioritized reviews; 0 new distinct leads or businesses | N/A — evidence priority is a declared rule; 0 K2-ranked entries |

**Result: the qualified review queue has a usable proof-bound order; new-lead throughput and model
ranking still fail this window.**

Protocol: `live-review-priority-v21`. Private receipts:
`data/benchmarks/2026-10-26-review-priority-100s/`.

### 2026-10-26 12:04:35 NPT, IFM/K2-Type-0.9B, 93a224840806311aa109778f9ff94ccb46651d8e — scoped third-party profiles

| Accuracy | Speed | Ranking accuracy |
|---|---|---|
| N/A — source corroboration is not held-out accuracy | 47.926 s; 2 new distinct qualified review leads; 0 new businesses | N/A — 0 ranked businesses and no independent relevance labels |

**Result: this window passes the primary nonzero useful-lead bar; model ranking still fails.**

Protocol: `live-scoped-profiles-v20`. Private receipts:
`data/benchmarks/2026-10-26-scoped-profiles-100s/`.

### 2026-10-26 11:42:15 NPT, IFM/K2-Type-0.9B, 92cb69517dc9b7759c6b71533d3412cbecc70be4 — preserved directory discovery URLs

| Accuracy | Speed | Ranking accuracy |
|---|---|---|
| N/A — no independent held-out labels | 39.357 s; 4 identity jobs; 0 new businesses or distinct useful leads | N/A — 0 ranked businesses and no independent relevance labels |

**Result: lead yield and ranking still fail.**

Protocol: `live-directory-handoff-v19`. Private receipts:
`data/benchmarks/2026-10-26-directory-handoff-100s/`.

### 2026-10-26 11:08:46 NPT, IFM/K2-Type-0.9B, 3b79b0d22a043687e4dedbc12295d9c626531801

| Accuracy | Speed | Ranking accuracy |
|---|---|---|
| N/A — no independent held-out labels | 67.453 s; 4 completed identity jobs; 0 new businesses or distinct useful leads | N/A — 0 ranked entries and no independent relevance labels |

**Result: website-discovery counterevidence is improved; lead yield and ranking still fail.**

Protocol: `live-directory-site-hints-v18`. Private receipts:
`data/benchmarks/2026-10-26-site-hints-100s/`.

### 2026-10-26 10:31:43 NPT, IFM/K2-Type-0.9B, 1ce7cd4a8e4361991657f4e0106009a8ac0dab01

| Accuracy | Speed | Ranking accuracy |
|---|---|---|
| N/A — no independent held-out labels | 74.246 s; 5 completed identity jobs; 0 new businesses or distinct useful leads | N/A — 0 ranked entries and no independent relevance labels |

**Result: lead yield and ranking still fail.**

Protocol: `live-provider-backoff-v17`. Private receipts:
`data/benchmarks/2026-10-26-provider-backoff-100s/`.

### 2026-10-26 10:20:55 NPT, IFM/K2-Type-0.9B, e733407605e017b3365516f05c6dfe5628384ca4

| Accuracy | Speed | Ranking accuracy |
|---|---|---|
| N/A — no independent held-out labels | 74.423 s; 5 completed identity jobs; 0 new businesses or distinct useful leads | N/A — 0 ranked entries and no independent relevance labels |

**Result: the authorized allowance increase is applied, but useful yield and ranking still fail.**

Protocol: `live-continuous-allowance-v16`. Private receipts:
`data/benchmarks/2026-10-26-continuous-allowance-100s/`.

### 2026-10-26 04:28:03 NPT, IFM/K2-Type-0.9B, 5221f7a9ac47b3ceb7e6e43c292295938abf89e9

| Accuracy | Speed | Ranking accuracy |
|---|---|---|
| N/A — no independent held-out labels | 9.730 s; 0 new businesses or distinct useful leads; 2 retained identity assessments and 2 real K2 responses | N/A — 0 ranked entries and no independent relevance labels |

**Result: the new bounded-search transport is deployed; lead yield and ranking still fail.**

Protocol: `live-bounded-search-v15`. Private receipts:
`data/benchmarks/2026-10-26-bounded-search-100s/`.

### 2026-10-26 03:07:55 NPT, IFM/K2-Type-0.9B, 58fc61ba9f684101260d4aefb64fde752dc415f1

| Accuracy | Speed | Ranking accuracy |
|---|---|---|
| N/A — no independent held-out labels | 8.702 s; 2 retained identity assessments and 2 real K2 responses; 0 new businesses or distinct leads | N/A — 0 ranked entries and no independent relevance labels |

**Result: faster retained-work execution; useful-yield and ranking bars still fail.**

Protocol: `live-gap-query-rotation-v14`. Private receipts:
`data/benchmarks/2026-10-26-query-rotation-100s/`.

### 2026-10-26 02:40:32 NPT, IFM/K2-Type-0.9B, 8bf83c95e460fc8a2ce9c8bc60dcbbda5aa8069f

| Accuracy | Speed | Ranking accuracy |
|---|---|---|
| N/A — no independent held-out labels | 17.821 s for the normal controller; 0 new businesses and 0 new distinct leads | N/A — 0 ranked entries and no independent ordered relevance labels |

**Result: the directory-to-model handoff runs, but the useful-yield and ranking bars still fail.**

Protocol: `live-retained-directory-score-v13`. Private receipts:
`data/benchmarks/2026-10-26-directory-score-100s/`.

### 2026-10-25 21:50:11 NPT, IFM/K2-Type-0.9B, c47f661caaf3ce8841052205526f614a2f5ec850

| Accuracy | Speed | Ranking accuracy |
|---|---|---|
| N/A — no independent human-labelled holdout; the new candidate's literal field and registry match were source-checked | 91.387 s; first new useful review lead at 27.681 s; 1 new distinct website-gap lead | N/A — 4 empty ranking publications, 0 ranked entries |

**Result: passes the primary new-lead bar; model ranking and new-cohort full-cycle acceptance remain
incomplete.**

Protocol: `live-gap-first-controller-v12`. Private receipts:
`data/benchmarks/2026-10-25-gap-first-100s/`.

### 2026-10-25 20:54:24 NPT, IFM/K2-Type-0.9B, 51c5c2cc28f11608dace316375794b9b03c3f26a

| Accuracy | Speed | Ranking accuracy |
|---|---|---|
| N/A — no frozen independent labels | 90.995 s; 59 new businesses, 28 first-time identity assessments, 0 new distinct useful leads | N/A — 6 published empty ranking runs, 0 new ranked entries |

**Result: more real inputs reached assessment; useful-lead yield still fails.**

Protocol: `live-registry-hostname-controller-v11`. Private receipts:
`data/benchmarks/2026-10-25-registry-hostnames-100s/`.

### 2026-10-25 20:45:29 NPT, IFM/K2-Type-0.9B, 8f59cf4562a52f4a3df4bc73dc71161057eb18ed

| Accuracy | Speed | Ranking accuracy |
|---|---|---|
| N/A — no frozen independent labels | 61.959 s; 3 identity jobs, 20 completed K2 assessments, 0 new useful leads | N/A — 10 published empty ranking runs, 0 new ranked entries |

**Result: model processing restored; useful-lead yield still fails.**

Protocol: `live-model-ready-controller-v10`. Private receipts:
`data/benchmarks/2026-10-25-model-restored-controller-100s/`.

### 2026-10-25 20:34:42 NPT, IFM/K2-Type-0.9B, 10c6bd2bf90d005c499a84743fc1d3f27add783a

| Accuracy | Speed | Ranking accuracy |
|---|---|---|
| N/A — no frozen independent labels | 41.125 s; 231 new businesses, 0 new useful leads | N/A — 0 new ranked entries and no relevance labels |

**Result: fails useful-lead yield.**

Private receipts: `data/benchmarks/2026-10-25-licensed-business-intake-100s-r3/`.

### 2026-10-25 20:31:15 NPT, IFM/K2-Type-0.9B, 55f945769e27b04d7ecc27a3489bef71c0b02544

| Accuracy | Speed | Ranking accuracy |
|---|---|---|
| N/A — no frozen independent labels | 53.606 s; 0 new businesses, 0 new useful leads | N/A — 0 new ranked entries and no relevance labels |

**Result: fails useful-lead yield.**

Private receipts: `data/benchmarks/2026-10-25-licensed-business-intake-100s-r2/`.

### 2026-10-25 20:24:03 NPT, IFM/K2-Type-0.9B, dbf32882abc73927f91a4cf6fd20a216d92bcb60

| Accuracy | Speed | Ranking accuracy |
|---|---|---|
| N/A — no frozen independent labels | 40.423 s; 0 new businesses, 0 new useful leads | N/A — 0 new ranked entries and no relevance labels |

**Result: fails useful-lead yield.**

Private receipts: `data/benchmarks/2026-10-25-licensed-business-intake-100s/`.

### 2026-10-25 14:45:29 NPT, IFM/K2-Type-0.9B, 31d0cea7dce61f0f4d380116e63572402069b9dc

| Accuracy | Speed | Ranking accuracy |
|---|---|---|
| N/A — no frozen independent labels | 57.679 s within the 100 s cap; 4 first-time identity checks, 0 new businesses, 0 new useful leads | N/A — 0 new ranked entries and no independent relevance labels |

**Result: fails new useful-lead yield.**

Private receipts: `data/benchmarks/2026-10-25-streamed-controller-100s/`.

### 2026-10-25 14:12:05 NPT, IFM/K2-Type-0.9B, production source 8f15fed311f91efee82e3795df91db4b384aebe5 — continuous observation

| Accuracy | Speed | Ranking accuracy |
|---|---|---|
| N/A — post-discovery source check supports one concrete homepage problem; not a frozen human-labelled holdout | New Lunara Finance review visible **86.573 s after identity enqueue**; model job complete at **126.787 s** | N/A — model decision unknown; no ranked entry |

This is a retrospective latency observation from the automatic running engine, **outside both timed
runs above**. It does not change their zero-new-lead results or establish a prospective
full-pipeline run under 100 seconds. The production research recipe is unchanged from the tested
source commit above.

Private receipts: `data/benchmarks/2026-10-25-fresh-controller-100s/post-run-new-lead.json`.

### 2026-10-25 13:57:46 / 14:00:14 NPT, IFM/K2-Type-0.9B, 8f15fed311f91efee82e3795df91db4b384aebe5

| Accuracy | Speed | Ranking accuracy |
|---|---|---|
| N/A — no independent frozen labels; no new lead to judge | Overlapped batch: **42.089 s**, 4 first-time identity checks; controller cycle: **27.549 s**, 3 first-time identity checks; **0 new useful leads** | N/A — 0 new ranked entries and no independent relevance labels |

These clean-source runs test fresh, balanced intake with the 16 GiB budget and eight-worker cap.
Intake prioritizes never-checked businesses ahead of repeated unresolved work, after expired
concrete-gap refreshes. It interleaves declared websites and phone/search work and accounts for both
lanes already waiting in the bounded queue. The first-time counts compare business IDs against all
pre-baseline identity events; they are identity checks, not K2 assessments or new business imports.

Private receipts: `data/benchmarks/2026-10-25-fresh-intake-100s/`,
`data/benchmarks/2026-10-25-fresh-controller-100s/`.

### 2026-10-25 13:45:46 NPT, IFM/K2-Type-0.9B, 5328bf0b8ad4d220821b9f7e932b4eef43f63b76

| Accuracy | Speed | Ranking accuracy |
|---|---|---|
| N/A — no frozen independent labels | **23.453 s** within 100 s; 3 completed identity results and 8 audits; **0 new useful leads/s** | N/A — 0 new ranked entries and no independent relevance labels |

Clean source; pinned model revision `0648c43e30d20d85b621e3604c397f8af4d5b1de`; same v5 overlap
protocol as above. The 16 GiB concurrency budget admitted eight I/O workers, divided four/four
across research and audits. Acquisition completed in 1.292 seconds and the overlapping batch in
21.500 seconds; the remainder covers snapshots/overhead. All bounded stage commands returned
successfully. Research enqueued 12 current-recipe jobs, completed three (two retained-search hits),
deferred two searches and left nine pending. The queue's actual next deadline was reported. Scoring
had no new model input: **0 K2 calls, 0 new predictions and 0 new ranks**.

Private receipts: `data/benchmarks/2026-10-25-parallel-continuous-100s/`.

### 2026-10-25 13:40:24 / 13:42:02 NPT, IFM/K2-Type-0.9B, 09bc8a4236e59b4b48ac01d6189d2f96cab9aec8

| Accuracy | Speed | Ranking accuracy |
|---|---|---|
| N/A — no frozen independent labels; 0 newly judged businesses | Warm v4: **13.472 s**; overlapped v5: **21.171 s**; both within 100 s; **0 new useful leads** | N/A — 0 new ranked entries and no relevance labels |

Both clean-checkout runs completed their bounded stage commands with `--ram-gb 16 --workers 8`. The
v4 run used the existing 20/40/10/3/22-second allocations and two-business stages: two
retained-search identity results and two audits. It retired 11 obsolete recipe jobs. The v5 run used
20 seconds for acquisition and 75 seconds for one production `run_batch`, overlapping a 12-business
research window with eight audits, delivery and scoring. The research and audit pools each admitted
four workers. Eight audits completed; research completed one unresolved business, deferred three
searches and left 11 jobs pending. Ten evidence artifacts were registered; registration does not
establish ten fresh network measurements.

Private receipts: `data/benchmarks/2026-10-25-parallel-16gb-100s/`,
`data/benchmarks/2026-10-25-parallel-batch-100s/`,
`data/benchmarks/2026-10-25-parallel-batch-100s-r2/`.

### 2026-10-25 12:55:36 NPT, IFM/K2-Type-0.9B, eb6989937d1525a8607280d9aba1e6d4d3979fe3

| Accuracy | Speed | Ranking accuracy |
|---|---|---|
| Post-run source check: 1/1 new directory finding corroborated; held-out accuracy N/A | 28.954 s within 100 s; 1 new lead from retained evidence | N/A — 0 model-ranked entries; the new directory lead has no model rank |

**All five bounded stage commands completed. One new missing-website lead was published.** This
passes the nonzero new-lead check for this run; ranking quality and a newly imported cohort remain
unproven. One score job was still pending at the final snapshot.

Private receipts: `data/benchmarks/2026-10-25-explicit-directory-100s/`.

### 2026-10-25 11:56:33 NPT, IFM/K2-Type-0.9B, 5f00d37fb9a91af356385b95c198c9e18938f1be

| Accuracy | Speed | Ranking accuracy |
|---|---|---|
| N/A — no frozen independent labels | 21.761 s within 100 s; 0 new businesses/s | N/A — 0 ranked entries and no independent relevance labels |

**Partial run: identity research reached its 15-second stage allocation. No new useful-lead yield
demonstrated.** Businesses: 1,390 → 1,390. Current leads: 2 → 2, both existing placeholder
homepages. New distinct leads: 0. Missing-website findings: 0. New predictions: 0. One empty ranking
was published; it is not a good ranked result. Reported new K2 calls: 1; completed assessments with
retained model responses: 2. Assessment counts do not imply the same number of fresh calls.

Private receipts: `data/benchmarks/2026-10-25-presence-v3-100s/`.

### 2026-10-25 11:53:44 NPT, IFM/K2-Type-0.9B, e53cdcf14f3a3752a09bffc60ff01d3f3b88ae4b

| Accuracy | Speed | Ranking accuracy |
|---|---|---|
| N/A — no frozen independent labels | 12.339 s within 100 s; 0 new businesses/s | N/A — 0 ranked entries and no independent relevance labels |

**All five bounded stage attempts completed. No new useful-lead yield demonstrated.** Businesses:
1,390 → 1,390. Current leads: 2 → 2, both existing placeholder homepages. New distinct leads: 0.
Missing-website findings: 0. New predictions: 0. One empty ranking was published; it is not a good
ranked result. Reported new K2 calls: 2; completed assessments with retained model responses: 2.
Assessment counts do not imply the same number of fresh calls.

Private receipts: `data/benchmarks/2026-10-25-presence-v2-100s/`.

### 2026-10-25 11:50:21 NPT, IFM/K2-Type-0.9B, bafad0824a3a741a610aab1dc6bc1bcbcec456bd

| Accuracy | Speed | Ranking accuracy |
|---|---|---|
| N/A — no frozen independent labels | 22.357 s within 100 s; 0 new businesses/s | N/A — 0 ranked entries and no independent relevance labels |

**All five bounded stage attempts completed. No new useful-lead yield demonstrated.** Businesses:
1,390 → 1,390. Current leads: 2 → 2, both existing placeholder homepages. New distinct leads: 0.
Missing-website findings: 0. New predictions: 0. One empty ranking was published; it is not a good
ranked result. Reported new K2 calls: 2; completed assessments with retained model responses: 2.
Assessment counts do not imply the same number of fresh calls.

Private receipts: `data/benchmarks/2026-10-25-presence-100s/`.

### 2026-10-25 11:13:31 NPT, IFM/K2-Type-0.9B, 936230196e8eb4a5b1304d28dd1a4065884eac50

| Accuracy | Speed | Ranking accuracy |
|---|---|---|
| N/A — no independent labelled holdout; the two existing homepage problems remain supported | **18.604 s; 2 current website-gap leads; 0 new distinct leads; 2 fresh K2 responses** | N/A — 0 model-ranked entries |

All five bounded stage attempts completed. Acquisition took 2.148 s, identity 6.119 s, audits 0.484
s, qualification 0.429 s, and score/rank 8.867 s. Businesses and source records did not increase;
two evidence artifacts and an empty ranking run were added. The scoring queue drained. The two new
responses in the timer were unknown website-repair assessments. Four assessments in the stage
summary include two earlier creation assessments; they are not four new responses.

Private receipts: `data/benchmarks/2026-10-25-build-service-100s/`.

### 2026-10-25 10:59:19 NPT, IFM/K2-Type-0.9B, ee42b93b4af64014c75d114728da7cfd5453f14a

| Accuracy | Speed | Ranking accuracy |
|---|---|---|
| N/A — no independent labelled holdout | **48.472 s; 2 current website-gap leads; 0 new distinct leads; 2 fresh K2 responses** | N/A — 0 model-ranked entries |

**Partial run:** the website-audit stage exceeded its 18-second allocation. The other four stages
completed, and the driver attempted every stage within the 100-second cap. This is not a
fresh-cohort end-to-end success. Identity research corroborated two further sites, but neither
became a new problem-backed lead.

Private receipts: `data/benchmarks/2026-10-25-continuous-refresh-100s/`.

### 2026-10-25 10:05:56 NPT, IFM/K2-Type-0.9B, 8892dfe0c2eda336b123c4cc135baaf2538d05bc

| Accuracy | Speed | Ranking accuracy |
|---|---|---|
| N/A — independent service-need/lead-quality holdout absent; 2 first-party placeholder problems supported and separately inspected | **13.989 s; 2 current problem-backed leads; 2 fresh K2 responses**; 0 new distinct businesses/leads | N/A — 0 model-ranked entries; alphabetical build-lead order has no commercial ranking meaning |

**Nonzero concrete-problem list, with all five bounded stage attempts completed.** The stricter
website-readiness policy v2 admits short, corroborated placeholder homepages with no product/service
route, form, app control or embedded product. Hidden navigation, fragment routes and operating
alternatives exclude admission. A missing directory field, failed fetch or inconclusive search never
proves that an existing business has no website or digital presence. Buying intent stays unknown;
these findings establish a website gap, not a sale or supplier request.

Private receipts: `data/benchmarks/2026-10-25-concrete-gap-100s/`.

### 2026-10-25 09:57:49 NPT, IFM/K2-Type-0.9B, 475531d972f3e83b8eee649a01587f917e36a591

| Accuracy | Speed | Ranking accuracy |
|---|---|---|
| N/A — no independent holdout; current evidence-gap leads retained | **54.255 s; 2 current leads, 0 new distinct leads**; 1 retained K2 response | N/A — 0 model-ranked entries |

The admission fix held oversized evidence before queueing. Acquisition completed in 30.697 s;
identity hit its 15 s cap; audit took 0.729 s, qualification 0.513 s, and scoring/ranking 6.742 s.
Thus this run had incomplete stage coverage. Businesses stayed at 1,390; source records at 3,277;
artifacts at 3,470; visible leads stayed at 2. Two score jobs completed, including **1 genuine K2
response**. The new assessment was unknown, with no prediction or ranked entry admitted. Ranking
runs 27→28 added another empty run. One score job remained pending. Private raw report/driver:
`data/benchmarks/2026-10-25-scorable-leads-100s/`.

Private receipts: `data/benchmarks/2026-10-25-scorable-leads-100s/`.

### 2026-10-25 09:48:56 NPT, IFM/K2-Type-0.9B, 7a687fc3ac4f6189056b72c2a4adb6d6dca05305

| Accuracy | Speed | Ranking accuracy |
|---|---|---|
| N/A — no independent labelled holdout; both returned homepages were separately inspected as a development check | **6.850 s; 2 newly visible website-build leads** from retained real captures; 0 new imported businesses | N/A — 0 model-ranked entries; build leads have a deterministic name ordering |

This was the first nonzero visible lead yield: two corroborated businesses with explicit placeholder
homepages. Captures predated the timer; reviewing them did not renew their timestamps. Both
businesses already existed in the corpus, but had not appeared as leads. Buying intent and
commercial worth remain unknown.

Private receipts: `data/benchmarks/2026-10-25-useful-leads-100s/`.

### 2026-10-25 08:26:51 NPT, IFM/K2-Type-0.9B, 407cbc1d0b395a1ce86c7c1bc84bb267bf460800

| Accuracy | Speed | Ranking accuracy |
|---|---|---|
| N/A — no independent labelled holdout; 0 businesses independently judged | 17.392 s within the 100 s cap; 0 new businesses/s; 2 score jobs completed with retained K2 responses | N/A — 0 ranked entries and no independent relevance labels |

**Result: all five bounded stage attempts completed, including the production K2-to-rank handoff.
Useful yield remains unproven.**

Private receipts: `data/benchmarks/2026-10-25-connected-100s/`.

### 2026-10-25 01:39:12 NPT, IFM/K2-Type-0.9B, 500ef7934781bd3dc72d9bf149e36364c219e57a

| Accuracy | Speed | Ranking accuracy |
|---|---|---|
| N/A — no independent labelled holdout; 0 businesses independently judged | 61.459 seconds within a 100-second cap; 0 new businesses/s; 1 completed identity job; 5 audit events | N/A — 0 ranked entries produced and no independent relevance labels |

**Result: incomplete end-to-end pipeline.**

Private receipts: `data/benchmarks/2026-10-25-first-100s/`.

## Prompt for the next benchmark

```text
Benchmark Bizdar's real pipeline within 100 seconds. Prioritize useful leads:
zero new qualified leads is failure. Use normal configured sources and guards.

Before timing, freeze the protocol, cohort, qualification policies, development
exclusions, model/revision, tested full commit and dirty state. Record RAM/workers,
provider availability, remaining SQL budgets, Exa quota and domain-page counters.
Pause the owned background engine and verify stopped status. Restore it in finally
and verify a fresh matching heartbeat; preparation/restoration are outside timing.

Use a monotonic deadline covering baseline, actual pipeline work and final snapshot.
Exercise acquisition/ingestion, identity, website checks, qualification, K2 assessment
and rank publication. Reserve time for final persistence. Record stage completion,
interruptions and errors even with exit code zero. A partial run cannot pass full
pipeline acceptance. Track whether newly acquired businesses reach downstream stages.

Preserve source policy, spending, provider holds, rate limits, storage checks,
lease fences, original capture age and expiry. Do not reset quotas, seed businesses,
manually select websites, synthesize search results, copy predictions, or use paid
providers/signups. Count cached work, local attempts, funded requests and retained
model responses separately. Report missing counters as N/A, not zero.

Snapshot before/after: businesses, source records, identity completions, audits,
current/lost findings by problem type, first-ever distinct qualified leads from any
inventory, strict new-import-cohort leads, predictions, saved ranks and entries.
Deduplicate historical qualified business/account/domain/phone aliases and exclude
development recoveries. Leads must still qualify at the final snapshot. Do not count
outside-window work, raw imports, old reviews or empty ranks as fresh useful output.

Check concrete source evidence and counterevidence. A missing registry website field
or failed search is not absence. Missing-website proof requires current independent
coverage and all raw company-site counterevidence checks. Working customer routes
hold repair qualification. Keep review priority separate from model ranking.

For accuracy, use a frozen independently labelled sample with useful positives and
legitimate-site negatives. Report n, TP/FP/TN/FN, precision, recall and accuracy.
For ranking use independent relevance labels on the same pool and report NDCG@10,
precision@10 and list size. Without labels/outputs, write N/A and why. Development
regressions and later source corroboration are not held-out accuracy.

Append:
DATE/TIME NPT, Model, full tested commit hash
| Accuracy | Speed | Ranking accuracy |
|---|---|---|
| measured value or N/A with reason | elapsed time and fresh-lead throughput | measured value or N/A with reason |

Include brief stage outcomes, new business/qualified/ranked counts, failed acceptance
criteria, cache/protocol changes and private receipt directory. Keep failed attempts.
Publish aggregate results only. Preserve previous summaries; do not inflate success.
```
