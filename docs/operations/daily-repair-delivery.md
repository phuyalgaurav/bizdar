# Daily measured repair delivery

This path runs acquisition, registry/site corroboration, customer-path HTTP audits,
and current repair qualification. It does not generate K2 predictions. Existing
saved model ranks keep their separate semantics; see [ranking](../ranking.md).

## Run bounded stages

From a configured source checkout with the private infrastructure already running:

```sh
uv run --extra intelligence bizdar research --businesses 6
uv run --extra intelligence bizdar audit-sites --businesses 6
uv run --extra intelligence bizdar deliver
```

For a separate runtime, append `--runtime-root /path/to/existing/runtime` to each
command. Research and audit can make real requests through shared admission.
Delivery replays retained proof and uses the restricted worker's
`bizdar_publish_daily_delivery` function. Reader/operator roles cannot publish;
workers have no direct table-write grants. Acquisition/identity still use the
local commissioning writer, so their restricted deployment gate remains open.

## Audit and qualification

The audit checks the verified entry and at most two offered same-site customer
links. It retains link source, target/final URL, source HTML, complete transport
reports, times, request IDs, and response evidence. External, credentialled,
parameterized, destructive, and explicitly hidden links are excluded. Ordinary
sites use their home entry; verified Wix path-based sites preserve the exact
entry path. Older manifests replay their original version's selection.

A current repair prospect requires:

- Current replayed registry/site identity, source fields/release/policy, identity
  revision, supported context, and unexpired evidence.
- No applicable suppression or closed/disputed operating state.
- Separate complete 404/410 observations of the same final endpoint, at least
  two seconds between responses, with different final request reservations.
- Shared-ledger reconciliation for every contributing fault hop and at least one
  reachable checked path retained as context.
- Exact replay of the immutable audit and measurements.

Aliases reaching the same missing endpoint count once. Transport failures,
rate limits, access denials, and incomplete transfers remain inconclusive.
A later 200 is counterevidence. HTTP reachability does not prove form submission,
rendered visibility, business impact, or lost revenue. Buying intent stays unknown
and purchase probability null. Ordering is defined in [ranking](../ranking.md).

Fresh reusable reports preserve original timestamps; replay does not renew proof.
An unfunded or never-dispatched capture emits a hold without replacing the current
site observation. Completed audits can still be qualified before the controller
reports the remaining resource hold. A newer actual contradictory/inconclusive
audit, changed identity/source, suppression, or expiry can invalidate current proof.

## Daily accounting

The database assigns delivery day in `Asia/Kathmandu`. First delivery is immutable
and is not counted again on another day. Known business/account/domain/normalized
registry-phone duplicates cannot fill the target. Concurrent publishers serialize
admission to at most three currently valid deliveries for the day.

A held entry can be replaced by a different business without deleting history.
Fresh same-day proof for an existing delivery updates its current evidence head,
not its first-delivery count. Historical snapshots retain their original proof.
Three imports, three searches, or three corroborated websites do not satisfy the
three-qualified-business target.

## Supervised controller

```sh
uv run --extra intelligence --extra workbench --extra recovery bizdar daily start
uv run --extra intelligence --extra workbench --extra recovery bizdar daily status
uv run --extra intelligence --extra workbench --extra recovery bizdar daily restart
uv run --extra intelligence --extra workbench --extra recovery bizdar daily stop
```

Use the same `--runtime-root` on every command for a split checkout. macOS uses
an owned launchd job in the current GUI login, with bounded crash restart. It
continues after ordinary CLI/browser closure. It does not install login/reboot
startup, wake sleep, or start PostgreSQL/SearXNG. On other platforms native
supervision reports unavailable; `daily run` remains a bounded foreground command,
with optional `--watch` for repeating cycles.

A cycle first revalidates and publishes ready prospects. It stops network work
at three current entries, waits for active stage owners, and otherwise runs
bounded acquisition/research/audit/publication. Defaults are two batches of at
most twelve identities and a five-minute interval. It checks configured storage
and available memory before new stages. Per-phase admission allows retained
search work to proceed without a fresh search reservation when affordable;
remaining page captures still need their own allowance.

Request/byte and typed search/HTML/catalog ceilings remain authoritative in SQL.
Known-unfunded identity jobs defer to the budget-window boundary rather than
rapidly exhausting retries. Search fan-out is conservatively charged; uncertain
reservations remain spent/held through lease expiry or restart. Budget days are
UTC, distinct from Nepal delivery days. No automatic refund or cap increase is
used to fill a target.

`status` verifies exact process identity, source directory, managed definition,
a current code/config/contract/dependency signature, and a private heartbeat no
older than 45 seconds. Code changes require a fresh process; the watch loop exits
at a boundary for launchd restart. A job definition contains no DB credentials.
The web control supports authenticated, origin/CSRF-checked start/stop.

Inspect [current status](../status.md) and Operations for useful yield and holds.
Readiness or a recovered process does not establish a new useful business.
