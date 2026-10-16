# Research behind autonomous discovery

**Reviewed: 14 October 2026.** These readings extend the [source register](research-and-sources.md). Methods and limitations were inspected in the primary papers; no paper's experiments were reproduced. The proposed system is specified in [autonomous source discovery](../data-acquisition/autonomous-source-discovery.md).

**Stack selection, 16 October 2026:** K2-Type is now the selected runtime model, and self-hosted SearXNG is the selected web-search service. The [search and deep-crawl plan](../data-acquisition/search-and-deep-crawl-plan.md) adds progressive site inspection, adaptive resource profiles, and engine fan-out accounting. The paper adaptations below remain unvalidated engineering hypotheses.

## Efficient Crawling for Scalable Web Data Acquisition — February 2026

[Primary paper, extended version](https://arxiv.org/html/2602.11874v1). Read the problem definition, action grouping, URL reward estimator, sleeping-bandit algorithm, and evaluation setup. Its crawler groups links by DOM paths, learns which groups expose target files, and handles groups becoming unavailable. Experiments use statistical-data acquisition and cached web resources for comparisons. This supports adaptive exploration under a request budget, but finding a statistical file is not equivalent to finding active businesses.

**Bizdar decision:** compare a lightweight adaptive frontier with round-robin and lexical priority. Reward verified novel entities separately from intermediate dataset discoveries. Apply rate limits before selection, store delayed feedback, and measure requests/bytes per useful business. This adaptation requires its own benchmark; the paper does not validate Bizdar's reward, commercial yield, or open-web recall.

## TableSeek — September 2026

[Primary paper](https://arxiv.org/html/2609.34157v1). Read retrieval/refinement/answerability methods, table benchmarks, and limitations. The method examines schema-preserving previews, refines searches after mismatches, and checks whether retrieved tables actually contain needed evidence. Its experiments concern table question answering/verification, including a 637-table corpus; this is not an internet-scale dataset-discovery benchmark. Results depend on the underlying models and bounded corpora.

**Bizdar decision:** use a bounded inspect–refine loop to reject topical but useless datasets, retaining headers, units, and row relationships. An employment-count table mentioning “plumbers” is not a list of plumbing companies. Use typed local decisions and fixed query operations; do not assume a 0.9B model reproduces a larger agent's reasoning or paper results. Budget exhaustion produces abstention, not forced admission.

## Magneto — PVLDB 2025

[Published paper](https://www.vldb.org/pvldb/vol18/p2681-freire.pdf). Read candidate retrieval, value sampling/serialization, reranking, and benchmark descriptions. Magneto combines cheaper schema-match candidate generation with more expensive reranking and investigates synthetic training data. Evaluations include biomedical and general schema-matching tasks. A ranked candidate match is not automatically a correct production mapping; some ambiguous meanings require information absent from column names.

**Bizdar decision:** automatically propose canonical business fields from descriptions, types, and sample values, then enforce deterministic validity and identity constraints. Cache validated mappings by schema fingerprint. K2 selection among candidate mappings is a new domain experiment, not the published Magneto pipeline. Paper availability does not establish the license of every linked software/model artifact; the baseline can implement the described pattern without depending on research code or paid LLM APIs.

## DatasetResearch — August 2025

[Primary paper](https://arxiv.org/html/2508.06960v1). Read demand construction and metadata/downstream evaluation. Its 208 demands derive from NLP datasets, with discovery judged through metadata alignment and downstream few-shot/fine-tuning utility. Model-generated demands and model-based judging can create shared biases; a convincing dataset description alone is weak evidence of utility. Its domain and paid-model experiments are not a ready-made $0 business-discovery benchmark.

**Bizdar decision:** evaluate source discovery by actual parsed entities and supported lead evidence, not the number of returned links. Build held-out business-data tasks with independently checked row granularity, identity, freshness, and provenance. Keep synthesized businesses entirely out of operational leads and sales labels.

## Technologies selected for the design

| Technology | Why it belongs | What must be checked |
|---|---|---|
| [Overture STAC](https://docs.overturemaps.org/getting-data/cloud-sources/) | Machine-readable release and asset discovery instead of manually copying a dated dataset path | Snapshot latest once; inspect current schema and retain source-specific licenses |
| [CKAN Action API](https://docs.ckan.org/en/2.12/api/) | Public catalog search and resource metadata across compatible publishers | API `success`, pagination, public access, provider-specific limits, and resource content |
| [DCAT 3](https://www.w3.org/TR/vocab-dcat-3/) and [DCAT-US](https://resources.data.gov/resources/dcat-us/) | Normalize catalogs, datasets, distributions, publishers, and coverage into one source registry | A landing page and a download are different; absent license/freshness stays unknown |
| [Dataset JSON-LD](https://schema.org/Dataset) | Extract dataset links and metadata from publisher pages without a custom scraper for every layout | Validate claims against actual files; do not infer permissions from markup |
| [DuckDB Parquet reader](https://duckdb.org/docs/current/data/parquet/overview) | Local typed inspection and column/row-group filtering of suitable assets | Account for actual transfer and bounded memory; pruning depends on file layout and remote reads require the shared acquisition controls |
| Go HTTP/frontier workers + Python validators | Fast bounded acquisition, robust tabular processing, local model decisions | Shared request ledger, resumable cursors, no remote executable mapping code |

PostgreSQL stores source states, mappings, frontiers, evidence, and decisions. Start metadata retrieval with lexical indexes; a separate vector database and a generative browsing agent per lead are unnecessary dependencies. Local encoders or more elaborate bandits enter only after a held-out quality/resource improvement.

## What the research changes in the product

The first release now includes **source discovery, source validation, and automatic mapping**, before business enrichment and ranking. Known catalogs bootstrap discovery; the system finds current datasets and follows links to new catalogs itself. Human feedback improves evaluation and sales outcomes but is not an ingestion prerequisite. Unknown sources are isolated while autonomous work continues elsewhere.

No cited paper establishes that Bizdar will find willing buyers, outperform Laya on its own tasks, or produce profit. Those are separate evaluation gates. The useful advantage is a testable acquisition design that spends effort on usable, novel evidence while avoiding a paid search/model dependency.
