# Ranking and qualification

Bizdar separates live evidence-review order, measured repair order, and saved
model ranks. These share current evidence checks but answer different questions.
None is a calibrated purchase-probability model.

## Live evidence review order

[ranking/reviews.py](../src/bizdar/ranking/reviews.py) orders already qualified
findings under `website-review-priority-v1`: repeated customer-path failures,
explicit missing website fields, unlaunched homepages, then search-only absence.
Within repair findings it uses failed categories/endpoints; original proof expiry
and stable IDs break remaining ties. It keeps one position per business and
returns a content-hashed snapshot bound to the proof. It neither admits leads nor
adds model scores. Unknown model assessments can still have a qualified finding
in this separate review queue.

## Measured repair prospects

[delivery.py](../src/bizdar/discovery/delivery.py) qualifies a corroborated
business only when current replay establishes repeated 404/410 responses on all
known offered customer-action paths, reconciled accounting, and a reachable entry
page for context. A working customer path, offered phone/email link, or unchecked
alternative prevents automatic target qualification. Offered forms and external
contact routes remain unverified alternatives, not evidence of blockage. An isolated broken link stays
a diagnostic finding in System.
Source policy, identity revision, evidence freshness, and suppression must remain
valid. Caller-provided fault counts cannot replace the immutable observations.

Order is lexicographic:

1. Number of affected customer-action categories, descending.
2. Number of distinct confirmed missing endpoints, descending.
3. Most recent fault observation, descending.
4. Stable business identifier for equal evidence.

Categories are home, contact, quote, and booking. The stable tie-break has no
commercial meaning. Working alternatives and uncertainty remain visible. A failed
footer link with a working header route supports a specific repair finding, not
a conclusion that the business has no contact method, and does not qualify it as
an automatic target. Policy v2 invalidates old target heads until stronger proof
is available. Buying intent is `unknown`
and purchase probability is null.

## Model-based provisional ranks

[features/assess.py](../src/bizdar/features/assess.py) produces structured
service assessments from replayable evidence packets and typed K2 decisions.
The packet carries business identity, language, cutoff, source spans, capture
provenance, missing fields, and expiry. Assessment validation checks evidence
references and unsupported/unknown states before ranking.

[ranking/provisional.py](../src/bizdar/ranking/provisional.py) requires the
pinned model revision, valid feature hash, provisional maturity, and null
`p_paid_90`. It excludes unresolved/unsupported need, zero observed gap, stale
evidence, disallowed research, suppression, and closed/disputed businesses.
Sales mode additionally requires contact eligibility and excludes negative intent.
The current implementation excludes severity-zero cases in both modes.

Automatic “Website problem research” scores current placeholder homepages for
`website_creation` and other corroborated sites for `website_repair`. Ranking
requires a supported model assessment plus the matching independently replayed
problem: an unlaunched placeholder homepage or corroborated explicit directory
website gap for creation, or the stricter blocked
customer-journey proof for repair. A resumed publication rechecks the problem
before storing entries. Unknown model answers remain excluded, even when a
measured problem is visible in Opportunities. Existing repair-only snapshots keep
their original semantics; neither list establishes purchasing intent.

“No website found” results replay complete name and phone searches against the
current registry record. They appear in Opportunities with their listing links
and check time. These search-only findings have no model rank; the directory-gap
handoff additionally requires a captured literal missing-website field. Do not report these results
as model-ranked entries or purchasing probabilities.

| Mode | Ordering before stable identifiers |
|---|---|
| Need | Severity descending, latest supporting evidence descending, fewer missing fields. |
| Sales | Supported intent tier descending, severity descending, latest evidence descending, fewer missing fields. |

One primary opportunity is selected per business and known purchasing account.
Positions are unique; equal substantive evidence is disclosed as tied. Shuffling
the input cohort does not change its normalized snapshot hash. The system never
adds random jitter to create apparently different quality scores.

The severity rubric uses ordinal classes 0–4, from no supported gap to a critical
supported gap; unknown is separate. These classes and model decision probabilities
are not calibrated customer buying probabilities. The saved record includes
policy/model/input versions, explicit sort reasons, and exclusions.

## Persistence and current eligibility

A rank calculation returns a snapshot. A separate fenced publication worker
replays assessments and captures and stores relational predictions/entries.
See [database](database.md). The API reads the saved snapshot; filters and cursor
pagination preserve its original positions.

An explicit directory website gap can enter website-creation need research with
`business_verified` identity. This corroborates the registered business without
claiming an owned website. The official URL/domain stays empty; captured directory
text remains third-party evidence and buying intent stays unknown. The worker
and publisher replay the current registry, literal website field, complete
counter-search, and original proof expiry. Model confidence thresholds still apply.
Search-only absence findings are not admitted through this path.

A historical rank never authorizes a current sales action. The action gate
rechecks business/source/identity, evidence, policy, offer, route, review context,
and suppression. A formerly eligible record can be held while its historical
rank remains inspectable.

## What would justify stronger claims

Service need, intent evidence, probability of payment, and contribution after costs
need separate labels and validation. Outcome modeling requires a declared offer,
channel/contact policy, prediction horizon, and matured or correctly censored real
sales outcomes. Operator-supplied low/base/high offer scenarios remain scenarios.

There is no validated production payment-probability model or learned profit
optimizer. Promote stronger ranking claims only after independent evidence labels,
paired held-out comparisons, and
prospective commercial checks described in [evaluation](evaluation.md).
