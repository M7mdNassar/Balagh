import asyncio
import logging
from datetime import UTC, datetime

from balagh.processing.adapters import AdapterError, Storage
from balagh.processing.database import Database
from balagh.processing.jobs import enqueue_notification
from balagh.report_lifecycle import change_status

logger = logging.getLogger(__name__)


async def close_unanswered_reports(database: Database) -> int:
    async with database.transaction() as connection:
        rows = await (
            await connection.execute("""
            SELECT id,municipality_id,citizen_id,status,version FROM reports
            WHERE status='NEEDS_INFORMATION' AND information_due_at <= now()
            ORDER BY information_due_at,id LIMIT 20 FOR UPDATE SKIP LOCKED
        """)
        ).fetchall()
        for report in rows:
            await change_status(
                connection,
                report,
                "CLOSED",
                action="AUTO_CLOSED",
                fields={"closure_type": "NO_RESPONSE", "closed_at": datetime.now(UTC)},
            )
    return len(rows)


async def expire_drafts(database: Database) -> int:
    """Lock conversations before drafts, in the same order as intake."""
    async with database.transaction() as connection:
        rows = await (
            await connection.execute("""
                SELECT d.id,d.municipality_id,c.citizen_id
                FROM telegram_conversations c
                JOIN report_drafts d ON d.id = c.active_draft_id
                WHERE d.ended_at IS NULL AND d.expires_at <= now()
                ORDER BY d.expires_at LIMIT 50
                FOR UPDATE OF c SKIP LOCKED
                """)
        ).fetchall()
        for row in rows:
            result = await connection.execute(
                """
                UPDATE report_drafts SET ended_at = now(), voice_file_id = NULL
                WHERE id = %s AND ended_at IS NULL AND expires_at <= now()
                """,
                (row["id"],),
            )
            if not result.rowcount:
                continue
            await connection.execute(
                """
                UPDATE telegram_conversations SET active_draft_id = NULL,
                    state = 'IDLE', updated_at = clock_timestamp()
                WHERE citizen_id = %s AND active_draft_id = %s
                """,
                (row["citizen_id"], row["id"]),
            )
            await enqueue_notification(
                connection,
                row["municipality_id"],
                row["citizen_id"],
                "DRAFT_EXPIRED",
                row["id"],
            )
    return len(rows)


async def purge_old_drafts(
    database: Database, storage: Storage, *, stopped: asyncio.Event | None = None
) -> None:
    async with database.transaction() as connection:
        revision = await (
            await connection.execute("SELECT version_num FROM alembic_version")
        ).fetchone()
        if revision and revision["version_num"] >= "0023":
            await connection.execute("""
                UPDATE knowledge_questions SET mini_answer=NULL
                WHERE mini_answer IS NOT NULL AND finished_at<=now()-interval '10 minutes'
            """)
        objects = await (
            await connection.execute("""
                SELECT storage_path, id AS attachment_id FROM draft_attachments a
                WHERE EXISTS (SELECT FROM report_drafts d WHERE d.id = a.draft_id
                              AND d.ended_at <= now() - interval '7 days')
                ORDER BY id LIMIT 20
                """)
        ).fetchall()
        abandoned_uploads = await (
            await connection.execute("""
                SELECT storage_path FROM draft_upload_intents
                WHERE created_at <= now() - interval '1 hour' ORDER BY created_at LIMIT 20
                """)
        ).fetchall()
    for row in [*objects, *abandoned_uploads]:
        if stopped is not None and stopped.is_set():
            return
        try:
            async with asyncio.timeout(2):
                await storage.delete(row["storage_path"])
        except (AdapterError, TimeoutError):
            logger.warning("draft_media_cleanup_deferred")
            continue
        async with database.transaction() as connection:
            if "attachment_id" in row:
                await connection.execute(
                    "DELETE FROM draft_attachments WHERE id = %s", (row["attachment_id"],)
                )
            else:
                await connection.execute(
                    "DELETE FROM draft_upload_intents WHERE storage_path = %s",
                    (row["storage_path"],),
                )
    if stopped is not None and stopped.is_set():
        return
    async with database.transaction() as connection:
        await connection.execute("""
            DELETE FROM report_drafts WHERE id IN (
                SELECT d.id FROM report_drafts d
                WHERE d.ended_at <= now() - interval '7 days'
                    AND NOT EXISTS (SELECT FROM draft_attachments a WHERE a.draft_id = d.id)
                    AND NOT EXISTS (SELECT FROM telegram_conversations c
                                    WHERE c.active_draft_id = d.id)
                ORDER BY d.ended_at LIMIT 50 FOR UPDATE SKIP LOCKED
            )
            """)
        await connection.execute("""
            DELETE FROM notification_logs WHERE id IN (
                SELECT id FROM notification_logs
                WHERE finished_at <= now() - interval '90 days'
                ORDER BY finished_at LIMIT 100 FOR UPDATE SKIP LOCKED
            )
            """)
