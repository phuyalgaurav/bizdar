# Bizdar

Bizdar checks public business records for evidence that a company needs a website or a repair. Each finding comes with the observations behind it so a reviewer can decide whether to act.

A broken booking link is a good example. If the business still offers a working contact form, Bizdar holds the finding. To qualify automatically, all known customer action paths must repeatedly return 404 or 410, with no working or unchecked alternatives left.

## Follow a record

| Stage | What happens | Code |
| --- | --- | --- |
| Acquisition | Go workers schedule fetches and collect permitted source records. | [Frontier](internal/frontier) · [Fetch](internal/fetch) |
| Identity | Python matches a record to a business and keeps the supporting observations. | [Mapping](src/bizdar/mapping) · [Evidence](src/bizdar/evidence) |
| Qualification | Rules distinguish an unlaunched site, a missing site and broken customer paths. | [Decision criteria](docs/starter.md#what-counts-as-a-lead) |
| Review | The workbench presents findings for human review and records decisions. | [Ranking](src/bizdar/ranking) · [Workbench](docs/operations/workbench.md) |

PostgreSQL stores job state and evidence across runs. The [runtime contracts](docs/runtime-contracts.md) define how workers exchange data. The [recovery guide](docs/operations/recovery.md) covers interrupted work.

## Measuring yield

The two latest [recorded runs](benchmark.md#latest-runs) took 93.772 and 93.610 seconds. Each imported zero new businesses and produced zero first-time qualified leads. Eight historical reviews remained available in each run. They count as existing inventory.

Those runs left the acquisition question open. Without new businesses or independently labeled examples, they provide no estimate of qualification accuracy. See the [evaluation protocol](docs/evaluation.md) for how those measures are separated.

## Develop

Requires Python 3.13, uv, Go 1.25, and Docker for application services.

```sh
make setup
make doctor
make check
```

These checks do not start services or install model weights.
Follow [local runtime](docs/operations/local-runtime.md) to run the app and
[developer workflow](docs/development.md) for layout, commands, and focused tests.
Private data, credentials, model weights, and exports stay outside Git.

## References

- [Benchmarks and repeat prompt](benchmark.md): measured yield, speed, and quality limits.
- [Acquisition and identity](docs/acquisition.md): permitted sources and retained proof.
- [Continuous research](docs/operations/continuous-research.md): supervision, workers, RAM, and holds.
- [Models](docs/models.md) and [ranking](docs/ranking.md): assessment and ordering rules.
- [Workbench](docs/operations/workbench.md): reviews, exports, and sales accounting.
- [Database](docs/database.md) and [runtime contracts](docs/runtime-contracts.md): persistence and worker boundaries.
- [Evaluation](docs/evaluation.md), [governance](docs/governance.md), and [recovery](docs/operations/recovery.md).
