# System 1 model selection and serving plan

## Selected runtime model

**Use IFM/K2-Type-0.9B for runtime model decisions.** The user explicitly selected it on 16 October 2026. Keep its typed decision path behind a versioned adapter, with hardware correctness and domain evaluation as release gates. Selection is confirmed; accuracy and superiority over Laya remain empirical questions.

The publisher describes a non-generative typed decision model, with 1.08B stored parameters including an unused language-model head. It declares Apache-2.0, reports 176/231 correct on public JevBench, and gives H200 timings of 27 ms p50 / 60 ms p95. Training code/data are not released. The published checkpoint is English-tagged. These are publisher claims, not locally reproduced measurements. [K2-Type card](https://huggingface.co/IFM/K2-Type-0.9B)

“Open” here means published weights and inference code under the declared license; it does not imply a fully reproducible training corpus. Preserve the revision and model-card license declaration at installation, along with all bundled notices.

**Implementation update, 20 October 2026:** the [Person B runtime](../implementation/person-b-intelligence-status.md) now loads the pinned decision path on this Mac using MPS FP32, preserves raw distributions, serves a private typed endpoint, and consumes score jobs. Its [synthetic hardware report](../evaluation/reports/k2-mps-runtime-smoke-2026-10-20.json) includes one-case CPU/MPS parity and question-isolation checks. This verifies local execution on development hardware; domain accuracy, Laya superiority and deployment sizing remain open.

## Source inspection that affects implementation

The release was inspected at `0648c43e30d20d85b621e3604c397f8af4d5b1de`. Its server explicitly calls CUDA, uses CUDA autocast/synchronization, and rounds returned probabilities to four decimals. Its choice `confidence` is a chance-adjusted quantity, not simply the winning probability. The decision path bypasses the language-model head. [Server source](https://huggingface.co/IFM/K2-Type-0.9B/blob/0648c43e30d20d85b621e3604c397f8af4d5b1de/jev/serve.py), [model source](https://huggingface.co/IFM/K2-Type-0.9B/blob/0648c43e30d20d85b621e3604c397f8af4d5b1de/jev/model.py)

Consequent Bizdar requirements:

- Use its decision path, not the generic text-generation examples automatically displayed by the hosting site.
- Capture unrounded logits/probabilities in a reviewed local adapter; format numbers only in the UI. This directly avoids avoidable score collisions.
- Calibrate the actual option probabilities. Never interpret the vendor's `confidence` field as a probability that a business will pay.
- Bind inference to loopback, cap requests, serialize/batch within a fixed resource budget, and restrict filesystem/network privileges.
- Review and pin custom model code before allowing `trust_remote_code`; use offline cached artifacts after installation.
- Treat CPU/MPS support as an engineering and parity-test task. The stock server is not a verified Mac deployment.
- Do not assume a GGUF conversion of the base model includes the decision head or its special attention behavior.

The checked decision configuration sets an 8,192-token budget and supports typed `choice`, `score`, and `noul` questions. Bizdar will initially use much shorter packets and a small fixed question schema. [Decision configuration](https://huggingface.co/IFM/K2-Type-0.9B/blob/0648c43e30d20d85b621e3604c397f8af4d5b1de/decision_config.json)

## Candidate set and roles

| Candidate | Planned role | Selection boundary |
|---|---|---|
| K2-Type-0.9B | Selected runtime for supported typed gap/intent/severity and dataset decisions | Hardware feasibility, evidence accuracy, calibration, and Laya comparison remain release gates |
| GLiNER2.5-Decide | Offline English comparison baseline | Publisher results are not Bizdar results; not an automatic runtime fallback |
| GLiNER2.5-multi-Decide | Offline multilingual comparison | Does not enable unsupported runtime languages automatically |
| GLiNER2.5 multi extraction checkpoint | Optional offline extraction experiment | Runtime evidence extraction starts with deterministic parsers and K2 decisions; adding another runtime model requires a separate decision |
| Laya English + multilingual/router | Mandatory fair baseline | Match language, token budgets, question wording, calibration, and training opportunities |
| mmBERT with a task head | Later compact specialist or distillation student | Base encoder is not an off-the-shelf lead scorer; requires labeled domain training |
| CatBoost + logistic baseline | Structured need/outcome fusion | Fast discriminative models consuming evidence decisions and tabular data |
| TabICLv2 | Offline tabular challenger after labels exist | Retain only if it improves quality at an acceptable local memory/time cost |

Sources: [English Decide card](https://huggingface.co/fastino/GLiNER2.5-Decide), [multilingual Decide](https://huggingface.co/fastino/GLiNER2.5-multi-Decide), [GLiNER implementation](https://github.com/fastino-ai/GLiNER2), [mmBERT](https://huggingface.co/jhu-clsp/mmBERT-base), [TabICLv2](https://github.com/soda-inria/tabicl).

Laya's own material reports limitations with zero-shot domain transfer and uncalibrated outputs. Test its documented remedies; a comparison against a misconfigured baseline would not establish superiority. [Laya model card](https://huggingface.co/convaiinnovations/laya), [implementation](https://github.com/LeonaDavinci/laya-system-one)

LiquidAI d1-omni-600M is a recent alternative, but its LFM-specific license is not the same as Apache/MIT. It is excluded from the strict permissive-license baseline pending a separate terms review. TabPFN-2.5 is also an optional research comparison, not a required free commercial dependency. [d1 model card](https://huggingface.co/LiquidAI/d1-omni-600M), [TabPFN card](https://huggingface.co/Prior-Labs/tabpfn_2_5)

## What System 1 does

It reads a compact evidence packet and returns bounded classifications/distributions. It does not browse, execute actions, reason over hidden finances, or invent a unique 0–100 company score. Arithmetic, event age, currencies, rank ordering, and hard policy decisions stay in deterministic code.

SearXNG supplies search candidates; the Go crawler captures supporting pages; K2 evaluates extracted evidence. Search query generation uses versioned templates and observed vocabulary, with K2 choosing relevance/refinement options. One resident K2 service handles both source/schema questions and business/service questions with separate task schemas and fair queues.

Use a decision schema such as: relevant business identity consistent/contradicted/unknown; website problem observed/not observed/unknown; service-fit classes; intent classes; and service-severity levels. Every schema includes an explicit unknown/insufficient-evidence option. A score question alone cannot represent missingness adequately; gate it with the evidence-sufficiency result.

Extract evidence before classifying. Each packet carries observation IDs, source/date, short original-language spans, technical facts, negative evidence, and missing-field flags. Keep critical opposing evidence when reducing context. A prediction cites a packet's observations; a separate validator checks whether the claimed support exists.

Proposed initial context: 512–2,048 tokens per packet, with a few short questions. Split long sites by claim and preserve coverage/truncation metadata. A single forward pass over a huge packet is not necessarily fast, and batching more questions still increases work.

## Decisions for automatic dataset acquisition

Use the same resident decision model on short metadata/schema/sample packets to classify row granularity, relevance to the service mission, geography/time scope, and candidate canonical field mappings. Allowed outputs include `unknown` and `insufficient_sample`. Preserve headers, representative values, units, and evidence references; do not feed only a dataset title. A field called `business_count` must not map to a company identifier.

K2-Type is selected for these tasks but is not yet verified as a schema-matching model. Compare deterministic aliases/types plus lexical retrieval, K2, and offline Laya/GLiNER baselines on held-out publishers and schema families. Auto-admission requires validated field semantics and policy rules, not high model confidence alone. Unsupported languages remain unresolved for model interpretation while structured factual ingestion and other sources continue.

The model chooses among supplied interpretations and query refinements; it cannot authorize licenses, invent URLs, run generated parser code, or modify resource budgets. Adaptive frontier scheduling is ordinary stateful code over measured source yield. A generative agent loop is not required for autonomous discovery. See the [research adaptations](../research/autonomous-discovery-research.md).

## Specialization path

1. Establish deterministic extraction, automatic provisional ranking, and independent sampled human audits. Record model-inferred and human-corrected classes separately; per-record review is not a prerequisite for pipeline progress.
2. Run zero-shot K2-Type, GLiNER, and Laya on identical evidence and task definitions.
3. Calibrate and measure abstention on a separate split; save raw and calibrated outputs.
4. Train a small supervised fusion/head before attempting full backbone fine-tuning.
5. If errors justify it, implement a reproducible domain fine-tuning recipe using licensed labeled examples. K2's released inference code is not a complete published training pipeline.
6. Compare a distilled compact model only after a stronger teacher/candidate is validated. Human labels remain authoritative on evaluation data.

Optional local Qwen3.5-9B can propose annotations or explain difficult cases during offline labeling, subject to available hardware. It is a generative helper, not the primary System 1 scorer, and its assertions do not become gold sales outcomes. No hosted model API is required. [Qwen model card](https://huggingface.co/Qwen/Qwen3.5-9B)

## Hardware branches

Hardware is undecided. Evaluate the supported K2 path on an existing compatible CUDA machine if one is available at no new cost. Otherwise implement and verify K2 CPU/MPS compatibility before promising runtime operation. If no existing host can run K2 within the resource budget, report model deployment as unresolved; do not silently substitute GLiNER, buy compute, or claim success. Deterministic acquisition can continue while model-dependent work stays pending.

The currently inspected workspace host has an Apple M4 Pro and 24 GB memory. This is an observed development option, not a deployment selection or proof that K2's stock runtime works there. Estimate weight memory separately from activations, attention masks, browser processes, database caches, and the operating system. Start with one model resident and bounded batch sizes.

Quantization is optional. Compare distributions, predicted labels, calibration, and top-k ranks before/after conversion; a smaller file alone is not acceptance. Do not assume generic ONNX export supports custom masks and pointer heads.

## “Better than Laya” acceptance

Require paired out-of-time, business-grouped results, macro-F1/ordinal error for evidence decisions, Brier/log loss and calibration for probabilities, and NDCG/precision at the operator's shortlist size. Test option order, paraphrases, negative statements, missing evidence, and unsupported languages. Report p50/p95 latency, peak memory, warm-up, batch size, input length, and question count on the same hardware.

The superiority target is a predeclared practically meaningful quality gain, a positive paired confidence interval where sample size allows it, and acceptable throughput/calibration. If comparison is inconclusive, keep the result labeled inconclusive and improve the selected K2 pipeline without claiming superiority. A failing release gate blocks the affected capability; it does not authorize automatic replacement by another model. See the [evaluation protocol](../evaluation/model-and-sales-evaluation.md). No model has been run on Bizdar data yet.
