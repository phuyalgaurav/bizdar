# Delivery milestones and acceptance gates

## Sequencing

Implement the complete automatic source-discovery → acquisition → evidence → ranking workflow, then improve prediction as labels mature. A file importer plus workbench does not meet the product requirement. The current task creates documentation only. Do not treat a plan, mock, synthetic benchmark, or empty database as a production delivery.

Indicative implementation effort is 6–10 focused developer weeks for an autonomous acquisition pilot if dependencies/hardware cooperate. This is an unmeasured planning estimate, revised to include catalog discovery and automatic mappings. Novel portal support, model portability, access constraints, and evaluation can extend it. Commercial validation takes additional calendar time, including the defined 90-day payment windows. Stage gates take precedence over dates.

## M0 — Decisions and feasibility, approximately 2–4 working days

Owner roles: operator + engineer, potentially the same person.

Deliverables: selected existing hardware; default international service mission; two offer definitions; multiple independent catalog roots with tested response shapes; reusable source-policy rules; pinned model/runtime manifests; automatic market-selection defaults; discovery benchmark and 200-business audit sampling plans. The product must not require the user to locate datasets, pick cities, or label every imported row.

First technical spike: load K2's decision path on available compatible hardware, or document CPU/MPS work required. Compare feasible local GLiNER and Laya baselines without buying compute. Measure memory and request behavior, not just model-load success. Verify K2 adapter precision and confidence semantics.

Exit: no unresolved billable dependency, a feasible local inference path, reachable public catalog mechanisms, and a defined service mission. A successful metadata probe does not establish a usable dataset. If K2 cannot run at $0 on existing resources, retain it as pending and explicitly label the feasible alternate model.

## M1 — Autonomous source acquisition and evidence, approximately 2–3 weeks

Implement mission/run/catalog/dataset/distribution/mapping/frontier storage, the Go bounded fetcher, STAC and CKAN adapters, DCAT/structured-link discovery, automatic query planning, policy gates, sampled granularity checks, declarative mapping validation, and resumable ingestion. Add reversible identity resolution and business enrichment. Begin with round-robin scheduling; test adaptive scheduling against it after usable yield can be measured. Target 1,000–5,000 automatically discovered locations across selected cells, subject to measured coverage and resource limits.

Exit: an empty business database acquires usable entities without a user file, dataset URL, dataset ID, or mapping intervention. Find previously unspecified datasets from two publishers and traverse to a new catalog through recorded links. Aggregate-only tables, ambiguous rights, dead roots, and schema drift are isolated while other sources continue. Ingestion replay is idempotent; domains have identity evidence; jobs recover; blocked access stays unknown; backup/restore succeeds. Publish autonomous completion, yield/resource metrics, and independent quality audits with intervals and unresolved counts.

## M2 — Need decisions and provisional ranking, approximately 1–2 weeks

Build versioned features, compact evidence packets, candidate adapters, manual correction/labels, service opportunities, and immutable rank snapshots. Implement Need and Sales priority views with their maturity states. Add unique deterministic ranks without altering the underlying scores.

Exit: a fresh bootstrap reaches an automatically generated provisional shortlist without per-record review. An operator can trace every top-ranked claim to evidence, inspect counter-evidence, and see unknowns. Constant-output, missing-data, option-order, and model failure cases are caught. Rank publication is atomic and old snapshots paginate consistently. This completes the first end-to-end autonomous discovery acceptance demonstration.

## M3 — Reviewed commercial pilot, approximately 1 week to prepare

Implement contact eligibility, suppression, draft/review/export, outcome events, payments, and time/cost logging. Prepare the 50–100-contact feasibility experiment. Actual outreach is a later operator-authorized activity, not part of the documentation or technical fixture tests.

Exit: no action bypasses policy/suppression; all attempts reference offer/campaign and evidence; payments and costs are independently recordable; a complete researched → reviewed → attempted → outcome workflow is demonstrated with clearly identified test records and then a permitted live pilot.

## M4 — Learned need model and Laya comparison, approximately 1–2 weeks after labels

Finalize the independent label corpus and grouped/temporal splits. Evaluate K2, GLiNER, fair Laya baselines, tabular-only, and combined models. Fit calibration on its own slice. Conduct per-language/sector evaluation and runtime profiling.

Exit: publish a reproducible evaluation report; promote only when predeclared quality/resource gates pass. “Inconclusive” is an acceptable evidence outcome but is not “better than Laya.” Do not use the vendor benchmark as a substitute.

## M5 — Cash-priority model, after enough matured outcomes

Train and validate the outcome model, conditional contribution estimates, and capacity allocator. Review censored outcomes, selection bias, subgroup sparsity, and economic assumptions. Run a prospective policy comparison sized for the chosen effect/metric.

Exit: valid probabilities improve held-out scoring/calibration; commercial ordering improves useful realized outcomes at comparable effort; delivery commitments and refunds are included. Until this gate passes, commercial scores remain explicitly provisional/scenario-based.

## M6 — Expand deliberately

The planner widens research coverage automatically within configured service, language, and resource limits, testing one new dimension at a time. Unsupported languages/services require model/product validation before activation. Contact-policy and economic gates still apply before sales activity. Increase worker/resource limits only after measuring the bottleneck. Reuse source adapters and generic mappings rather than hand-onboarding each dataset.

## Prioritized implementation backlog

| ID | Work item | Depends on | Done when |
|---|---|---|---|
| B01 | Runtime/model feasibility and license manifest | M0 hardware | Exact revisions load and relevant outputs are verified locally |
| B02 | PostgreSQL migrations/roles/backups | M0 | Restore drill and schema integrity checks pass |
| B03 | Autonomous catalog discovery, admission, mappings, and ingestion | B01/B02/B05 | STAC/CKAN/DCAT paths find new datasets/catalogs; no per-dataset input; invalid candidates isolated; replay stable |
| B04 | Identity and official-domain resolution | B03 | Representative labeled precision audit passes |
| B05 | Go bounded fetcher and shared host/global budgets | B02 | Retry, block, SSRF, resource reservations, and crash cases behave correctly |
| B06 | Evidence viewer and corrections | B04/B05 | Operator can resolve identity/claim mistakes with audit history |
| B07 | Versioned features and System 1 adapters | B01/B05 | Identical fixtures have validated distributions and evidence references |
| B08 | Service need and provisional ranks | B06/B07 | Automatic fresh-start shortlist, unique positions, honest unknowns, reproducible snapshots |
| B09 | Eligibility/suppression/outcome ledger | B02/B06 | Opt-out survives old lists, reimports, and restore |
| B10 | Offers, draft review, and cost tracking | B08/B09 | Complete operator sales workflow without automatic sending |
| B11 | Labeling and model evaluation harness | B06/B07 | Locked datasets, fair baselines, intervals, and report artifacts |
| B12 | Learned cash priority and capacity selection | B10/B11 + matured outcomes | Prospective commercial validation supports adoption |
| B13 | Coverage planner and adaptive source scheduling | B03/B04 | Novel entity feedback, delayed rewards, exploration, and refresh measured against round-robin |
| B14 | Discovery replay and live-bootstrap benchmark | B03/B04/B08 | Held-out sources, automatic mappings, source outages, bounded cost, and no-dataset-input acceptance pass |

## Verification strategy

Use meaningful tests at boundaries: catalog graph/cursor fixtures; source-policy and row-granularity checks; declarative mapping/schema drift; domain identity cases; concurrent job/budget reservations; database uniqueness and rank publication; temporal feature snapshots; malformed model output; raw versus rounded probability preservation; suppression rechecks; and payment reversal/censoring. Add end-to-end local fixtures, then a permitted live bootstrap with no supplied datasets. Network tests must have request, byte, and time budgets.

Measure live identity and evidence correctness independently of unit tests. Measure actual inference latency independently of mocked adapters. Measure sales and payment results independently of generated explanations. The first production pilot must include the operator performing a real workflow, not merely viewing an HTTP 200 page.

## Release checklist

- Fresh database reaches a useful shortlist with no user-provided datasets, URLs, IDs, or mapping edits.
- New datasets and linked catalogs are discovered; source failures do not force manual replacement.
- Source-yield/mapping benchmarks include held-out publishers, aggregate negatives, and resource costs.
- Data coverage and unresolved records documented; no national/global completeness claim.
- Exact model/runtime/config versions and calibration scope recorded.
- Independent top-lead and random-sample evidence audits pass; automatic operation does not wait for review of every lead.
- Unique rank positions and tie semantics verified.
- No required paid service, hidden trial dependency, or purchase fallback.
- Suppressions, contact policies, and source permissions enforced.
- Resource caps, failure alerts, rollback, and restored backups demonstrated.
- Commercial reports separate forecasts, quoted revenue, collected cash, and contribution.
- Remaining limitations appear in the operator UI and release notes where relevant.

No milestone is marked complete by this documentation. The plan is ready to guide implementation; the system is not yet built.
