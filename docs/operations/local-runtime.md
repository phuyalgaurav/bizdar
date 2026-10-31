# Local runtime

Run commands from the source repository root. The local stack is private and
loopback-only; production deployment is not commissioned. PostgreSQL, SearXNG,
and Valkey run in Docker Compose. K2 runs natively so Apple Silicon MPS remains
available. The workbench is a separate foreground Python process.

## New installation

Requirements are Python 3.13, uv, Go 1.25, Docker Desktop/Engine, model capacity,
and configured filesystem headroom. With Docker already running:

```sh
uv sync --locked --extra intelligence --extra workbench --extra recovery
uv run bizdar services init
uv run bizdar services up
uv run bizdar services migrate
```

Initialization creates private random secrets and generated settings under ignored
`data/runtime/`, preserving valid existing files and refusing unsafe replacements.
Directories use mode 700 and secret files mode 600. Never delete credentials while
retaining their database volume; initialization is not a password-rotation tool.
`services migrate` applies the source migration set and provisions restricted roles.
It is distinct from container startup.

Install and serve the pinned checkpoint explicitly in another terminal:

```sh
uv run --extra intelligence bizdar-intelligence model-install
uv run --extra intelligence bizdar-intelligence serve --device mps
```

Use `--device cpu` for the same checkpoint on CPU. See [models](../models.md) for
verification and native supervision. Start the workbench in a further terminal:

```sh
uv run --extra intelligence --extra workbench --extra recovery bizdar serve
```

Open `http://127.0.0.1:8765/`. The dashboard opens directly; no access token is needed.

| Service | Default host endpoint |
|---|---|
| PostgreSQL 18.3 | `127.0.0.1:55432` |
| SearXNG | `127.0.0.1:8888` |
| K2 | `127.0.0.1:8081` |
| Workbench | `127.0.0.1:8765` |
| Valkey | Container-only; no published host port. |

Compose pins image digests and bounds container memory/CPU/logs. Its project name
is derived from the runtime checkout path. Separate checkouts have different
volumes but the same default host ports, so default stacks cannot run together.
Containers have no automatic Docker-start restart policy.

## Reuse an existing runtime

Use the existing checkout and private data rather than initializing another stack:

```sh
uv run bizdar services status
uv run bizdar health --local
uv run --extra intelligence --extra workbench --extra recovery bizdar serve
```

Use `services up` or `services migrate` when required. The latter changes the
existing database and roles to match the source migration set. Existing data,
credentials, model weights, and Docker volumes stay in place; updating source
does not require another stack. If the model is already listening, reuse it.
Otherwise foreground serving uses `--model-directory models/k2-type-0.9b`.
Do not run both model launchers on the same port. A separately located runtime
is still supported with an explicit `--runtime-root /path/to/runtime`.

Search transport updates require `services up` to rebuild/recreate the owned
SearXNG container. Readiness checks its bounded profile without running a provider
query. An older image is held before a search reservation, while valid retained
v1 captures remain usable. PostgreSQL/Valkey data and daily allowances are not reset.

## Readiness and shutdown

```sh
uv run bizdar doctor
uv run bizdar health --local
uv run bizdar services status
uv run bizdar services stop
```

`doctor` checks configuration only. `health --local` uses the private reader
credential, executes SQL, checks applied migration hashes, probes private search
configuration and pinned-model readiness. Ordinary health makes no upstream
search query or model decision. Readiness does not establish useful results or
inference quality. An explicit `health --search-query 'query'` is a real upstream
commissioning probe outside the acquisition ledger; never schedule it as ordinary
health or use it as a crawler bypass.

Stop the research engine before deliberately stopping its infrastructure. Stop
foreground processes with Ctrl-C or an owned native-model job with `native-model
stop`. `services stop` retains database/cache volumes and does not stop Docker,
K2, or other projects. Append `--runtime-root` consistently for split checkouts.

## Limits and troubleshooting

[config/runtime.toml](../../config/runtime.toml) currently selects `deep`: 50,000
requests, 64 GiB, 20,000 HTML attempts, 1,000 catalog attempts, and 5,000 search query
pages per UTC day, with domain stages 8/20/50. These are ceilings, not throughput
claims. Search charges conservative upstream fan-out. Held reservations count
against allowance; uncertain spending is not automatically refunded.
The continuous profile allows 5,000 bounded two-engine searches (about 31.7 GiB
of conservative reservations), leaving room for HTML/catalog work. This is an
accounting ceiling, not a RAM limit or a measured wire-traffic forecast. Per-host
rate limits, response caps and storage guards still apply. Restarting preserves
the active window's original ceilings; applying an operator-authorized increase
to an existing window must retain all committed usage/reservations and record
the old/new ceilings in an audit event. Never reset spending to improve a benchmark.

The shipped storage policy requires 10 GiB and 10% free after a bounded write;
shared-store defaults without an explicit policy use 10 GiB and 20%. Early checks
apply before fetch spending and ingestion/scoring claims, followed by a final
write check. Check failure or ENOSPC holds/aborts publication. Readable verified
artifacts remain usable. Paired `BIZDAR_STORAGE_MIN_FREE_BYTES` and
`BIZDAR_STORAGE_MIN_FREE_RATIO` settings must both be valid if supplied.

The research engine checks available memory before new stages. Operations reports
memory, swap, process RSS, disk, saved queue state, budgets, and expiry; failed
telemetry is unknown rather than zero. Research/audit tasks share RAM-aware bounded
admission (see [parallel work](continuous-research.md#parallel-work-and-ram)).
This is not an OS memory limit; full producer and database-volume pressure
commissioning remains open.
A filesystem precheck does not reserve space against other processes.

CLI diagnostics withhold raw SQL/subprocess errors because they may contain
credentials. Check private file permissions, Docker availability, owned project
status, port conflicts, migration hashes, storage headroom, and model readiness.
A timed-out startup can leave containers running. Preserve the existing runtime
when troubleshooting; do not clear volumes or replace credentials to fix a hold.
After tracked search-setting changes, review generated search settings before
replacing only that generated file. Password rotation requires deliberate SQL
and matching private-file updates.

[Continuous research](continuous-research.md), [database roles](../database.md), and
[recovery](recovery.md) cover the related controls. Secrets and raw diagnostic
outputs stay private.
