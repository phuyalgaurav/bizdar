"""Reviewed CSV generation from current eligibility; stored ranks convey no permission."""

import csv
import io
import re
from collections.abc import Sequence
from uuid import UUID

import psycopg

from bizdar.platform.database import require_idle
from bizdar.platform.jobs import InputConflictError
from bizdar.platform.workflow import EligibilityError

FIELDS = (
    "rank_position",
    "business",
    "country",
    "business_id",
    "opportunity_id",
    "prediction_id",
    "channel",
    "target",
    "official_domain",
    "language",
    "offer",
    "quoted_amount",
    "currency",
    "maturity",
    "source",
    "source_url",
    "source_policy_rule",
    "license_evidence_ref",
    "evidence_ref",
)


def safe_cell(value) -> str:
    """Keep CSV quoting and spreadsheet formula protection as separate requirements."""
    text = "" if value is None else str(value)
    # BOM/whitespace/control prefixes must not disguise a formula introducer.
    significant = text.lstrip("\ufeff \t\r\n\v\f")
    while significant and (significant[0].isspace() or significant[0] == "\ufeff"):
        significant = significant[1:]
    if significant.startswith(("=", "+", "-", "@")) or any(
        ord(c) < 32 or ord(c) == 127 for c in text
    ):
        text = "'" + text
    return text


def _ids(review_ids: Sequence[UUID]) -> list[UUID]:
    ids = list(review_ids)
    if (
        not 1 <= len(ids) <= 200
        or any(not isinstance(value, UUID) for value in ids)
        or len(set(ids)) != len(ids)
    ):
        raise ValueError("export requires 1 to 200 distinct review UUIDs")
    return sorted(ids)


def preview_export(conn: psycopg.Connection, run_id: UUID, review_ids: Sequence[UUID]) -> dict:
    require_idle(conn)
    return conn.execute(
        "SELECT bizdar_export_preview(%s,%s) AS preview", (run_id, _ids(review_ids))
    ).fetchone()["preview"]


def reviewed_csv(
    conn: psycopg.Connection,
    *,
    export_id: UUID,
    run_id: UUID,
    review_ids: Sequence[UUID],
    expected_fingerprint: str,
    actor: str,
) -> bytes:
    """A repeated download rechecks eligibility and never returns an old cached CSV."""
    require_idle(conn)
    if not re.fullmatch(r"[a-f0-9]{64}", expected_fingerprint):
        raise ValueError("export requires the exact reviewed preview fingerprint")
    if not isinstance(actor, str) or not 1 <= len(actor.strip()) <= 100:
        raise ValueError("export requires an operator identity")
    ids = _ids(review_ids)
    try:
        with conn.transaction():
            conn.execute("SET LOCAL lock_timeout='5s'")
            conn.execute("SET LOCAL statement_timeout='10s'")
            preview = conn.execute(
                "SELECT bizdar_record_export(%s,%s,%s,%s,%s) AS preview",
                (export_id, run_id, ids, expected_fingerprint, actor),
            ).fetchone()["preview"]
    except psycopg.DatabaseError as error:
        if error.sqlstate == "BZ001":
            raise InputConflictError("export ID reused with different reviewed inputs") from error
        if error.sqlstate == "BZ003":
            raise EligibilityError(
                "export content or eligibility changed; review a fresh preview"
            ) from error
        raise
    output = io.StringIO(newline="")
    writer = csv.writer(output, lineterminator="\r\n", quoting=csv.QUOTE_ALL)
    writer.writerow(FIELDS)
    for row in preview["rows"]:
        writer.writerow([safe_cell(row.get(field)) for field in FIELDS])
    return output.getvalue().encode("utf-8")
