# Operator workflow, exports, and sales accounting

The workbench records actions and outcomes; it sends no messages. An imported
business or daily repair prospect is not automatically cleared for contact.
The typed interfaces live in [platform/workflow.py](../src/bizdar/platform/workflow.py),
[exports.py](../src/bizdar/platform/exports.py),
[sales.py](../src/bizdar/platform/sales.py), and
[planning.py](../src/bizdar/platform/planning.py).

## From research to a manual action

1. Create an immutable offer version with service, price/currency, and declared
   assumptions. Bind a campaign to it.
2. Retain a verified contact route tied to source evidence and current identity.
   Targets are canonicalized; the system does not guess email addresses.
3. Establish an applicable, dated campaign policy covering sender/recipient
   country, recipient type, channel, language, basis, rule version, and expiry.
4. Check current action eligibility for the specific business, opportunity,
   campaign, prediction, and route. Missing or mismatched context stays held.
5. Record a review. A changed offer/policy/identity requires a fresh valid review.
6. Perform an appropriate action outside Bizdar, then record that manual attempt.
   Attempt time cannot precede its review.

The gate checks business/offer/campaign status, source admission, current identity
revision and official domain, supported language, unexpired evidence and route,
policy compatibility, and business/account/campaign/domain/contact suppression.
Full provenance and policy audits remain necessary; a typed policy declaration
is not independent legal clearance. See [governance](governance.md).

Declared review capacity is persisted and enforced at its review-admission
boundary. Offer scenarios and low/base/high effort assumptions are operator
inputs. They are not measured conversion rates, forecast profit, or complete
acquisition/backlog allocation.

## Reviewed CSV exports

An export binds a saved run and explicit review IDs. The preview returns current
included rows, exclusions, and a fingerprint. Download requires acknowledgement
of that selection and rechecks each row and preview binding. Source withdrawal,
expiry, opt-out, route deletion, or changed context can exclude a previously
reviewed row. Historical rank position is never an authorization snapshot.

Downloaded copies cannot revoke themselves. Recheck current eligibility before
reusing a saved CSV. Export performs no email or external delivery.

## Exact, append-only accounting

Sales events include replies, meetings, proposals, payments, refunds, and
rejections, linked to their real recorded context. Payments retain deposit/final
classification and receipt evidence. Refunds reference their original payment
and obey currency/balance constraints. Amounts are decimal strings; no floating
point rounding is used for money.

Costs distinguish estimated/actual amounts and priced/unpriced operator time.
Unknown labor cost is not zero. Corrections append a new version with a reason
and retain the original; they do not silently edit financial history. Valuing an
existing time record must not duplicate minutes. Identical command-ID retries
return the original result; changed payload/actor under that ID is rejected.

Campaign reports use one consistent database snapshot and current correction
versions. They show recorded cash after priced actual costs per currency, with
unpriced time and estimates disclosed separately. A quote is not revenue. Current
reports are not matured, censored, independently validated commercial cohorts.

## Pending saves

The browser stores a mutation's exact ID and body in tab session storage before
sending it. A lost response retains that request across reload/sign-in. Retry
sends the same values; editing a form cannot replace an unresolved request.
Other writes are held until it is reconciled. Authentication secrets are not
stored with the pending request.

Closing the tab or clearing storage can remove this recovery copy. Reconcile the
original request ID against authoritative history before resubmitting. An absent
screen row is not proof that a database commit failed. See
[workbench operations](operations/workbench.md).
