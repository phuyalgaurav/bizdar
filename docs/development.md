# Developer workflow and repository layout

Read [starter.md](starter.md) for the product and component map. This guide covers
working on the repository. Run commands from its root.

## Layout

```text
bizdar/
├── src/bizdar/         Python application, API assets, workers, and model adapters
├── cmd/                Go executable entrypoints
├── internal/           Private Go crawler and shared-runtime packages
├── contracts/          Shared generated schemas, fixtures, and Go validation
├── db/migrations/      Ordered, immutable PostgreSQL migrations
├── config/             Application runtime, mission, source, and model settings
├── infra/              Docker Compose and SearXNG deployment configuration
├── tests/
│   ├── unit/           Fast tests grouped by acquisition, API, contracts,
│   │                   intelligence, platform, and recovery
│   ├── integration/    Real PostgreSQL and explicit live acceptance tests
│   ├── model/          Opt-in tests loading the pinned checkpoint
│   ├── support/        Shared fixtures and stable repository paths
│   ├── fixtures/       Static synthetic inputs
│   └── helpers/        Go/JavaScript subprocess test programs
├── tools/              Documentation checks and isolated acceptance harnesses
├── docs/               System reference and operational runbooks
├── pyproject.toml      Python package, extras, tests, and lint settings
├── uv.lock             Locked Python dependencies
├── go.mod / go.sum     Go module and dependency checksums
└── Makefile            Discoverable development commands
```

Ignored `data/`, `models/`, `dist/`, `.cache/`, and `.venv/` hold private/generated
state. They are not source folders. Keep credentials, exports, real captures,
model weights, and acceptance outputs out of commits. Python uses a standard
`src` package layout; Go keeps its conventional `cmd`/`internal` structure. There
is no separate frontend build: packaged browser assets live in `src/bizdar/api/assets`.

## Setup and daily checks

Install Python 3.13, uv, and Go 1.25. Docker is needed for application services,
not unit checks. Node is used by the browser pending-save state-machine test.

```sh
make help
make setup
make check
make test-race
```

`setup` installs the locked application extras and Go modules. It does not install
model weights or start persistent services. `check` runs formatting/lint, Go vet,
documentation links, schema/fixture validation, and Python/Go unit checks.
`make format` applies Python/Go formatting. `.editorconfig` supplies editor defaults.

Run a focused suite or test while changing a component:

```sh
make test-unit
make check-intelligence
uv run --extra intelligence --extra workbench --extra recovery \
  pytest tests/unit/acquisition/test_identity.py -q
make test-integration
make test-model MODEL_DIR=/path/to/verified/k2-type-0.9b
```

Integration tests use disposable PostgreSQL, not the private application database.
Tests that make public requests, mount images, exercise native supervision, or
require a browser are explicitly opt-in. See [evaluation](evaluation.md).
Shared test paths come from `tests.support.paths`; do not infer repository roots
from a test file's nesting depth. Shared model-independent evidence fixtures live
in `tests/support/intelligence.py` and are registered by root `tests/conftest.py`.

## Run against private data

Follow [local runtime](operations/local-runtime.md) for initial service setup.
Convenience targets accept a separate existing runtime without copying secrets:

```sh
make health RUNTIME_ROOT=/path/to/existing/bizdar
make serve RUNTIME_ROOT=/path/to/existing/bizdar
make daily-status RUNTIME_ROOT=/path/to/existing/bizdar
make model MODEL_DIR=/path/to/existing/bizdar/models/k2-type-0.9b
```

The model command starts a foreground server; reuse an existing listener instead
of launching a duplicate. `make migrate RUNTIME_ROOT=...` deliberately applies
the current source's migrations and reprovisions bounded runtime roles.
`services-up`/`services-stop` manage only that runtime's containers and preserve
volumes. Service definitions live in `infra/`; private runtime state stays ignored.

## Changes and review

Keep generated schemas aligned with their Python definitions and fixtures. Keep
applied migration bytes unchanged; add a migration for a schema/function change.
Use the shared queue, budget, artifact, and publication interfaces rather than
parallel replacements. Behavior-changing inputs belong in retained recipes.

Run `make check`, then the relevant integration/model/live checks for the affected
boundary. `uv build` produces both package formats; the wheel must include browser
assets. A green unit suite does not prove real acquisition, model quality, recovery,
or daily useful yield. Report skipped and untested boundaries explicitly.

## Keep docs current

Use `starter.md` for the system overview and the linked guides for boundary details.
Update the relevant guide with behavior changes; avoid duplicate status snapshots
and hardcoded test/migration counts. Record measured results in `benchmark.md`.
Run `make check-docs` after moving or removing pages. The frozen API workload in
`docs/evaluation/workbench-api-workload.md` is hashed by its acceptance test; change
that protocol deliberately rather than treating it as disposable prose.
