# Bizdar

Bizdar is being built as an autonomous lead discovery tool for finding international businesses that could buy website, conversion, local search, and digital marketing services. The intended workflow finds datasets, validates and ingests business records, collects evidence, and produces ranked opportunities without user-supplied datasets. The current implementation is the shared foundation; discovery, K2 inference, and the workbench remain under development.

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
