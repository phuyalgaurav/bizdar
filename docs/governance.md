# Source permission, contact eligibility, and suppression

This document describes application controls and operator responsibilities. It is
not a jurisdiction-specific legal opinion. The current acquisition mission has
contact disabled. Public availability does not itself grant reuse or contact
permission, and no model can override a policy hold.

## Source admission

Retain publisher, URL, access method, license/terms basis, allowed use, policy
status, expiry, and raw provenance. Catalog metadata starts unknown until an
explicit policy admits its supported use. Do not treat a successful download as
permission. Refresh/withdrawal checks apply before publication and sales actions.
Use the configured policy and [acquisition path](acquisition.md), rather than
bypassing a denied or unknown source through another producer.

Collect business-relevant data for the declared purpose. Do not infer private
financial capacity from appearance, geography, or review volume. Avoid collecting
unnecessary personal data, and distinguish business identity, operating status,
contact-route verification, and permission to use that route.

## Contact controls

Current action eligibility requires a specific offer, campaign, route, review,
prediction context, and applicable policy. The policy declares sender/recipient
country, recipient type, channel, language, basis, rule version, and validity.
A published phone number or email is not automatic clearance. A tested synthetic
policy row establishes software behavior, not legal permission for a real campaign.

Unknown policy, unsupported language, unresolved identity, stale evidence,
deleted/unverified route, and incompatible or replaced policy hold the action.
Policy activation and supporting evidence are operator responsibilities. The app
records manual attempts and exports reviewed data; it does not send outreach.

## Durable suppression

[platform/suppressions.py](../src/bizdar/platform/suppressions.py) and SQL gates
support business, account, campaign, domain, and contact scopes. Account opt-outs
propagate to existing branches and later-linked businesses. Reparenting, unlinking,
or reimporting does not erase inherited business exclusions. Business-only opt-out
does not silently become account-wide suppression. Account cycles are rejected.

Domain checks use normalized exact/subdomain label boundaries. A hold on
`example.org` includes `shop.example.org`, not `notexample.org`. Actual route and
official-domain context comes from stored records, not optional caller claims.
Suppression is rechecked for current actions and old saved exports. Financial
outcomes for previously performed actions can still be recorded.

Operator suppression commands are audited and idempotent. Worker/reader roles
cannot issue them. A retained historical score or rank never clears an exclusion.

## Retention and restoration

Evidence expiry is recorded per artifact/context and checked when used; expired
evidence is not automatically proof of current conditions. Refresh should create
new capture provenance rather than extending an old observation's timestamp.
Configure retention for the actual source, purpose, and obligations. There is no
claim of comprehensive automatic personal-data erasure or universal retention
schedule in the current implementation.

Keep private credentials, captures, exports, model files, recovery keys, and raw
acceptance outputs out of Git and shared diagnostics. Immutable structured history
can reference bytes beyond an individual capture's expiry, so deletion requires
checking the full reference graph rather than blindly removing digest files.

Encrypted backup is not enough to preserve later objections. The authoritative
hold journal must accompany recovery. A restored database stays quarantined;
old source/contact/policy approvals are invalidated and fresh authenticated hold
replay is required before runtime roles can reopen access. See
[recovery](operations/recovery.md) for the actual procedure and remaining limits.
