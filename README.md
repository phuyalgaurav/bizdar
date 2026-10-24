# Bizdar

Bizdar is a private business-research and sales workbench built with Python, Go,
PostgreSQL, local K2 inference, and self-hosted SearXNG. It acquires permitted public
business records, corroborates websites, retains service evidence, and supports
ranked research and reviewed operator actions.

**Start with [docs/starter.md](docs/starter.md).** It explains what the app does,
what each component owns, how data moves, the technology stack, and where to find
its code. [Current status](docs/status.md) separates implemented behavior from
remaining product and quality work. Research runs continuously. Buying probabilities are not validated.

## Development

Requirements: Python 3.13, uv, and Go 1.25. Docker is needed for local services.

```sh
make help
make setup
make doctor
make check
make contracts
make test-race
make test-integration
```

See [developer workflow and layout](docs/development.md) for the directory map,
focused test commands, formatting, and running against a separate runtime.
`doctor` validates configuration. Integration tests use a disposable PostgreSQL
cluster and download pinned test binaries on first use. These commands do not
install model weights or start the application stack. See
[testing and evaluation](docs/evaluation.md) for actual-model and live checks.

Follow [local runtime](docs/operations/local-runtime.md) to start the app or reuse
an existing private runtime. Credentials, captured data, exports, model files,
and acceptance outputs stay ignored and private.

## Essential references

- [Pipeline benchmark results and repeat prompt](benchmark.md)
- [Acquisition and identity](docs/acquisition.md)
- [Ranking and qualification](docs/ranking.md)
- [Database](docs/database.md) and [shared runtime contracts](docs/runtime-contracts.md)
- [Local model](docs/models.md)
- [Workbench](docs/operations/workbench.md) and [daily delivery](docs/operations/continuous-research.md)
- [Sales workflow](docs/sales.md), [governance](docs/governance.md), and [recovery](docs/operations/recovery.md)
