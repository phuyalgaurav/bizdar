"""Current suppression checks; historical lists convey no contact authorization."""

from collections.abc import Sequence
from uuid import UUID

import psycopg
from psycopg.types.json import Jsonb

from bizdar.contracts.api import SuppressionCommand
from bizdar.contracts.registry import validate_message
from bizdar.platform.database import require_idle
from bizdar.platform.jobs import _translate


def suppress(
    conn: psycopg.Connection, command: SuppressionCommand, *, actor: str = "system"
) -> UUID:
    require_idle(conn)
    command = validate_message("api/suppression-command", command.model_dump(mode="json"))
    if not isinstance(actor, str) or not 1 <= len(actor.strip()) <= 100:
        raise ValueError("suppression requires an actor of 1 to 100 characters")
    try:
        with conn.transaction():
            conn.execute("SET LOCAL lock_timeout='5s'")
            conn.execute("SET LOCAL statement_timeout='10s'")
            return conn.execute(
                "SELECT bizdar_suppress_command(%s,%s) AS id",
                (Jsonb(command.model_dump(mode="json")), actor),
            ).fetchone()["id"]
    except psycopg.DatabaseError as error:
        if error.sqlstate == "22023":
            raise ValueError("suppression cannot be delayed or use an invalid time") from error
        _translate(error)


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
