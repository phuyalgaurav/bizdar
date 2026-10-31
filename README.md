# Bizdar

Bizdar finds businesses with evidence of a website problem: a missing website,
an unlaunched homepage, or repeatedly broken customer contact paths. It imports
permitted public records, checks business identity, retains the evidence, and
presents qualified findings in a local workbench. Research runs continuously.

**[Start here: what the app does, its architecture, and its stack](docs/starter.md).**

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
