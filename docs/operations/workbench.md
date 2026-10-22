# Workbench operations

The FastAPI workbench serves a plain HTML/CSS/JavaScript app, saved research,
current repair prospects, evidence, operator workflow, and Operations state.
It records manual activity; it sends no outreach. Its authenticated start/stop
control can manage the local daily controller, which performs bounded acquisition
separately from ordinary UI reads. Correction adapters for arbitrary identity or
source claims are not fully implemented.

## Start and authenticate

Follow [local runtime](local-runtime.md), then from the source checkout:

```sh
uv run --extra intelligence --extra workbench --extra recovery bizdar serve --actor local_operator
```

Append `--runtime-root /path/to/existing/runtime` for separate private data.
Open `http://127.0.0.1:8765/` and enter its local `data/runtime/workbench-token`.
The server fixes the audit actor; clients cannot override it. `--port` changes the
loopback port. Stop the foreground process with Ctrl-C.

The server uses one worker, a concurrency cap of 16, separate reader/operator
credentials, host/origin checks, bounded requests, and no forwarded-proxy trust.
Browser sessions are memory-only, expire after eight hours, and end at server
restart. Cookies are HttpOnly/SameSite Strict; mutations also require CSRF.
Failed logins are rate-limited. This is a trusted-local-machine operator tool,
not a public multi-user deployment.

## Research and saved lists

Acquisition totals, corroborated sites, audited sites, and qualified daily prospects
are separate counters. A current qualified repair entry shows the affected paths,
working alternatives, evidence time/expiry, and transparent ordering reasons.
Controller readiness requires a matching actual process and fresh heartbeat;
a saved state file alone does not mean research is active.

Saved Need/Sales lists retain their run and rank positions through filters,
pagination, detail links, and reload. Current sales eligibility is checked
separately. Inspect service evidence, missing fields, sort reasons, source text,
and strongest available counterevidence before acting. Retained HTML is shown
as normalized captured text, never inserted as executable HTML. Opening an original
source link is a separate public navigation. Missing, expired, or corrupt retained
artifacts fail closed.

Visible progress refreshes approximately every 30 seconds while preserving expanded
sections and avoiding active dialogs/focused research controls. A resource hold
is a real state; it does not turn a failed fetch into a service defect.

## Reviews, exports, and accounting

Select a stored route and inspect eligibility, record a review, then explicitly
select reviews for CSV export. Inspect included/excluded rows and acknowledge the
preview. Download rechecks current policy, identity, route, suppression, and
preview binding. An old CSV cannot revoke itself after a later opt-out.

Record manual attempts only after an appropriate action actually happened.
Payments, refunds, costs, and operator time use exact decimal values and immutable
correction versions. Offers are distinct from recorded cash. See
[sales](../sales.md) for the full workflow and [governance](../governance.md) for
policy/suppression responsibilities.

Before each mutation, the tab retains the original request ID/body in session
storage. After a lost response, use **Retry pending save** with those exact values.
Other writes stay held until reconciliation. Pending state survives reload and
sign-in within that tab but can disappear when the tab/storage is removed.
Do not infer failure from an absent UI row and submit a new ID; inspect authoritative
history first. The recovery copy contains entered data, not authentication tokens.

**Recorded history → Inspect or correct** retains old/new ledger versions and a
correction reason. **Campaigns & offers** separates quotes, payments/refunds,
priced costs, unpriced time, and declared capacity. These reports show recorded
history, not calibrated future revenue or independently evaluated sales cohorts.

## Operations and checks

Operations shows queue age/retries/expired leases, recorded failures, budget
windows/held reservations, evidence/source expiry, and host disk/memory metrics.
The CLI-created app caches private service readiness for 30 seconds without
upstream query/inference probes. Unknown telemetry stays unknown. Coverage of all
producer resources and the independent PostgreSQL volume remains incomplete.

The API in [server.py](../../src/bizdar/api/server.py) includes discovery/controller,
campaign/offer, saved-rank, lead/prediction/artifact, monitor, workflow/eligibility,
suppression, ledger, and reviewed-export routes. The main entry page is `/`; lead
detail routes are `/leads/{business_id}`. The app's API is not an unauthenticated
public data endpoint.

Run standard checks and explicit browser/load drills as described in
[evaluation](../evaluation.md). A browser harness's synthetic leads and payments
prove that interaction's software behavior, not useful discovery or real sales.
