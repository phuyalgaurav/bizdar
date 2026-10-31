# Local K2 service and scoring

The selected runtime is `IFM/K2-Type-0.9B`, revision
`0648c43e30d20d85b621e3604c397f8af4d5b1de`. The checked-in
[manifest](../config/models/k2-runtime-manifest.json) pins all required files and
hashes, including publisher code. PyTorch, Transformers, and safetensors load it
locally. Installation is explicit; no hosted model API or silent fallback is used.

## Install and serve

```sh
uv sync --locked --extra intelligence --extra workbench --extra recovery
uv run --extra intelligence bizdar-intelligence model-install
uv run --extra intelligence bizdar-intelligence model-verify
uv run --extra intelligence bizdar-intelligence serve --device mps
```

The default checkpoint directory is ignored `models/k2-type-0.9b`. Use `--device
cpu` for CPU execution of the same model. `auto` and `cuda` are also accepted
adapter options; hardware correctness/performance must be verified on the target.
`serve --model-directory /existing/verified/checkpoint` can reference an existing
installation. It binds to loopback, default port 8081, and uses one Uvicorn worker.
Do not launch a duplicate server on an occupied model port.

The service in [models/server.py](../src/bizdar/models/server.py) exposes:

| Endpoint | Purpose |
|---|---|
| `GET /health` | Model/revision, process, readiness, and scheduler state. |
| `POST /v1/systemone` | Bounded typed service/evidence decision. |
| `POST /v1/schema-decisions` | Bounded column/schema selection; no partial mapping on overload. |

Requests and responses are strictly validated. Browser-origin calls are rejected.
Health readiness does not prove a correct decision or completion of a running
GPU call. Schema decisions are an available interface; normal catalog mapping
currently uses declarative recipes.

## Resident-model scheduling

[scheduler.py](../src/bizdar/models/scheduler.py) permits one active model call,
with separate service/schema FIFO queues of four waiting positions each. When
both have work it alternates dispatch; schema requests yield between columns.
This is turn fairness, not equal execution time. Unknown-only schema columns can
avoid inference.

Default typed-call budget is ten seconds including waiting. Schema HTTP work has
a twenty-second overall budget and at most eight columns. Full queues or expired
waits return 429 with retry metadata. An expired queued call is cancelled. A
running native inference cannot safely be interrupted; it retains the active
slot until completion, and its caller receives no late result. A stuck backend
still needs process-level intervention. Model latency fields exclude queue wait.

## Score worker

`bizdar-intelligence work` consumes content-addressed `score` packets from the
shared PostgreSQL queue and calls the private service through `LocalDecisionClient`.
It checks source admission, business/identity context, suppression, cutoff, and
artifact hashes, renews its lease, builds a bounded packet, and stores an immutable
assessment. Unsupported evidence stays unknown. Model/storage failures follow
the worker's bounded retry policy; stale leases cannot publish.

With a privately configured `BIZDAR_DATABASE_URL`, an example single iteration is:

```sh
uv run --extra intelligence bizdar-intelligence work \
  --artifact-directory /path/to/runtime/data/artifacts --once
```

An assessment is not a published shortlist. The continuous engine selects current
corroborated website captures and explicit directory gaps for scoring; raw imports
are not automatically ranked. Publication separately replays the matching measured
creation/repair gate. Search-only absence findings do not enter model ranks.

## macOS supervision

For a checkpoint installed in the source checkout, the owned current-login
launcher is:

```sh
uv run --extra intelligence bizdar native-model start --device mps
uv run bizdar native-model status
uv run bizdar native-model restart
uv run bizdar native-model stop
```

It verifies the checkpoint and exact managed job/process definition, restarts a
crashed process through launchd, and checks matching PID/instance/model readiness.
The continuous research engine checks model readiness before claiming score jobs,
so a known outage leaves their attempts untouched while evidence review continues.
Its macOS watch loop restores the owned service from already installed weights;
it reuses a running listener and never downloads a checkpoint during recovery.
It does not install login/reboot startup, download weights, manage unrelated
listeners, or guarantee memory capacity. The job definition contains no database
credentials. Use foreground serving for private diagnostics. A model stored only
in a separate runtime checkout needs an explicit foreground model directory or
its own appropriately configured native launcher.

See [evaluation](evaluation.md) for actual-model tests and scheduler smoke commands.
Correct adapter execution is distinct from semantic accuracy, buying prediction,
commercial value, and comparison with another model.
