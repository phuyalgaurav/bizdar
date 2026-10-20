# Sharing the resident K2 model between schema mapping and scoring

`models/scheduler.py` implements `alternating-inference-v1`. The private HTTP app creates one scheduler during startup and closes it during shutdown. It shares the existing pinned runtime; it does not load another model or change the publisher's decision head. App creation/import alone starts no scheduler thread. Lifecycle setup uses FastAPI's [documented lifespan mechanism](https://fastapi.tiangolo.com/advanced/events/).

## Admission and fairness

| Work | Queue class | Dispatch unit |
|---|---|---|
| `/v1/systemone`, including score-worker decisions | `service` | One bounded typed decision request |
| `/v1/schema-decisions` | `schema` | One column decision; the request yields between columns |

Each class has four waiting positions by default, separate from the one active model call. One class cannot occupy the other's waiting positions. Each class is FIFO; when both have work, dispatch alternates between them. If only one has work, it continues without waiting for the other. Unknown-only schema columns need no model call.

This is turn fairness for admitted model calls, not a guarantee of equal compute time or request latency. A long active call cannot be preempted. Schema requests have at most eight columns and may need several turns. The CLI's single Uvicorn worker admits at most sixteen concurrent connections/tasks, leaving room beyond the model queue for overload responses and health requests. Uvicorn can reject earlier under its own global limit; this scheduler does not promise HTTP admission under a connection flood. C still owns process/host supervision and external resource limits.

The scheduler snapshots and validates requests before enqueueing and validates each model response before delivery. Raw probabilities, logits and model revision retain their existing semantics. `DecisionResponse.latency_ms` remains model execution time; it does not include queue wait and must not be presented as end-to-end HTTP latency.

## Deadlines, overload and failure

- A typed call waits at most ten seconds for its response by default, including queue and inference time. Full class queues and expired HTTP waits return `429` with `Retry-After: 1`.
- A schema HTTP request has a twenty-second overall decision budget. Each column uses the smaller of the remaining budget and the scheduler's ten-second limit. Backpressure propagates as `429` and publishes no partial mapping; successful earlier columns may be recomputed on retry.
- A timed-out queued call is removed/cancelled and must not execute later. Expired asynchronous submissions are rejected before the model is invoked.
- A timed-out **running** call cannot safely be interrupted. It retains the single active slot until it finishes; its caller gets no late result. Pending calls cannot overlap it. A stuck native/GPU call therefore still requires C's process watchdog/restart policy.
- Inference/context/response failures retain their original typed error paths; the scheduler remains available for later calls. It performs no automatic fallback or inference retry. Score jobs already own bounded durable retry scheduling.
- Shutdown rejects queued calls, admits no new calls, and joins the inference thread for at most five seconds. A false return from `close()` means active native work has not stopped. The daemon-thread flag is not a hard native cancellation mechanism.

The service's `/health` includes queue policy/version, class depths, active class, capacity, worker-alive state, and completed/failed/rejected/expired counts. `ready` means the dispatch worker is alive and open; it is not proof that a currently running GPU call will finish. Counters are process-local diagnostics and reset on restart. Do not use them as a persistent cost/outcome ledger.

## Verification and deployment limits

Scheduler tests use a controlled blocking backend to verify exact alternating/FIFO order, class reservations, one active inference, cancellation/expiry, immutable request snapshots, failure recovery, and shutdown. HTTP tests verify that schema columns yield to service calls, overload returns retry metadata, and deadlines cancel pending work without freeing the running slot.

An additional actual pinned K2 test runs concurrent schema/service requests through the HTTP app's ASGI TestClient and verifies completion, revision and shutdown. It uses synthetic inputs and the existing local hardware. This exercises real model execution from the scheduler thread; it is not a sustained external-network load test or a deployment throughput guarantee. Full hardware/resource acceptance and independent semantic quality audits remain open.

The reusable loopback smoke starts the real CLI/Uvicorn server on a temporary port, runs eight concurrent calls through `LocalDecisionClient` (four typed, four two-column schema), checks twelve completed model calls and graceful application shutdown, and stops the server. It requires the already installed pinned checkpoint and never downloads a replacement. Run from the checkout:

```sh
uv run --extra intelligence python -m bizdar.models.http_smoke \
  --device mps --output data/acceptance/k2-mixed-http-smoke.json
```

Use the same pinned model with `--device cpu` on a CPU host. The [20 October mixed HTTP record](../evaluation/reports/k2-mixed-http-smoke-2026-10-20.json) passed on MPS: eight completed requests, twelve model calls, observed waiting depths of four schema/three service calls, and no failed/rejected/expired model calls. The subprocess logged application shutdown completion and needed no forced kill; exit `-15` records the explicit SIGTERM used to stop it. The report saves source/fixture hashes, versions, raw synthetic responses, sampled RSS and HTTP timing separately from model latency. Eight callers form a small local smoke sample, not a sustained capacity result; sampled RSS is neither the exact peak nor a hard memory limit.
