# Bizdar

Bizdar is being built as an autonomous lead discovery tool for finding international businesses that could buy website, conversion, local search, and digital marketing services. The intended workflow finds datasets, validates and ingests business records, collects evidence, and produces ranked opportunities without user-supplied datasets. The current implementation includes the shared foundation and a first K2 evidence/scoring worker with provisional ranking. Automatic discovery, the workbench, and independently validated lead quality remain under development.

The commercial goal is **collected contribution profit per sales hour**, supported by traceable evidence. Finding a weak website is useful; knowing whether an appropriate, profitable offer is likely to sell is the harder problem this project must measure.

Start with the [overall plan](docs/README.md) and [autonomous discovery specification](docs/data-acquisition/autonomous-source-discovery.md). The [discovery research review](docs/research/autonomous-discovery-research.md) explains the recent papers and technology choices. Other central decisions are the [ranking specification](docs/ranking/ranking-algorithm.md), [System 1 model plan](docs/models/system-one-model-plan.md), and [PostgreSQL design](docs/database/postgres-schema-plan.md).

The selected stack uses Go, Python, self-hosted PostgreSQL, **IFM/K2-Type-0.9B**, and **self-hosted SearXNG**. The [search and deep-crawl plan](docs/data-acquisition/search-and-deep-crawl-plan.md) specifies broad search, progressive website inspection, and adaptive concurrency. Software, API, and hosted-service spending is designed to remain $0. Existing hardware, power, internet, storage, and operator labor are prerequisites, not free resources created by this plan.

International scope is confirmed. Deployment hardware is undecided. The first complete release must discover and compare market cells automatically, then enrich the most useful supported cells. Human dataset hunting, uploads, and column mapping are not required product steps.

The [shared foundation handoff](docs/implementation/shared-foundation-status.md) lists implemented interfaces, checks, and remaining tasks. With Python 3.13, Go, and uv available:

```sh
uv sync --locked
make check
make test-race
make test-integration
make doctor
```

These commands verify contracts, worker/database primitives, Python/Go interoperability, and artifact storage. They do not launch a crawler, K2, or SearXNG. The integration target uses a disposable real PostgreSQL instance and downloads its pinned test binaries on first use. Worker implementers should follow the [shared runtime contract guide](docs/implementation/shared-runtime-contracts.md).

The [Person B implementation guide](docs/implementation/person-b-intelligence-status.md) documents the actual pinned K2 runtime, automatic score-job handoff, evidence parsers, provisional rankings, local verification, and remaining quality gates. Its heavyweight dependencies are optional:

```sh
uv sync --locked --extra intelligence
uv run --extra intelligence bizdar-intelligence model-install
uv run --extra intelligence bizdar-intelligence serve --device mps
```

Use `--device cpu` for the same checkpoint on CPU. Model installation is explicit; the checkpoint is kept in ignored `models/`. The real model tests use synthetic correctness cases, not proof of better-than-Laya accuracy or profitable leads.

Schema mapping and scoring share a [bounded alternating inference scheduler](docs/models/inference-scheduling.md). The [paired ranking evaluator](docs/evaluation/paired-ranking-comparison.md) compares saved orders over the same judged businesses with test-corpus binding and grouped uncertainty. Both guides include executable interfaces and the remaining deployment/quality limits.

The evidence worker now [deduplicates exact repeated text with replayable capture provenance](docs/evidence/capture-provenance-and-deduplication.md) and automatically records [static source-HTML measurements](docs/evidence/static-html-measurements.md). The latter guide includes the opt-in real-K2 PostgreSQL scoring check and its captured evidence; source counts are separate from current need/intent scores.
