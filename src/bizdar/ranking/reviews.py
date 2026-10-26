"""Research ordering over already replayed website problems; no model scores.

This module does not admit candidates. Callers must first replay their current
qualification, source permission, identity, suppression and evidence proofs.
"""

import hashlib
from collections import Counter
from datetime import UTC, datetime
from typing import Literal
from uuid import UUID

from pydantic import Field

from bizdar.contracts.common import PayloadRef, Record, Timestamp
from bizdar.discovery.preview import canonical

POLICY = "website-review-priority-v1"
PROBLEMS = {
    "confirmed_customer_path_failure": (0, "Repeated customer-path failure"),
    "no_website_listed": (1, "Explicit missing website field"),
    "homepage_not_launched": (2, "Unlaunched homepage"),
    "no_official_website_found": (3, "Search-only website finding"),
}


class ReviewContext(Record):
    business_id: UUID
    problem: Literal[
        "confirmed_customer_path_failure",
        "no_website_listed",
        "homepage_not_launched",
        "no_official_website_found",
    ]
    proof_ref: PayloadRef
    valid_until: Timestamp
    failed_categories: int = Field(default=0, ge=0)
    failed_endpoints: int = Field(default=0, ge=0)


def _context(lead):
    problem = lead.get("problem")
    categories = endpoints = 0
    if lead.get("kind") == "website_build_review":
        if problem != "homepage_not_launched":
            raise ValueError("build review has no supported website problem")
    elif lead.get("kind") == "no_website_review":
        if problem not in {"no_website_listed", "no_official_website_found"}:
            raise ValueError("absence review has no supported website problem")
    elif lead.get("current") is True:
        summary = lead["summary"]
        categories = len(set(summary["failed_categories"]))
        endpoints = summary["distinct_failed_endpoints"]
        if categories < 1 or endpoints < 1:
            raise ValueError("repair review has no measured customer-path failure")
        problem = "confirmed_customer_path_failure"
    else:
        raise ValueError("research priority requires an already qualified review")
    return ReviewContext(
        business_id=lead["business_id"],
        problem=problem,
        proof_ref=lead["proof_ref"],
        valid_until=lead["valid_until"],
        failed_categories=categories,
        failed_endpoints=endpoints,
    )


def _key(context):
    return (
        PROBLEMS[context.problem][0],
        -context.failed_categories,
        -context.failed_endpoints,
        -context.valid_until.timestamp(),
        str(context.business_id),
        context.proof_ref,
    )


def rank_reviews(prospects, *, now=None):
    """Problem first, measured repair breadth, original expiry, then stable ID.

    An explicit directory declaration is stronger than search-only absence. A
    placeholder is a directly observed website state. Equal problem indicators do
    not imply equal commercial value; source freshness only decides review order.
    """
    now = now or datetime.now(UTC)
    if now.tzinfo is None:
        raise ValueError("review priority requires an aware cutoff")
    supplied = [(_context(lead), lead) for lead in prospects]
    current = [(c, lead) for c, lead in supplied if c.valid_until > now]
    selected, seen = [], set()
    for context, lead in sorted(current, key=lambda pair: _key(pair[0])):
        if context.business_id in seen:
            continue
        seen.add(context.business_id)
        selected.append((context, lead))
    indicators = Counter(_key(c)[:3] for c, _ in selected)
    entries, ordered = [], []
    for position, (context, lead) in enumerate(selected, 1):
        entry = dict(
            context.model_dump(mode="json"),
            position=position,
            basis=PROBLEMS[context.problem][1],
            same_problem_indicators=indicators[_key(context)[:3]] > 1,
        )
        entries.append(entry)
        ordered.append(dict(lead, review_priority=entry))
    manifest = {"version": POLICY, "ranking_kind": "evidence_review", "entries": entries}
    snapshot = dict(manifest, snapshot_sha256=hashlib.sha256(canonical(manifest)).hexdigest())
    return ordered, snapshot
