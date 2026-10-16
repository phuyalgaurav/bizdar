# System 1 model selection and serving plan

## Primary candidate

**Evaluate IFM/K2-Type-0.9B first.** It is the strongest match found for the user's roughly 900M reference; that identification is inferred from the description. Keep model choice behind an adapter and let Bizdar evaluation determine promotion.

The publisher describes a non-generative typed decision model, with 1.08B stored parameters including an unused language-model head. It declares Apache-2.0, reports 176/231 correct on public JevBench, and gives H200 timings of 27 ms p50 / 60 ms p95. Training code/data are not released. The published checkpoint is English-tagged. These are publisher claims, not locally reproduced measurements. [K2-Type card](https://huggingface.co/IFM/K2-Type-0.9B)

“Open” here means published weights and inference code under the declared license; it does not imply a fully reproducible training corpus. Preserve the revision and model-card license declaration at installation, along with all bundled notices.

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
| K2-Type-0.9B | Primary English typed gap/intent/severity evaluator | Promote after hardware feasibility, evidence accuracy, calibration, and Laya comparison |
| GLiNER2.5-Decide | CPU-oriented English decision challenger | Its publisher reports 60.2% versus Laya Router 46.6% on its English fast-decisions suite; not a Bizdar result |
| GLiNER2.5-multi-Decide | Multilingual challenger | Per-language validation required; no automatic assumption that its English result generalizes |
| GLiNER2.5 multi extraction checkpoint | Optional evidence-span/entity extraction | Use when deterministic extraction is inadequate; benchmark before adding another resident model |
| Laya English + multilingual/router | Mandatory fair baseline | Match language, token budgets, question wording, calibration, and training opportunities |
| mmBERT with a task head | Later compact specialist or distillation student | Base encoder is not an off-the-shelf lead scorer; requires labeled domain training |
| CatBoost + logistic baseline | Structured need/outcome fusion | Fast discriminative models consuming evidence decisions and tabular data |
| TabICLv2 | Offline tabular challenger after labels exist | Retain only if it improves quality at an acceptable local memory/time cost |

Sources: [English Decide card](https://huggingface.co/fastino/GLiNER2.5-Decide), [multilingual Decide](https://huggingface.co/fastino/GLiNER2.5-multi-Decide), [GLiNER implementation](https://github.com/fastino-ai/GLiNER2), [mmBERT](https://huggingface.co/jhu-clsp/mmBERT-base), [TabICLv2](https://github.com/soda-inria/tabicl).

Laya's own material reports limitations with zero-shot domain transfer and uncalibrated outputs. Test its documented remedies; a comparison against a misconfigured baseline would not establish superiority. [Laya model card](https://huggingface.co/convaiinnovations/laya), [implementation](https://github.com/LeonaDavinci/laya-system-one)

LiquidAI d1-omni-600M is a recent alternative, but its LFM-specific license is not the same as Apache/MIT. It is excluded from the strict permissive-license baseline pending a separate terms review. TabPFN-2.5 is also an optional research comparison, not a required free commercial dependency. [d1 model card](https://huggingface.co/LiquidAI/d1-omni-600M), [TabPFN card](https://huggingface.co/Prior-Labs/tabpfn_2_5)

## What System 1 does

It reads a compact evidence packet and returns bounded classifications/distributions. It does not browse, execute actions, reason over hidden finances, or invent a unique 0–100 company score. Arithmetic, event age, currencies, rank ordering, and hard policy decisions stay in deterministic code.

Use a decision schema such as: relevant business identity consistent/contradicted/unknown; website problem observed/not observed/unknown; service-fit classes; intent classes; and service-severity levels. Every schema includes an explicit unknown/insufficient-evidence option. A score question alone cannot represent missingness adequately; gate it with the evidence-sufficiency result.

Extract evidence before classifying. Each packet carries observation IDs, source/date, short original-language spans, technical facts, negative evidence, and missing-field flags. Keep critical opposing evidence when reducing context. A prediction cites a packet's observations; a separate validator checks whether the claimed support exists.

Proposed initial context: 512–2,048 tokens per packet, with a few short questions. Split long sites by claim and preserve coverage/truncation metadata. A single forward pass over a huge packet is not necessarily fast, and batching more questions still increases work.

## Decisions for automatic dataset acquisition

Use the same resident decision model on short metadata/schema/sample packets to classify row granularity, relevance to the service mission, geography/time scope, and candidate canonical field mappings. Allowed outputs include `unknown` and `insufficient_sample`. Preserve headers, representative values, units, and evidence references; do not feed only a dataset title. A field called `business_count` must not map to a company identifier.

K2-Type remains a candidate for these tasks, not a verified schema-matching model. Compare deterministic aliases/types plus lexical retrieval, K2, and the feasible Laya/GLiNER alternatives on held-out publishers and schema families. Auto-admission requires validated field semantics and policy rules, not high model confidence alone. Unsupported languages take a supported challenger route or remain unresolved while other datasets continue.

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

Hardware is undecided. Evaluate the supported inference path on an existing CUDA machine if one is available at no new cost. Otherwise begin with a verified local GLiNER baseline and assess a K2 CPU/MPS adapter without promising CUDA-equivalent speed. If K2 cannot run within existing resources, record that constraint rather than purchasing compute or claiming success.

The currently inspected workspace host has an Apple M4 Pro and 24 GB memory. This is an observed development option, not a deployment selection or proof that K2's stock runtime works there. Estimate weight memory separately from activations, attention masks, browser processes, database caches, and the operating system. Start with one model resident and bounded batch sizes.

Quantization is optional. Compare distributions, predicted labels, calibration, and top-k ranks before/after conversion; a smaller file alone is not acceptance. Do not assume generic ONNX export supports custom masks and pointer heads.

## “Better than Laya” acceptance

Require paired out-of-time, business-grouped results, macro-F1/ordinal error for evidence decisions, Brier/log loss and calibration for probabilities, and NDCG/precision at the operator's shortlist size. Test option order, paraphrases, negative statements, missing evidence, and unsupported languages. Report p50/p95 latency, peak memory, warm-up, batch size, input length, and question count on the same hardware.

The promotion target is a predeclared practically meaningful quality gain, a positive paired confidence interval where sample size allows it, and acceptable throughput/calibration. If comparison is inconclusive, say so and retain the simpler feasible candidate. See the [evaluation protocol](../evaluation/model-and-sales-evaluation.md). No candidate has been run on Bizdar data yet.
