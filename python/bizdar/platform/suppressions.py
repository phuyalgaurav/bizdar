"""Current suppression checks; historical lists convey no contact authorization."""

from collections.abc import Sequence
from uuid import UUID

import psycopg

from bizdar.contracts.api import SuppressionCommand
from bizdar.contracts.registry import validate_message
from bizdar.platform.database import require_idle


def suppress(conn: psycopg.Connection, command: SuppressionCommand) -> UUID:
    require_idle(conn)
    command = validate_message("api/suppression-command", command.model_dump(mode="json"))
    with conn.transaction():
        now = conn.execute("SELECT clock_timestamp() AS now").fetchone()["now"]
        if command.effective_at > now:
            raise ValueError("suppression cannot be delayed into the future")
        row = conn.execute(
            """
            INSERT INTO suppressions(id, scope, target_key, reason, effective_at)
            VALUES (%s,%s,%s,%s,%s)
            ON CONFLICT(scope, target_key) DO UPDATE
                SET effective_at = least(suppressions.effective_at, EXCLUDED.effective_at)
            RETURNING id
        """,
            (
                command.suppression_id,
                command.scope,
                command.target_key,
                command.reason,
                command.effective_at,
            ),
        ).fetchone()
        return row["id"]


def eligible_business_ids(
    conn: psycopg.Connection,
    ids: Sequence[UUID],
    *,
    campaign_id: UUID | None = None,
    domain: str | None = None,
    contact_hash: str | None = None,
) -> list[UUID]:
    """Suppression-only filtering, not full jurisdiction/channel eligibility.

    Domain/contact arguments describe one action context. Group export rows by their
    actual context; never omit a known contact/domain to bypass its suppression.
    """
    require_idle(conn)
    return [
        row["id"]
        for row in conn.execute(
            """
        SELECT b.id FROM unnest(%s::uuid[]) WITH ORDINALITY AS input(id, position)
        JOIN businesses b ON b.id = input.id
        WHERE NOT bizdar_is_suppressed(b.id, %s, %s, %s)
        ORDER BY input.position
    """,
            (list(ids), campaign_id, domain, contact_hash),
        )
    ]
