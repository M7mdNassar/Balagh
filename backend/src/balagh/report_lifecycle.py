"""Atomic report status, history, audit and citizen delivery writes."""

import logging
from datetime import UTC, datetime, timedelta
from uuid import UUID

from psycopg import AsyncConnection, sql
from psycopg.rows import DictRow
from psycopg.types.json import Jsonb

from balagh.processing.jobs import enqueue_notification

logger = logging.getLogger(__name__)


async def information_fields(
    connection: AsyncConnection[DictRow],
    tenant: UUID,
    prompt: str | None,
) -> dict[str, object]:
    row = await (
        await connection.execute(
            "SELECT value FROM app_config WHERE municipality_id=%s AND key='information_wait_days'",
            (tenant,),
        )
    ).fetchone()
    days = row["value"] if row else 7
    if type(days) is not int or not 1 <= days <= 365:
        logger.warning("invalid_information_wait_days_using_default")
        days = 7
    started = datetime.now(UTC)
    return {
        "information_requested_at": started,
        "information_due_at": started + timedelta(days=days),
        "information_prompt": prompt,
    }


async def audit_report(
    connection: AsyncConnection[DictRow],
    report: DictRow,
    action: str,
    actor: UUID | None,
    metadata: dict[str, object],
) -> None:
    await connection.execute(
        """
        INSERT INTO audit_logs (municipality_id,actor_type,actor_id,action,entity_type,
                                entity_id,metadata)
        VALUES (%s,%s,%s,%s,'REPORT',%s,%s)
        """,
        (
            report["municipality_id"],
            "STAFF" if actor else "SYSTEM",
            actor,
            action,
            report["id"],
            Jsonb(metadata),
        ),
    )


async def change_status(
    connection: AsyncConnection[DictRow],
    report: DictRow,
    status: str,
    *,
    action: str,
    actor: UUID | None = None,
    reason: str | None = None,
    citizen_reason: str | None = None,
    fields: dict[str, object] | None = None,
) -> int:
    """Persist a validated transition while the caller holds the report row lock."""
    updates = {"status": status, "version": report["version"] + 1, **(fields or {})}
    assignments = sql.SQL(", ").join(
        sql.SQL("{} = %s").format(sql.Identifier(column)) for column in updates
    )
    await connection.execute(
        sql.SQL("UPDATE reports SET {} WHERE municipality_id=%s AND id=%s").format(assignments),
        (*updates.values(), report["municipality_id"], report["id"]),
    )
    history = await (
        await connection.execute(
            """
        INSERT INTO report_status_history (municipality_id,report_id,previous_status,new_status,
            actor_type,actor_id,reason,citizen_visible)
        VALUES (%s,%s,%s,%s,%s,%s,%s,%s) RETURNING id
        """,
            (
                report["municipality_id"],
                report["id"],
                report["status"],
                status,
                "STAFF" if actor else "SYSTEM",
                actor,
                reason,
                True,  # The public projection contains status and time only.
            ),
        )
    ).fetchone()
    assert history is not None
    await audit_report(
        connection,
        report,
        action,
        actor,
        {
            "previous_status": report["status"],
            "new_status": status,
            "version": updates["version"],
        },
    )
    await enqueue_notification(
        connection,
        report["municipality_id"],
        report["citizen_id"],
        "REPORT_STATUS",
        history["id"],
        report["id"],
        {
            "status": status,
            "reply_received": action == "INFO_PROVIDED",
            "reason": citizen_reason,
            "closure_type": updates.get("closure_type"),
        },
    )
    return int(updates["version"])
