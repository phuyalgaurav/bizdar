# Workbench and operator workflow

The local FastAPI app shows acquisition progress, current findings, saved model
lists, retained evidence, and operational holds. It records reviews, exports, and
manual sales outcomes. It sends no messages or outreach.

## Start

Follow [local runtime](local-runtime.md), then run:

```sh
uv run --extra intelligence --extra workbench --extra recovery bizdar serve --ram-gb 16 --workers 8
```

Open `http://127.0.0.1:8765/`; no token entry or sign-in step is required.
Append `--runtime-root /path/to/existing/runtime` to reuse private data elsewhere.
The server fixes the audit actor (`--actor` overrides the local default), uses
separate reader/operator DB credentials, and creates local sessions automatically.
Sessions are memory-only and end on server restart; cookies are HttpOnly/SameSite
Strict and mutations require CSRF plus origin/host checks. The single-worker server
caps concurrency at 16 and trusts no forwarded proxy headers. This is a trusted
local operator tool, not a commissioned public multi-user deployment.

## Inspect research

Acquisition, identity, audits, current findings, and model-ranked entries are
separate counts. A current finding shows its concrete problem, original proof,
expiry, and counterevidence. The evidence-review position is distinct from saved
K2 rank. Engine readiness requires a matching process and fresh heartbeat.

Saved Need/Sales lists preserve run/rank positions through filtering, pagination,
detail links, and reload. Inspect missing fields, evidence, and working alternatives
before acting. Captured HTML appears as normalized text, never executable HTML.
Original-source links navigate separately. Missing/corrupt/expired proof fails closed.

Progress refreshes approximately every 30 seconds while preserving expanded
sections and active controls. Holds remain visible; they do not turn a failed
fetch into a website problem. Identity/source correction adapters are incomplete.

## Review and manual actions

1. Create an immutable offer with service, currency/price, and assumptions; bind a campaign.
2. Retain a verified contact route with current identity and source evidence. The system does not guess email addresses.
3. Establish a dated campaign policy for sender/recipient country, recipient type, channel, language, basis, rule version, and expiry.
4. Check eligibility for the exact business, opportunity, campaign, prediction, and route. Missing or changed context stays held.
5. Record a review. Changed offer, policy, or identity requires a fresh valid review.
6. Perform the appropriate action outside Bizdar, then record the manual attempt. Its time cannot precede its review.

Eligibility checks current business/source/identity, supported language, route,
evidence freshness, campaign/offer, policy, and suppression. A stored policy is
an operator declaration, not independent legal clearance. See
[governance](../governance.md). Declared review capacity is enforced at admission;
scenario effort and conversion assumptions remain operator inputs.

## Reviewed CSV exports

Select explicit review IDs and a saved run, inspect the preview's included/excluded
rows, then acknowledge that selection. Download rechecks current eligibility and
the preview fingerprint. Withdrawal, expiry, opt-out, deleted routes, or changed
context may exclude a reviewed row. Historical rank is not authorization.
Downloaded copies cannot revoke themselves; recheck eligibility before reuse.
Export performs no external delivery.

## Ledger and corrections

Record actual replies, meetings, proposals, payments, refunds, rejections, costs,
and operator time against their real context. Quotes are distinct from cash.
Payments retain deposit/final classification and receipt evidence; refunds refer
to the original payment and obey balance/currency constraints. Money uses exact
decimal strings. Unknown labor cost is not zero.

Corrections append a version and reason without editing history. Valuing existing
time must not duplicate minutes. **Recorded history → Inspect or correct** exposes
the correction chain. **Campaigns & offers** separates quotes, cash, priced costs,
unpriced time, and declared capacity. Reports use one consistent DB snapshot and
current corrections; they are recorded outcomes, not calibrated sales forecasts.

## Recover a pending save

Before a mutation, the tab saves the exact request ID/body in session storage.
After a lost response, use **Retry pending save** with those values. Other writes
stay held until reconciliation. An identical command ID returns the original result;
a changed payload/actor under that ID is rejected.

Pending state survives reload in the same tab. Closing the tab or clearing storage
can remove it. Reconcile the original request against authoritative history before
submitting another ID; an absent UI row does not prove a failed commit. The recovery
copy contains entered data, not authentication secrets.

## Operations and implementation

Operations shows queue age/retries/leases, failures, spending/reservations,
source/evidence expiry, and host memory/disk metrics. Private readiness is cached
for 30 seconds without upstream search/inference. Failed telemetry is unknown.
Full process/volume pressure coverage remains uncommissioned.

The API is in [server.py](../../src/bizdar/api/server.py), with browser assets in
[api/assets](../../src/bizdar/api/assets). The page route is `/` and details use
`/leads/{business_id}`. Typed workflow lives in
[workflow.py](../../src/bizdar/platform/workflow.py),
[exports.py](../../src/bizdar/platform/exports.py),
[sales.py](../../src/bizdar/platform/sales.py), and
[planning.py](../../src/bizdar/platform/planning.py).

See [evaluation](../evaluation.md) for browser/load checks. Synthetic leads or
payments demonstrate software behavior, not useful discovery or actual sales.
