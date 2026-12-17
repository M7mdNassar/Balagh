import asyncio
import logging
from collections.abc import Awaitable
from dataclasses import dataclass
from datetime import UTC, datetime
from enum import StrEnum
from time import monotonic
from uuid import UUID, uuid4

from psycopg import AsyncConnection
from psycopg.rows import DictRow
from psycopg.types.json import Jsonb
from pydantic import Field, ValidationError

from balagh.processing.adapters import (
    AdapterError,
    DisabledVision,
    Media,
    MediaResult,
    Storage,
    Telegram,
    Vision,
)
from balagh.processing.database import Database
from balagh.processing.groq import VISION_MODEL, Groq
from balagh.processing.locale import choose, language, tr
from balagh.processing.usage import execution

logger = logging.getLogger(__name__)
LEASE_SECONDS = 60
HEARTBEAT_SECONDS = 15
IMAGE_LIMIT = 5 * 1024 * 1024


class Queue(StrEnum):
    IMAGE = "ai_jobs"
    NOTIFICATION = "notification_jobs"


@dataclass(frozen=True)
class Claim:
    queue: Queue
    job_id: UUID
    token: UUID
    attempt: int


class ImageAnalysis(MediaResult):
    text: str = Field(min_length=1, max_length=1000)


def report_status_message(reference: str, payload: object) -> str:
    messages = {
        "SUBMITTED": (tr("وصلت المعلومات الإضافية وعاد البلاغ إلى قائمة المراجعة.")),
        "UNDER_REVIEW": (tr("البلاغ قيد المراجعة.")),
        "ACCEPTED": (tr("تم قبول البلاغ.")),
        "IN_PROGRESS": (tr("العمل على البلاغ قيد التنفيذ.")),
        "RESOLVED": (tr("تمت معالجة البلاغ وهو بانتظار التحقق.")),
        "DUPLICATE_LINKED": choose(
            "أغلق البلاغ لتكراره وربطه ببلاغ سابق.",
            "Closed as a duplicate and linked to an earlier report.",
        ),
        "CLOSED": (tr("تم إغلاق البلاغ.")),
        "NO_RESPONSE": (tr("تم إغلاق البلاغ لعدم ورود المعلومات المطلوبة.")),
        "REJECTED": (tr("تعذّر قبول البلاغ.")),
        "NEEDS_INFORMATION": (tr("نحتاج معلومات إضافية لمعالجة البلاغ.")),
    }
    if not isinstance(payload, dict) or not isinstance(payload.get("status"), str):
        raise AdapterError("invalid_report_notification", transient=False)
    status = payload["status"]
    key = "NO_RESPONSE" if payload.get("closure_type") == "NO_RESPONSE" else status
    if payload.get("closure_type") == "DUPLICATE_LINKED":
        key = "DUPLICATE_LINKED"
    if key not in messages:
        raise AdapterError("invalid_report_notification", transient=False)
    message = messages[key]
    if payload.get("reply_received") and status in {"ACCEPTED", "IN_PROGRESS"}:
        message = choose(
            "وصل ردك إلى الموظف المسؤول عن البلاغ.",
            "Your reply reached the assigned employee.",
        )
    text = message + tr("\nالرقم المرجعي: ") + reference
    reason = payload.get("reason")
    if status in {"NEEDS_INFORMATION", "REJECTED"} and isinstance(reason, str):
        text += f"\n{reason[:600]}"
    if status == "NEEDS_INFORMATION":
        text += tr("\nللرد، أرسل هذا الأمر ثم أرسل المعلومات:\n/info ") + f"{reference}"
    return text


async def enqueue_notification(
    connection: AsyncConnection[DictRow],
    tenant: UUID,
    recipient: UUID,
    event_type: str,
    event_id: UUID,
    report_id: UUID | None = None,
    payload: dict[str, object] | None = None,
) -> None:
    await connection.execute(
        """
        INSERT INTO notification_jobs
            (municipality_id,recipient_citizen_id,notification_type,idempotency_key,report_id,payload)
        VALUES (%s,%s,%s,%s,%s,%s)
        ON CONFLICT (idempotency_key) DO NOTHING
        """,
        (
            tenant,
            recipient,
            event_type,
            f"{event_type}:{event_id}",
            report_id,
            Jsonb(payload or {}),
        ),
    )


class Jobs:
    def __init__(self, database: Database) -> None:
        self.database = database
        self.capabilities: dict[str, bool] = {}

    async def sample(self, workflow: bool) -> None:
        async with self.database.transaction() as conn:
            await conn.execute(
                """INSERT INTO worker_health
            SELECT m.id,now(),
            (SELECT count(*) FROM notification_jobs WHERE municipality_id=m.id
             AND status IN ('PENDING','FAILED') AND next_attempt_at<=now()),
            (SELECT count(*) FROM notification_jobs WHERE municipality_id=m.id AND status='DEAD'),
            q.pending,q.failed,
            (SELECT count(*) FROM ai_jobs WHERE municipality_id=m.id AND status='FAILED'),%s,
            %s::jsonb || jsonb_build_object('questions_7d',q.recent)
            FROM municipalities m CROSS JOIN LATERAL (
              SELECT count(*) FILTER (WHERE finished_at IS NULL) AS pending,
                count(*) FILTER (WHERE outcome IN
                  ('GENERATION_FAILED','INTERRUPTED','DELIVERY_FAILED')) AS failed,
                jsonb_build_object(
                  'cited',count(*) FILTER (WHERE outcome='ANSWERED'
                    AND cardinality(cited_document_ids)>0 AND finished_at>=now()-interval '7 days'),
                  'abstained',count(*) FILTER (WHERE outcome='ABSTAINED'
                    AND finished_at>=now()-interval '7 days'),
                  'generation_failed',count(*) FILTER (WHERE outcome IN
                    ('GENERATION_FAILED','INTERRUPTED') AND finished_at>=now()-interval '7 days'),
                  'delivery_failed',count(*) FILTER (WHERE outcome='DELIVERY_FAILED'
                    AND finished_at>=now()-interval '7 days')
                ) AS recent
              FROM knowledge_questions WHERE municipality_id=m.id
            ) q WHERE m.is_active
            ON CONFLICT(municipality_id) DO UPDATE SET sampled_at=now(),
            due_notifications=excluded.due_notifications,dead_notifications=excluded.dead_notifications,
            pending_questions=excluded.pending_questions,failed_questions=excluded.failed_questions,
            failed_jobs=excluded.failed_jobs,workflow=excluded.workflow,
            capabilities=excluded.capabilities""",
                (workflow, Jsonb(self.capabilities)),
            )

    async def notification_health(self) -> DictRow:
        async with self.database.transaction() as connection:
            row = await (
                await connection.execute("""
                SELECT count(*) FILTER (WHERE status = 'DEAD') AS dead_count,
                    count(*) FILTER (WHERE status IN ('PENDING', 'FAILED')
                        AND next_attempt_at <= now()) AS due_count,
                    COALESCE(EXTRACT(EPOCH FROM now() - min(next_attempt_at) FILTER (
                        WHERE status IN ('PENDING', 'FAILED') AND next_attempt_at <= now()
                    ))::bigint, 0) AS oldest_due_seconds
                FROM notification_jobs
                """)
            ).fetchone()
        assert row is not None
        return row

    async def reconcile_images(self, report_id: UUID | None = None, limit: int = 100) -> int:
        condition = "AND a.report_id = %s" if report_id else ""
        args = (report_id, limit) if report_id else (limit,)
        async with self.database.transaction() as connection:
            result = await connection.execute(
                f"""
                INSERT INTO ai_jobs (municipality_id,report_id,attachment_id,idempotency_key)
                SELECT a.municipality_id,a.report_id,a.id,'vlm:' || a.id::text
                FROM report_attachments a
                WHERE a.media_type = 'IMAGE' {condition}
                  AND NOT EXISTS (SELECT FROM ai_jobs j WHERE j.attachment_id = a.id)
                ORDER BY a.id LIMIT %s
                ON CONFLICT DO NOTHING
                """,
                args,
            )
            return result.rowcount

    async def recover(self) -> None:
        async with self.database.transaction() as connection:
            await connection.execute("""
                WITH expired AS (
                    SELECT id FROM notification_jobs WHERE lease_expires_at <= now()
                    ORDER BY lease_expires_at LIMIT 100 FOR UPDATE SKIP LOCKED
                ), recovered AS (
                    UPDATE notification_jobs j SET
                        status = CASE WHEN attempt_count >= max_attempts THEN 'DEAD'
                                      ELSE 'FAILED' END,
                        lease_owner = NULL, lease_expires_at = NULL,
                        last_error = 'lease_expired', next_attempt_at = now()
                    FROM expired WHERE j.id = expired.id
                    RETURNING j.id,j.attempt_count
                )
                UPDATE notification_logs l SET delivery_result = 'LEASE_EXPIRED',
                    error_class = 'lease_expired', finished_at = now()
                FROM recovered WHERE l.job_id = recovered.id
                    AND l.attempt = recovered.attempt_count
                """)
            await connection.execute("""
                WITH expired AS (
                    SELECT id FROM ai_jobs WHERE status = 'RUNNING' AND lease_expires_at <= now()
                    ORDER BY lease_expires_at LIMIT 100 FOR UPDATE SKIP LOCKED
                )
                UPDATE ai_jobs j SET
                    status = CASE WHEN attempt_count >= max_attempts THEN 'FAILED'
                                  ELSE 'RETRY_PENDING' END,
                    finished_at = CASE WHEN attempt_count >= max_attempts THEN now() END,
                    lease_owner = NULL, lease_expires_at = NULL,
                    last_error = 'lease_expired', run_after = now()
                FROM expired WHERE j.id = expired.id
                """)

    async def claim(self, queue: Queue, *, job_type: str = "VLM") -> Claim | None:
        token = uuid4()
        is_image = queue == Queue.IMAGE
        due = "run_after" if is_image else "next_attempt_at"
        eligible = "('PENDING','RETRY_PENDING')" if is_image else "('PENDING','FAILED')"
        kind = "AND job_type = %s" if is_image else ""
        if is_image and job_type == "VLM":
            kind += """ AND NOT EXISTS(SELECT FROM app_config c
                WHERE c.municipality_id=ai_jobs.municipality_id AND c.key='ai_controls'
                AND c.value->'disabled' ? 'vision')"""
        params = (job_type, token, LEASE_SECONDS) if is_image else (token, LEASE_SECONDS)
        start = ", status = 'RUNNING', started_at = COALESCE(started_at, now())" if is_image else ""
        async with self.database.transaction() as connection:
            row = await (
                await connection.execute(
                    f"""
                    WITH candidate AS (
                        SELECT id FROM {queue}
                        WHERE status IN {eligible} AND {due} <= now() {kind}
                            AND lease_owner IS NULL AND attempt_count < max_attempts
                        ORDER BY {due}, id LIMIT 1 FOR UPDATE SKIP LOCKED
                    )
                    UPDATE {queue} j SET lease_owner = %s,
                        lease_expires_at = now() + %s * interval '1 second',
                        attempt_count = attempt_count + 1 {start}
                    FROM candidate WHERE j.id = candidate.id
                    RETURNING j.id, j.municipality_id, j.attempt_count
                    """,
                    params,
                )
            ).fetchone()
            if row is None:
                return None
            if not is_image:
                await connection.execute(
                    """
                    INSERT INTO notification_logs (municipality_id,job_id,attempt,delivery_result)
                    VALUES (%s,%s,%s,'STARTED')
                    """,
                    (row["municipality_id"], row["id"], row["attempt_count"]),
                )
            return Claim(queue, row["id"], token, row["attempt_count"])

    async def renew(self, claim: Claim) -> bool:
        async with self.database.transaction() as connection:
            result = await connection.execute(
                f"""
                UPDATE {claim.queue} SET lease_expires_at = now() + %s * interval '1 second'
                WHERE id = %s AND lease_owner = %s AND lease_expires_at > now()
                """,
                (LEASE_SECONDS, claim.job_id, claim.token),
            )
            return result.rowcount == 1

    async def finish(
        self,
        claim: Claim,
        *,
        error: AdapterError | None = None,
        message_id: int | None = None,
        image: ImageAnalysis | None = None,
        duration_ms: int = 0,
    ) -> bool:
        async with self.database.transaction() as connection:
            row = await (
                await connection.execute(
                    f"""
                    SELECT * FROM {claim.queue}
                    WHERE id = %s AND lease_owner = %s AND lease_expires_at > now()
                    FOR UPDATE
                    """,
                    (claim.job_id, claim.token),
                )
            ).fetchone()
            if row is None:
                return False
            if error is None and (
                (claim.queue == Queue.NOTIFICATION and message_id is None)
                or (claim.queue == Queue.IMAGE and image is None)
            ):
                raise ValueError("A successful job requires its queue-specific result.")
            retry = bool(error and error.transient and claim.attempt < row["max_attempts"])
            error_code = error.code if error else None
            # Initial send plus delays of 5 and 10 minutes. Provider rate limits can extend this.
            base = 300 if claim.queue == Queue.NOTIFICATION else 10
            delay = max(base * 2 ** min(claim.attempt - 1, 5), error.retry_after if error else 0)
            if claim.queue == Queue.NOTIFICATION:
                status = ("FAILED" if retry else "DEAD") if error else "SENT"
                await connection.execute(
                    """
                    UPDATE notification_jobs SET status = %s, last_error = %s,
                        lease_owner = NULL, lease_expires_at = NULL,
                        sent_at = CASE WHEN %s = 'SENT' THEN now() END,
                        next_attempt_at = now() + %s * interval '1 second' WHERE id = %s
                    """,
                    (status, error_code, status, delay, claim.job_id),
                )
                await connection.execute(
                    """
                    UPDATE notification_logs SET delivery_result = %s, error_class = %s,
                        telegram_message_id = %s, finished_at = now()
                    WHERE job_id = %s AND attempt = %s
                    """,
                    (
                        "FAILED" if error else "SENT",
                        error_code,
                        message_id,
                        claim.job_id,
                        claim.attempt,
                    ),
                )
            else:
                status = ("RETRY_PENDING" if retry else "FAILED") if error else "SUCCEEDED"
                if error_code in ("monthly_limit", "municipal_pause"):
                    # No provider attempt was made. Recheck later without exhausting retries.
                    await connection.execute(
                        """UPDATE ai_jobs SET status='RETRY_PENDING',last_error=%s,
                           attempt_count=attempt_count-1, lease_owner=NULL,lease_expires_at=NULL,
                           run_after=now()+interval '1 hour' WHERE id=%s""",
                        (error_code, claim.job_id),
                    )
                    return True
                if error_code == "vlm_unconfigured":
                    status = "CANCELLED"
                if image:
                    await connection.execute(
                        """
                        INSERT INTO image_analyses
                            (municipality_id,report_id,attachment_id,description,
                             provider,model,duration_ms)
                        VALUES (%s,%s,%s,%s,%s,%s,%s)
                        """,
                        (
                            row["municipality_id"],
                            row["report_id"],
                            row["attachment_id"],
                            image.text,
                            image.provider,
                            image.model,
                            duration_ms,
                        ),
                    )
                await connection.execute(
                    """
                    UPDATE ai_jobs SET status = %s, last_error = %s, last_duration_ms = %s,
                        lease_owner = NULL, lease_expires_at = NULL,
                        finished_at = CASE WHEN %s THEN NULL ELSE now() END,
                        run_after = now() + %s * interval '1 second' WHERE id = %s
                    """,
                    (status, error_code, duration_ms, retry, delay, claim.job_id),
                )
        logger.info(
            "job_finished",
            extra={
                "fields": {
                    "queue": claim.queue,
                    "job_id": str(claim.job_id),
                    "attempt": claim.attempt,
                    "status": status,
                    "error": error_code,
                    "duration_ms": duration_ms,
                    "job_age_ms": max(
                        0, int((datetime.now(UTC) - row["created_at"]).total_seconds() * 1000)
                    ),
                }
            },
        )
        return True

    async def retry_dead_notification(self, job_id: UUID, operator: str) -> bool:
        """Privileged operator entry point. Authorization belongs to the calling boundary."""
        if not operator.strip() or len(operator) > 128:
            raise ValueError("An operator identifier of at most 128 characters is required")
        async with self.database.transaction() as connection:
            row = await (
                await connection.execute(
                    """
                    UPDATE notification_jobs SET status = 'PENDING', next_attempt_at = now(),
                        max_attempts = attempt_count + 3, last_error = NULL
                    WHERE id = %s AND status = 'DEAD' RETURNING municipality_id
                    """,
                    (job_id,),
                )
            ).fetchone()
            if row is None:
                return False
            await connection.execute(
                """
                INSERT INTO audit_logs
                    (municipality_id,actor_type,action,entity_type,entity_id,metadata)
                VALUES (%s,'SYSTEM','NOTIFICATION_REQUEUED','NOTIFICATION',%s,%s)
                """,
                (row["municipality_id"], job_id, Jsonb({"operator": operator})),
            )
            return True


@dataclass
class Consumer:
    jobs: Jobs
    telegram: Telegram
    storage: Storage
    vision: Vision
    app_url: str | None = None

    async def _load_payload(self, claim: Claim) -> DictRow:
        if claim.queue == Queue.NOTIFICATION:
            query = """
                SELECT c.telegram_user_id,c.is_blocked,
                 (SELECT to_jsonb(tc)->>'locale' FROM telegram_conversations tc
                   WHERE tc.citizen_id=c.id AND tc.municipality_id=c.municipality_id) AS locale,
                 j.notification_type, r.reference, j.payload
                FROM notification_jobs j
                JOIN citizen_accounts c
                    ON (c.municipality_id,c.id) = (j.municipality_id,j.recipient_citizen_id)
                LEFT JOIN reports r
                    ON (r.municipality_id,r.citizen_id,r.id) =
                       (j.municipality_id,j.recipient_citizen_id,j.report_id)
                WHERE j.id = %s AND j.lease_owner = %s AND j.lease_expires_at > now()
            """
        else:
            query = """
                SELECT a.storage_path,a.mime_type,j.municipality_id FROM ai_jobs j
                JOIN report_attachments a ON a.id = j.attachment_id
                WHERE j.id = %s AND j.lease_owner = %s AND j.lease_expires_at > now()
            """
        async with self.jobs.database.transaction() as connection:
            row = await (await connection.execute(query, (claim.job_id, claim.token))).fetchone()
        if row is None:
            raise AdapterError("lease_lost")
        return row

    async def _execute(self, claim: Claim) -> int | ImageAnalysis:
        row = await self._load_payload(claim)
        if claim.queue == Queue.NOTIFICATION:
            language.set(row["locale"] or "ar")
            if row["is_blocked"]:
                raise AdapterError("recipient_blocked", transient=False)
            if row["notification_type"] in {"SUBMITTED", "REPORT_STATUS"}:
                if not row["reference"]:
                    raise AdapterError("report_owner_mismatch", transient=False)
                if row["notification_type"] == "REPORT_STATUS":
                    text = report_status_message(row["reference"], row["payload"])
                else:
                    text = tr("متابعة بلاغك لدى البلدية · الرقم المرجعي: ") + f"{row['reference']}"
                    if row["payload"].get("needs_location") is True:
                        text += tr("\nلتحديد الموقع، أرسل:\n/info ") + f"{row['reference']}"
                    if self.app_url:
                        text += f"\n{self.app_url}"
            elif row["notification_type"] == "QUESTION_FAILED":
                text = choose(
                    "تعذّر إكمال إجابة سؤالك. أرسل /ask للمحاولة مجدداً.",
                    "We couldn't complete your answer. Send /ask to try again.",
                )
            elif row["notification_type"] == "DRAFT_EXPIRED":
                text = tr("انتهت صلاحية مسودة البلاغ. يمكنك بدء بلاغ جديد.")
            else:
                raise AdapterError("invalid_notification_type", transient=False)
            return await self.telegram.send(row["telegram_user_id"], text)
        if isinstance(self.vision, DisabledVision):
            raise AdapterError("vlm_unconfigured", transient=False)
        content = await self.storage.get(row["storage_path"], IMAGE_LIMIT)
        async with execution(
            self.jobs.database,
            row["municipality_id"],
            claim.job_id,
            "vision",
            VISION_MODEL,
            enabled=isinstance(self.vision, Groq),
        ):
            result = await self.vision.describe(Media(content, row["mime_type"]))
            return ImageAnalysis.model_validate(result.model_dump())

    async def process_one(self, queue: Queue) -> bool:
        claim = await self.jobs.claim(queue)
        if claim is None:
            return False
        started = monotonic()
        result: int | ImageAnalysis | None = None
        error: AdapterError | None = None
        try:
            result = await while_leased(self.jobs, claim, self._execute(claim))
        except AdapterError as failure:
            error = failure
        except TimeoutError:
            error = AdapterError("provider_timeout")
        except ValidationError:
            error = AdapterError("invalid_provider_output")
        stored = await self.jobs.finish(
            claim,
            error=error,
            message_id=result if isinstance(result, int) else None,
            image=result if isinstance(result, ImageAnalysis) else None,
            duration_ms=int((monotonic() - started) * 1000),
        )
        if not stored:
            logger.warning("job_lease_lost queue=%s job_id=%s", queue, claim.job_id)
        return True


async def while_leased[T](jobs: Jobs, claim: Claim, action: Awaitable[T]) -> T:
    async def maintain_lease() -> None:
        while True:
            await asyncio.sleep(HEARTBEAT_SECONDS)
            if not await jobs.renew(claim):
                return

    work = asyncio.ensure_future(action)
    heartbeat = asyncio.create_task(maintain_lease())
    try:
        async with asyncio.timeout(45):
            await asyncio.wait((work, heartbeat), return_when=asyncio.FIRST_COMPLETED)
            if heartbeat.done():
                heartbeat.result()
                raise AdapterError("lease_lost")
            return work.result()
    finally:
        work.cancel()
        heartbeat.cancel()
        await asyncio.gather(work, heartbeat, return_exceptions=True)
