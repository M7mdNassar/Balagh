import asyncio
import base64
import logging
import re
from contextlib import nullcontext
from dataclasses import dataclass, field
from datetime import UTC, datetime
from time import monotonic
from uuid import UUID, uuid4

from psycopg import AsyncConnection, AsyncPipeline
from psycopg import Error as DatabaseError
from psycopg.rows import DictRow
from pydantic import ValidationError

from balagh.citizen import issue_token
from balagh.knowledge.service import enqueue as enqueue_question
from balagh.location import conflicting_entrances, normalize_arabic, written_area, written_quality
from balagh.processing.adapters import (
    ASR,
    AdapterError,
    DisabledASR,
    Media,
    MediaResult,
    Storage,
    Telegram,
)
from balagh.processing.adapters import image_media as validate_image
from balagh.processing.database import Database
from balagh.processing.groq import ASR_MODEL, Groq
from balagh.processing.jobs import IMAGE_LIMIT, Jobs, enqueue_notification
from balagh.processing.locale import category as category_label
from balagh.processing.locale import choose, language, tr
from balagh.processing.telegram import (
    Button,
    Input,
    Keyboard,
    LocationButton,
    LocationKeyboard,
    Prompt,
    TextEntity,
)
from balagh.processing.usage import execution
from balagh.report_lifecycle import audit_report, change_status, information_fields

logger = logging.getLogger(__name__)
MAX_VOICE_BYTES = 5 * 1024 * 1024
MAX_VOICE_SECONDS = 60
MAX_DESCRIPTION = 3000
MAX_LOCATION = 300


def report_reference(report_id: UUID) -> str:
    return f"BLG-{report_id.hex.upper()}"


class UpdateBusy(Exception):
    pass


@dataclass(frozen=True)
class MediaWork:
    draft_id: UUID
    state: str
    revision: object
    kind: str
    nonce: UUID | None
    file_id: str
    storage_path: str | None = None


@dataclass
class Intake:
    database: Database
    jobs: Jobs
    telegram: Telegram
    storage: Storage
    asr: ASR
    municipality_id: UUID
    media_slots: asyncio.Semaphore = field(default_factory=lambda: asyncio.Semaphore(2))
    report_workflow_enabled: bool = False
    tracking_origin: str | None = None
    tracking_ttl: int = 180
    citizen_rag_enabled: bool = False
    mini_app_enabled: bool = False

    async def _complete(
        self, connection: AsyncConnection[DictRow], event: Input, token: UUID
    ) -> None:
        result = await connection.execute(
            """
            UPDATE telegram_updates SET processing_status = 'PROCESSED',
                claim_token = NULL, lease_expires_at = NULL
            WHERE update_id = %s AND claim_token = %s AND lease_expires_at > clock_timestamp()
            """,
            (event.update_id, token),
        )
        if result.rowcount != 1:
            raise UpdateBusy

    async def _relinquish(self, event: Input, token: UUID) -> None:
        async with self.database.transaction() as connection:
            await connection.execute(
                """
                UPDATE telegram_updates SET processing_status = 'FAILED',
                    claim_token = NULL, lease_expires_at = NULL
                WHERE update_id = %s AND claim_token = %s
                """,
                (event.update_id, token),
            )

    async def _claim_conversation(
        self, connection: AsyncConnection[DictRow], event: Input, token: UUID
    ) -> tuple[bool, DictRow | None]:
        # Both account paths depend on the lease. Replays cannot touch last_seen_at.
        claim = """
            INSERT INTO telegram_updates (update_id,processing_status,claim_token,lease_expires_at)
            VALUES (%s,'PROCESSING',%s,now() + interval '60 seconds')
            ON CONFLICT (update_id) DO UPDATE SET processing_status = 'PROCESSING',
                claim_token = EXCLUDED.claim_token, lease_expires_at = EXCLUDED.lease_expires_at
            WHERE telegram_updates.processing_status = 'FAILED'
                OR (telegram_updates.processing_status = 'PROCESSING'
                    AND (telegram_updates.lease_expires_at IS NULL
                         OR telegram_updates.lease_expires_at <= now()))
            RETURNING update_id"""
        if event.text and event.text.strip() in {
            "/start",
            "/start ask",
            "/start report",
            "/start track",
        }:
            account_sql = """
                INSERT INTO citizen_accounts
                    (municipality_id,telegram_user_id,display_name,language_code)
                SELECT id,%s,%s,%s FROM municipalities WHERE id = %s AND is_active
                AND EXISTS (SELECT FROM claimed)
                ON CONFLICT (telegram_user_id) DO UPDATE SET last_seen_at = now()
                WHERE citizen_accounts.municipality_id = EXCLUDED.municipality_id
                RETURNING id,is_blocked"""
            params: tuple[object, ...] = (
                event.sender.id,
                event.sender.first_name,
                event.sender.language_code,
                self.municipality_id,
            )
        else:
            account_sql = """
                UPDATE citizen_accounts c SET last_seen_at = now()
                FROM municipalities m
                WHERE c.municipality_id = m.id AND m.is_active
                    AND c.municipality_id = %s AND c.telegram_user_id = %s
                AND EXISTS (SELECT FROM claimed)
                RETURNING c.id,c.is_blocked"""
            params = (self.municipality_id, event.sender.id)
        # Bootstrap in the same round trip. Keep the following locking read
        # separate so a concurrent first message sees the committed conversation.
        row = await (
            await connection.execute(
                f"""WITH claimed AS ({claim}), account AS ({account_sql}), ensure_conversation AS (
                    INSERT INTO telegram_conversations (citizen_id,municipality_id)
                    SELECT id,%s FROM account WHERE NOT is_blocked
                    ON CONFLICT (citizen_id) DO NOTHING
                ) SELECT (SELECT id FROM account WHERE NOT is_blocked) AS id FROM claimed""",
                (event.update_id, token, *params, self.municipality_id),
            )
        ).fetchone()
        if row is None:
            # Use a fresh snapshot after a conflicting insert has committed.
            prior = await (
                await connection.execute(
                    "SELECT processing_status FROM telegram_updates WHERE update_id=%s",
                    (event.update_id,),
                )
            ).fetchone()
            if prior and prior["processing_status"] == "PROCESSED":
                return False, None
            raise UpdateBusy
        return True, await self._read_conversation(connection, row["id"]) if row["id"] else None

    async def _read_conversation(
        self, connection: AsyncConnection[DictRow], citizen_id: UUID
    ) -> DictRow | None:
        conversation = await (
            await connection.execute(
                """
                SELECT citizen_id,state,active_draft_id,awaiting_report_id,updated_at,
                 (to_jsonb(tc)->>'question_until')::timestamptz AS question_until,
                  to_jsonb(tc)->>'locale' AS locale
                FROM telegram_conversations tc WHERE citizen_id = %s AND municipality_id = %s
                FOR UPDATE
                """,
                (citizen_id, self.municipality_id),
            )
        ).fetchone()
        if conversation is None:
            return None
        if conversation["active_draft_id"] is None:
            return {"id": None, "client_nonce": None, "expired": False, **conversation}
        # Read the draft in a fresh snapshot after acquiring its conversation lock.
        # A joined SELECT FOR UPDATE OF c can return pre-lock draft fields after waiting.
        draft = await (
            await connection.execute(
                """
                SELECT *,expires_at <= clock_timestamp() AS expired
                FROM report_drafts WHERE id = %s AND municipality_id = %s
                """,
                (conversation["active_draft_id"], self.municipality_id),
            )
        ).fetchone()
        assert draft is not None
        return {**draft, **conversation}

    async def _set_state(
        self,
        connection: AsyncConnection[DictRow],
        citizen_id: UUID,
        state: str,
        draft_id: UUID | None,
        *,
        refresh: DictRow | None = None,
        rotate_nonce: bool = False,
    ) -> None:
        result = await connection.execute(
            """
            WITH changed AS (
                UPDATE telegram_conversations SET state = %s, active_draft_id = %s,
                    updated_at = clock_timestamp() WHERE citizen_id = %s
                RETURNING active_draft_id,state
            )
            UPDATE report_drafts d SET expires_at = now() + interval '30 minutes',
                client_nonce=CASE WHEN %s THEN gen_random_uuid() ELSE d.client_nonce END
            FROM changed WHERE d.id = changed.active_draft_id
            RETURNING d.*,changed.state
            """,
            (state, draft_id, citizen_id, rotate_nonce),
        )
        if refresh is not None:
            changed = await result.fetchone()
            if not changed:
                raise UpdateBusy
            refresh.update(changed)

    async def _end(
        self,
        connection: AsyncConnection[DictRow],
        draft: DictRow,
        *,
        expired: bool = False,
    ) -> None:
        await connection.execute(
            """
            UPDATE report_drafts SET ended_at = now(), voice_file_id = NULL WHERE id = %s
            """,
            (draft["id"],),
        )
        await self._set_state(connection, draft["citizen_id"], "IDLE", None)
        if expired:
            await enqueue_notification(
                connection, self.municipality_id, draft["citizen_id"], "DRAFT_EXPIRED", draft["id"]
            )

    async def _begin(self, connection: AsyncConnection[DictRow], citizen_id: UUID) -> DictRow:
        # The conversation is already locked. Return only the values used by
        # the category prompt, including the database-generated single-use nonce.
        row = await (
            await connection.execute(
                """WITH draft AS (
                    INSERT INTO report_drafts (municipality_id,citizen_id,expires_at)
                    VALUES (%s,%s,now() + interval '30 minutes')
                    RETURNING id,citizen_id,municipality_id,client_nonce
                )
                UPDATE telegram_conversations tc
                SET state='AWAITING_CATEGORY',active_draft_id=d.id,updated_at=clock_timestamp()
                FROM draft d WHERE tc.citizen_id=d.citizen_id
                    AND tc.municipality_id=d.municipality_id
                RETURNING tc.state,d.client_nonce""",
                (self.municipality_id, citizen_id),
            )
        ).fetchone()
        assert row is not None
        return row

    async def _prompt(
        self,
        connection: AsyncConnection[DictRow],
        recipient: int,
        draft: DictRow,
        notice: str = "",
        *,
        editing_voice: bool = False,
    ) -> Prompt:
        nonce = draft["client_nonce"]
        state = draft["state"]
        buttons: list[Button] = []

        def button(text: str, action: str) -> None:
            buttons.append(Button(text=text, callback_data=f"{action}:{nonce.hex}"))

        if state == "IDLE":
            menu = [[Button(text=choose("تقديم بلاغ", "New report"), callback_data="new")]]
            text = choose(
                "أهلاً بك في بلاغ. أبلغ عن مشكلة في الحي وتابعها مع البلدية.",
                "Welcome to Balagh. Report a local issue and follow its progress.",
            )
            if self.citizen_rag_enabled:
                menu.append([Button(text=tr("اسأل البلدية"), callback_data="ask")])
                text += choose(
                    "\nللاستفسار عن خدمة دون تقديم بلاغ، اختر «اسأل البلدية».",
                    "\nFor service questions, choose Ask the Municipality.",
                )
            if self.tracking_origin:
                menu.extend(
                    [
                        [Button(text=choose("بلاغاتي", "My reports"), callback_data="track")],
                        [
                            Button(
                                text=choose("فتح الموقع", "Open website"), url=self.tracking_origin
                            )
                        ],
                    ]
                )
            help_button = Button(text=choose("المساعدة", "Help"), callback_data="help")
            if not draft.get("locale"):
                text = "اختر لغتك · Choose your language\n\n" + text
                menu.insert(0, self.languages())
                menu.append([help_button])
            else:
                menu.append(
                    [help_button, Button(text="العربية / English", callback_data="language")]
                )
            return Prompt(
                chat_id=recipient,
                text=f"{notice}\n\n{text}" if notice else text,
                reply_markup=Keyboard(inline_keyboard=menu),
            )

        match state:
            case "AWAITING_CATEGORY":
                text = tr("اختر تصنيف البلاغ.")
                rows = await (
                    await connection.execute(
                        """
                        SELECT id,slug,name FROM issue_categories WHERE municipality_id = %s
                        AND is_active ORDER BY slug
                        """,
                        (self.municipality_id,),
                    )
                ).fetchall()
                for row in rows:
                    encoded = base64.urlsafe_b64encode(row["id"].bytes).decode().rstrip("=")
                    button(category_label(row["slug"], row["name"])[:64], f"c{encoded}")
                if not buttons:
                    text = tr("لا توجد تصنيفات متاحة الآن.")
            case "AWAITING_DESCRIPTION":
                if isinstance(self.asr, DisabledASR):
                    text = tr("اكتب وصف المشكلة بالعربية.")
                else:
                    text = tr("أرسل وصفاً نصياً أو تسجيلاً صوتياً بالعربية.")
                    text += choose(
                        "\nللتسجيل حتى دقيقة واحدة. راجع النص وعدّله قبل اعتماده.",
                        "\nVoice notes can be up to one minute. Review and edit the transcript.",
                    )
                    if draft["voice_file_id"]:
                        button((tr("إعادة المحاولة")), "retry")
            case "AWAITING_VOICE_CONFIRM":
                text = f"{draft['description']}\n\n"
                if editing_voice:
                    text += tr("أرسل النص المصحّح كاملاً في رسالة واحدة.")
                    button(tr("رجوع"), "resume")
                else:
                    text += tr("هل النص صحيح؟")
                    button(tr("تأكيد النص"), "voice")
                    button(tr("تعديل النص"), "editvoice")
            case "AWAITING_CLARIFICATION":
                text = tr("ما المشكلة التي لاحظتها؟ أضف تفصيلاً قصيراً يساعد على فهم البلاغ.")
                button((tr("المتابعة بالنص الحالي")), "skipdetail")
            case "AWAITING_MEDIA":
                text = (
                    tr("أرسل حتى ثلاث صور (")
                    + f"{draft['media_count']}"
                    + tr("/3)، أو انتقل إلى الموقع.")
                )
                text += choose(
                    "\nصوّر المشكلة فقط وتجنّب إظهار الوجوه ولوحات السيارات.",
                    "\nShow the issue only. Avoid faces and license plates.",
                )
                if draft["media_count"]:
                    button((tr("متابعة بالصور المرفقة")), "done")
                else:
                    button((tr("متابعة بدون صور")), "skip")
            case "AWAITING_LOCATION":
                button((tr("أنا في مكان المشكلة")), "mygps")
                if not draft["location_clarified"]:
                    text = tr(
                        "أرسل نقطة موقع المشكلة من قائمة المرفقات، أو اكتب اسم الحي ومعلماً قريباً."
                    )
                elif written_quality(draft["location_text"] or "") == "generic":
                    text = choose(
                        "أي شارع أو معلم بالتحديد؟ أضف اسمه أو أرسل نقطة المشكلة على الخريطة.",
                        "Which street or landmark? Add its name or send a pin for the issue.",
                    )
                else:
                    text = choose(
                        "وين المشكلة؟ أرسل نقطة أو اسم شارع أو معلم، مثل شارع حيفا.",
                        "Where is the issue? Send a pin or name a street or landmark.",
                    )
            case "AWAITING_CONFIRM":
                category = await (
                    await connection.execute(
                        "SELECT name,slug FROM issue_categories WHERE id = "
                        "%s AND municipality_id = %s",
                        (draft["category_id"], self.municipality_id),
                    )
                ).fetchone()
                location = draft["location_text"] or (tr("غير واضح"))
                if draft["latitude"] is not None:
                    location = f"{draft['latitude']:.6f}, {draft['longitude']:.6f}"
                elif draft["area"] and conflicting_entrances(draft["description"], draft["area"]):
                    location += choose(
                        "\nاتجاه المدخل مختلف بين الوصف والموقع. راجع الاثنين قبل الإرسال.",
                        "\nThe entrance directions differ. Check the description and location.",
                    )
                elif draft["area"]:
                    location += choose(
                        " (وصف تقريبي، تأكد من الاسم)", " (approximate, check the name)"
                    )
                else:
                    location += choose(
                        "\nالموقع غير واضح. عدّله أو أكّد الإرسال ليُحفظ البلاغ بانتظار معلومات.",
                        "\nLocation unclear. Edit it or confirm to save as Needs information.",
                    )
                name = category_label(category["slug"], category["name"])[:80] if category else ""
                text = (
                    tr("راجع البلاغ\nالتصنيف: ")
                    + f"{name}"
                    + tr("\nالوصف: ")
                    + f"{draft['description']}"
                    + tr("\nالصور: ")
                    + f"{draft['media_count']}"
                    + tr("\nالموقع: ")
                    + f"{location}"
                    + tr("\nتُرسل البيانات إلى البلدية لمعالجة البلاغ. هل تؤكد الإرسال؟")
                )
                button((tr("تأكيد الإرسال")), "submit")
                button((tr("تعديل الوصف")), "edittext")
                button((tr("تعديل الموقع")), "editloc")
            case _:
                text = tr("استخدم /start لاستئناف البلاغ.")
        titles = {
            "AWAITING_CATEGORY": (tr("١/٥ · التصنيف")),
            "AWAITING_DESCRIPTION": (tr("٢/٥ · الوصف")),
            "AWAITING_VOICE_CONFIRM": tr("٢/٥ · مراجعة نص التسجيل"),
            "AWAITING_CLARIFICATION": (tr("٢/٥ · تفاصيل البلاغ")),
            "AWAITING_MEDIA": (tr("٣/٥ · الصور")),
            "AWAITING_LOCATION": (tr("٤/٥ · الموقع")),
            "AWAITING_CONFIRM": (tr("٥/٥ · التأكيد")),
        }
        if state in titles:
            text = f"{titles[state]}\n{text}"
        if state in {"AWAITING_MEDIA", "AWAITING_LOCATION"}:
            button((tr("رجوع")), "back")
        if self.citizen_rag_enabled and state != "AWAITING_VOICE_CONFIRM":
            buttons.append(Button(text=tr("اسأل البلدية"), callback_data="ask"))
        button(tr("إلغاء البلاغ"), "cancel")
        prefix = f"{notice}\n\n" if notice else ""
        entities = None
        if state == "AWAITING_VOICE_CONFIRM" and draft["description"]:
            # Quote the exact editable text. Telegram offsets count UTF-16 units.
            before = prefix + titles[state] + "\n"
            entities = [
                TextEntity(
                    type="blockquote",
                    offset=len(before.encode("utf-16-le")) // 2,
                    length=len(draft["description"].encode("utf-16-le")) // 2,
                )
            ]
        return Prompt(
            chat_id=recipient,
            text=prefix + text,
            entities=entities,
            reply_markup=Keyboard(inline_keyboard=[[item] for item in buttons])
            if buttons
            else None,
        )

    async def handle(self, event: Input) -> tuple[Prompt | None, UUID | None]:
        token = uuid4()
        work: MediaWork | None = None
        citizen_id: UUID
        async with self.database.transaction() as connection:
            claimed, draft = await self._claim_conversation(connection, event, token)
            if not claimed:
                return None, None
            if draft is None:
                await self._complete(connection, event, token)
                return None, None
            citizen_id = draft["citizen_id"]
            if draft["expired"]:
                await self._end(connection, draft, expired=True)
                inactive = await self._read_conversation(connection, citizen_id)
                assert inactive is not None
                draft = inactive
            language.set(draft["locale"] or "ar")
            if not draft["question_until"]:
                work = await self._prepare_media(connection, event, draft, token)
            if work is None:
                prompt, report_id = await self._transition(connection, event, draft)
                await self._complete(connection, event, token)
        if work:
            try:
                progress = asyncio.create_task(self._media_progress(event.sender.id))
                try:
                    return await self._handle_media(event, token, citizen_id, work), None
                finally:
                    progress.cancel()
                    await asyncio.gather(progress, return_exceptions=True)
            except (DatabaseError, UpdateBusy):
                # A failed request can be retried. The token prevents clearing another claim.
                await self._relinquish(event, token)
                raise
        return prompt, report_id

    async def _media_progress(self, recipient: int) -> None:
        # One transient indicator only for slow uploads and transcription.
        await asyncio.sleep(0.7)
        try:
            async with asyncio.timeout(1):
                await self.telegram.typing(recipient)
        except (TimeoutError, AdapterError):
            pass

    async def enqueue_report_images(self, report_id: UUID) -> None:
        try:
            await self.jobs.reconcile_images(report_id)
        except DatabaseError:
            logger.warning("post_commit_enqueue_deferred report_id=%s", report_id)

    async def acknowledge_callback(self, callback_id: str, request_id: UUID) -> None:
        started = monotonic()
        outcome = "ok"
        try:
            async with asyncio.timeout(2):
                await self.telegram.acknowledge_callback(callback_id)
        except (TimeoutError, AdapterError) as error:
            outcome = type(error).__name__
        logger.info(
            "telegram_callback_acknowledgement",
            extra={
                "fields": {
                    "outcome": outcome,
                    "request_id": str(request_id),
                    "duration_ms": int((monotonic() - started) * 1000),
                }
            },
        )

    @staticmethod
    def _action(event: Input, draft: DictRow) -> str:
        if event.callback and draft["client_nonce"]:
            action, _, nonce = event.callback.partition(":")
            if nonce == draft["client_nonce"].hex:
                return action
        return ""

    async def _prepare_media(
        self, connection: AsyncConnection[DictRow], event: Input, draft: DictRow, token: UUID
    ) -> MediaWork | None:
        state = draft["state"]
        if state == "AWAITING_DESCRIPTION" and not isinstance(self.asr, DisabledASR):
            voice = event.voice
            if voice and (
                voice.duration > MAX_VOICE_SECONDS
                or (voice.file_size is not None and voice.file_size > MAX_VOICE_BYTES)
            ):
                return None
            file_id = voice.file_id if voice else None
            if self._action(event, draft) == "retry":
                file_id = draft["voice_file_id"]
            if file_id:
                return MediaWork(
                    draft["id"], state, draft["updated_at"], "voice", draft["client_nonce"], file_id
                )
        if state == "AWAITING_INFO_RESPONSE" and event.photo:
            if event.photo.file_size and event.photo.file_size > IMAGE_LIMIT:
                return None
            report = await (
                await connection.execute(
                    """SELECT r.id,r.version FROM reports r WHERE r.id=%s AND r.citizen_id=%s
                AND r.municipality_id=%s AND r.status='NEEDS_INFORMATION'
                AND r.information_due_at>now() AND (SELECT count(*) FROM report_attachments
                WHERE report_id=r.id AND media_type='IMAGE')<3""",
                    (draft["awaiting_report_id"], draft["citizen_id"], self.municipality_id),
                )
            ).fetchone()
            if not report:
                return None
            path = f"{self.municipality_id}/followup/{report['id']}/{token}"
            await connection.execute(
                "INSERT INTO draft_upload_intents (storage_path,municipality_id) VALUES (%s,%s)",
                (path, self.municipality_id),
            )
            return MediaWork(
                report["id"], state, report["version"], "followup", None, event.photo.file_id, path
            )
        if state == "AWAITING_MEDIA" and event.photo and draft["media_count"] < 3:
            if event.photo.file_size and event.photo.file_size > IMAGE_LIMIT:
                return None
            path = f"{self.municipality_id}/{draft['id']}/{token}"
            await connection.execute(
                """
                INSERT INTO draft_upload_intents (storage_path,municipality_id) VALUES (%s,%s)
                """,
                (path, self.municipality_id),
            )
            return MediaWork(
                draft["id"],
                state,
                draft["updated_at"],
                "image",
                draft["client_nonce"],
                event.photo.file_id,
                path,
            )
        return None

    async def _handle_media(
        self, event: Input, token: UUID, citizen_id: UUID, work: MediaWork
    ) -> Prompt:
        result: MediaResult | None = None
        media: Media | None = None
        failure: AdapterError | None = None
        started = monotonic()
        try:
            async with asyncio.timeout(25), self.media_slots:
                if work.kind == "voice":
                    audio = await self.telegram.download(work.file_id, MAX_VOICE_BYTES)
                    if not audio.startswith(b"OggS") or b"OpusHead" not in audio[:128]:
                        raise AdapterError("unsupported_audio", transient=False)
                    async with execution(
                        self.database,
                        self.municipality_id,
                        work.draft_id,
                        "speech",
                        ASR_MODEL,
                        enabled=isinstance(self.asr, Groq),
                    ):
                        result = MediaResult.model_validate(
                            (await self.asr.transcribe(Media(audio, "audio/ogg"))).model_dump()
                        )
                        if len(result.text) > MAX_DESCRIPTION:
                            raise AdapterError("invalid_asr_result")
                else:
                    assert work.storage_path is not None
                    content = await self.telegram.download(work.file_id, IMAGE_LIMIT)
                    media = await asyncio.to_thread(validate_image, content)
                    await self.storage.put(work.storage_path, media)
        except AdapterError as error:
            failure = error
        except (TimeoutError, ValidationError):
            failure = AdapterError("media_processing_failed")
        duration_ms = int((monotonic() - started) * 1000)
        async with self.database.transaction() as connection:
            # Match the claim-to-conversation lock order used by webhook retries.
            claim = await (
                await connection.execute(
                    """
                    SELECT update_id FROM telegram_updates
                    WHERE update_id = %s AND claim_token = %s
                        AND lease_expires_at > clock_timestamp()
                    FOR UPDATE
                    """,
                    (event.update_id, token),
                )
            ).fetchone()
            if claim is None:
                raise UpdateBusy
            draft = await self._read_conversation(connection, citizen_id)
            assert draft is not None
            if work.kind == "followup":
                notice = await self._attach_reply(
                    connection, draft, work, media if not failure else None
                )
                await self._complete(connection, event, token)
                return Prompt(chat_id=event.sender.id, text=notice)
            unchanged = (
                draft["id"] == work.draft_id
                and draft["state"] == work.state
                and draft["client_nonce"] == work.nonce
                and not draft["expired"]
                and (
                    draft["media_count"] < 3
                    if work.kind == "image"
                    else draft["updated_at"] == work.revision
                )
            )
            notice = tr("تغيرت المسودة. تابع من الخطوة الحالية.")
            if unchanged:
                notice = await self._persist_media(
                    connection, draft, work, media, result, failure, duration_ms
                )
            await self._complete(connection, event, token)
            prompt = await self._prompt(connection, event.sender.id, draft, notice)
        logger.info(
            "intake_media kind=%s outcome=%s duration_ms=%d",
            work.kind,
            failure.code if failure else "ok",
            duration_ms,
        )
        return prompt

    async def _attach_reply(
        self,
        connection: AsyncConnection[DictRow],
        draft: DictRow,
        work: MediaWork,
        media: Media | None,
    ) -> str:
        # A reply may have been cancelled, answered or superseded during Storage I/O.
        stale = choose(
            "تغيّر طلب المعلومات. لم تُرفق الصورة.", "Request changed. Photo not attached."
        )
        if draft["state"] != work.state or draft["awaiting_report_id"] != work.draft_id:
            return stale
        if not media:
            return tr("تعذّر حفظ الصورة. أرسل صورة صالحة بحجم لا يتجاوز ٥ ميغابايت.")
        report = await (
            await connection.execute(
                """SELECT * FROM reports WHERE id=%s AND municipality_id=%s AND citizen_id=%s
            AND version=%s AND status='NEEDS_INFORMATION' AND information_due_at>clock_timestamp()
            FOR UPDATE""",
                (work.draft_id, self.municipality_id, draft["citizen_id"], work.revision),
            )
        ).fetchone()
        if not report:
            return stale
        row = await (
            await connection.execute(
                """SELECT coalesce(max(display_order),0)+1 AS position FROM report_attachments
            WHERE report_id=%s AND media_type='IMAGE'""",
                (report["id"],),
            )
        ).fetchone()
        assert row
        position = row["position"]
        if position > 3:
            return choose(
                "اكتمل حد الصور الثلاث. أرسل ردك نصاً أو موقعاً.",
                "Three photos already attached. Reply with text or location.",
            )
        await connection.execute(
            """INSERT INTO report_attachments (municipality_id,report_id,storage_path,media_type,
            mime_type,file_size,display_order) VALUES (%s,%s,%s,'IMAGE',%s,%s,%s)""",
            (
                self.municipality_id,
                report["id"],
                work.storage_path,
                media.mime_type,
                len(media.content),
                position,
            ),
        )
        await connection.execute(
            "DELETE FROM draft_upload_intents WHERE storage_path=%s", (work.storage_path,)
        )
        await audit_report(
            connection, report, "INFO_PROVIDED", None, {"kind": "image", "position": position}
        )
        return choose(
            f"أُرفقت الصورة ({position}/3). أرسل الرد النصي أو الموقع لإتمام الطلب.",
            f"Photo attached ({position}/3). Send your text or location to complete the request.",
        )

    async def _persist_media(
        self,
        connection: AsyncConnection[DictRow],
        draft: DictRow,
        work: MediaWork,
        media: Media | None,
        result: MediaResult | None,
        failure: AdapterError | None,
        duration_ms: int,
    ) -> str:
        if work.kind == "voice":
            await connection.execute(
                """
                UPDATE report_drafts SET description = COALESCE(%s,description),
                    input_method = CASE WHEN %s::text IS NULL THEN input_method ELSE 'VOICE' END,
                    asr_provider = %s, asr_model = %s, asr_outcome = %s, asr_duration_ms = %s,
                    voice_file_id = %s WHERE id = %s
                """,
                (
                    result.text if result and not failure else None,
                    "VOICE" if result and not failure else None,
                    result.provider if result else None,
                    result.model if result else None,
                    "FAILED" if failure else "SUCCEEDED",
                    duration_ms,
                    work.file_id if failure and failure.transient else None,
                    draft["id"],
                ),
            )
            state = "AWAITING_DESCRIPTION" if failure else "AWAITING_VOICE_CONFIRM"
            await self._set_state(
                connection, draft["citizen_id"], state, draft["id"], refresh=draft
            )
            return (tr("تعذّر تفريغ التسجيل. أعد المحاولة أو أرسل نصاً.")) if failure else ""
        if failure:
            return tr("تعذّر حفظ الصورة. أرسل صورة صالحة بحجم لا يتجاوز ٥ ميغابايت.")
        assert media is not None and work.storage_path is not None
        position = draft["media_count"] + 1
        await connection.execute(
            """
            INSERT INTO draft_attachments
                (municipality_id,draft_id,storage_path,media_type,mime_type,file_size,display_order)
            VALUES (%s,%s,%s,'IMAGE',%s,%s,%s)
            """,
            (
                self.municipality_id,
                draft["id"],
                work.storage_path,
                media.mime_type,
                len(media.content),
                position,
            ),
        )
        await connection.execute(
            "DELETE FROM draft_upload_intents WHERE storage_path = %s", (work.storage_path,)
        )
        await connection.execute(
            "UPDATE report_drafts SET media_count = %s WHERE id = %s", (position, draft["id"])
        )
        state = "AWAITING_LOCATION" if position == 3 else "AWAITING_MEDIA"
        # Keep the nonce stable across photos already in flight for this step.
        await self._set_state(connection, draft["citizen_id"], state, draft["id"], refresh=draft)
        return ""

    @staticmethod
    def languages() -> list[Button]:
        return [
            Button(text="العربية", callback_data="lang:ar"),
            Button(text="English", callback_data="lang:en"),
        ]

    async def _question_mode(
        self, conn: AsyncConnection[DictRow], draft: DictRow, active: bool
    ) -> None:
        await conn.execute(
            """UPDATE telegram_conversations
            SET question_until=CASE WHEN %s THEN now()+interval '10 minutes' END
            WHERE municipality_id=%s AND citizen_id=%s""",
            (active, self.municipality_id, draft["citizen_id"]),
        )

    async def _transition(
        self, connection: AsyncConnection[DictRow], event: Input, draft: DictRow
    ) -> tuple[Prompt, UUID | None]:
        recipient = event.sender.id
        state = draft["state"]
        action = self._action(event, draft)
        raw = event.text or ""
        text = raw.strip()
        if text in {"/start ask", "/start report", "/start track"}:
            text = "/" + text.split()[1]
        if event.callback in {"lang:ar", "lang:en"}:
            locale = event.callback[-2:]
            await connection.execute(
                """UPDATE telegram_conversations SET locale=%s
              WHERE municipality_id=%s AND citizen_id=%s""",
                (locale, self.municipality_id, draft["citizen_id"]),
            )
            language.set(locale)
            draft["locale"] = locale
            text = "/start"
        if text == "/language" or event.callback == "language":
            return Prompt(
                chat_id=recipient,
                text="اختر لغتك · Choose your language",
                reply_markup=Keyboard(inline_keyboard=[self.languages()]),
            ), None
        if text == "/help" or event.callback == "help":
            lines = [
                choose("كيف تستخدم بلاغ؟", "Using Balagh"),
                choose(
                    "/report — ابدأ بلاغاً أو تابع مسودتك.", "/report — Start or resume a report."
                ),
                choose(
                    "اختر التصنيف، صِف المشكلة وحدّد موقعها. الصور اختيارية والإرسال بعد تأكيدك فقط.",
                    "Choose a category, describe the issue and add a location. "
                    "Photos are optional. Confirm to submit.",
                ),
            ]
            if self.citizen_rag_enabled:
                lines.append(
                    choose(
                        "/ask — اسأل عن خدمة دون تغيير مسودتك.",
                        "/ask — Ask about a service without changing your draft.",
                    )
                )
            if self.tracking_origin:
                lines.append(
                    choose(
                        "/track — تابع بلاغاتك برابط خاص.",
                        "/track — Follow your reports with a private link.",
                    )
                )
            lines.append(
                choose(
                    "/cancel — اخرج من السؤال أو اطلب إلغاء المسودة.",
                    "/cancel — Exit a question or request draft cancellation.",
                )
            )
            return Prompt(
                chat_id=recipient,
                text="\n\n".join(lines),
                reply_markup=Keyboard(
                    inline_keyboard=[
                        [Button(text=choose("تغيير اللغة", "Language"), callback_data="language")],
                        [Button(text=tr("رجوع"), callback_data="home")],
                    ]
                ),
            ), None
        if not self.citizen_rag_enabled and (
            text == "/ask" or text.startswith("/ask ") or event.callback == "ask"
        ):
            if draft["question_until"]:
                await self._question_mode(connection, draft, False)
            return Prompt(
                chat_id=recipient,
                text=choose(
                    "خدمة الأسئلة غير متاحة الآن. أرسل /start للمتابعة.",
                    "Questions are unavailable. Send /start to continue.",
                ),
            ), None
        if text == "/track" or event.callback == "track":
            if draft["question_until"]:
                await self._question_mode(connection, draft, False)
            if not self.tracking_origin:
                return Prompt(
                    chat_id=recipient,
                    text=choose(
                        "التتبع غير متاح الآن. أرسل /start للمتابعة.",
                        "Tracking is unavailable. Send /start to continue.",
                    ),
                ), None
            token = await issue_token(
                connection, self.municipality_id, draft["citizen_id"], self.tracking_ttl
            )
            return Prompt(
                chat_id=recipient,
                text=(tr("افتح سجل بلاغاتك. يعمل الرابط مرة واحدة وتنتهي صلاحيته خلال دقائق.")),
                reply_markup=Keyboard(
                    inline_keyboard=[
                        [
                            Button(
                                text=(tr("عرض بلاغاتي")),
                                url=f"{self.tracking_origin.rstrip('/')}/track#t={token}",
                            )
                        ],
                        [Button(text=tr("رجوع"), callback_data="home")],
                    ]
                ),
            ), None
        asking = draft["question_until"]
        explicit = text == "/ask" or text.startswith("/ask ") or event.callback == "ask"
        if asking and (
            not self.citizen_rag_enabled
            or text in {"/cancel", "/start", "/report"}
            or event.callback in {"qback", "new", "home"}
            or text.startswith("/info ")
        ):
            await self._question_mode(connection, draft, False)
            if (
                text == "/cancel"
                or event.callback in {"qback", "home"}
                or not self.citizen_rag_enabled
            ):
                if draft["awaiting_report_id"]:
                    return Prompt(
                        chat_id=recipient, text=(tr("تابع الرد على طلب المعلومات أو أرسل /start."))
                    ), None
                return await self._prompt(connection, recipient, draft), None
            asking = None
        if self.citizen_rag_enabled and (explicit or asking):
            if asking and asking <= datetime.now(UTC) and not explicit:
                await self._question_mode(connection, draft, False)
                return await self._prompt(
                    connection, recipient, draft, (tr("انتهت مهلة السؤال. لم تُحفظ الرسالة."))
                ), None
            question = (
                text[5:].strip()
                if text.startswith("/ask ")
                else (text if not explicit and not text.startswith("/") else "")
            )
            if not 3 <= len(question) <= 400:
                await self._question_mode(connection, draft, True)
                return Prompt(
                    chat_id=recipient,
                    text=(
                        tr(
                            "اسأل البلدية\nاكتب سؤالك هنا (٣–٤٠٠ حرفاً). "
                            "مثال: كيف أبلغ عن تسرب المياه؟\nتجنّب كتابة بياناتك الشخصية."
                        )
                    ),
                    reply_markup=Keyboard(
                        inline_keyboard=[
                            [
                                Button(
                                    text=tr("متابعة البلاغ") if draft["id"] else tr("رجوع"),
                                    callback_data="qback",
                                )
                            ]
                        ]
                    ),
                ), None
            added = await enqueue_question(
                connection, self.municipality_id, draft["citizen_id"], event.update_id, question
            )
            notice = (
                (
                    choose("جارٍ البحث عن الإجابة…", "Searching for your answer…")
                    if added == "ready"
                    else choose(
                        "حُفظ سؤالك في قائمة الانتظار. قد يتأخر الرد، ولا حاجة لإعادة الإرسال.",
                        "Your question is queued. Replies may take longer. No need to resend.",
                    )
                )
                if added
                else (tr("لديك استفسار قيد المعالجة. ستصلك الإجابة هنا."))
            )
            return Prompt(
                chat_id=recipient,
                text=notice,
                reply_markup=Keyboard(
                    inline_keyboard=[
                        *(
                            []
                            if draft["id"] or draft["awaiting_report_id"]
                            else [
                                [
                                    Button(
                                        text=choose("تقديم بلاغ", "New report"), callback_data="new"
                                    )
                                ]
                            ]
                        ),
                        [
                            Button(
                                text=(tr("متابعة البلاغ"))
                                if draft["id"]
                                else (tr("القائمة الرئيسية")),
                                callback_data="home",
                            )
                        ],
                    ]
                ),
            ), None
        if (
            self.mini_app_enabled
            and self.tracking_origin
            and text == "/start"
            and not event.callback
        ):
            return Prompt(
                chat_id=recipient,
                text=choose(
                    "أهلاً بك في بلاغ. افتح التطبيق لتقديم بلاغ ومتابعته أو "
                    "اسأل البلدية. للمحادثة اكتب /report أو /help.",
                    "Open Balagh to report a problem, track it or ask the "
                    "municipality. For chat use /report or /help.",
                ),
                reply_markup=Keyboard(
                    inline_keyboard=[
                        [
                            Button(
                                text=choose("فتح بلاغ", "Open Balagh"),
                                web_app={"url": self.tracking_origin + "/mini"},
                            )
                        ]
                    ]
                ),
            ), None
        if event.callback in {"qback", "home"}:
            text = "/start"
        if self.report_workflow_enabled:
            information = await self._information_response(connection, event, draft, text)
            if information:
                return information, None
        if text == "/start" or (text == "/report" and draft["id"]):
            if draft["id"]:
                await self._set_state(connection, draft["citizen_id"], state, draft["id"])
            return await self._prompt(connection, recipient, draft), None
        if event.callback == "new" and draft["id"]:
            return await self._prompt(
                connection,
                recipient,
                draft,
                choose(
                    "لديك مسودة محفوظة. تابعها أو ألغها أولاً.",
                    "You have a draft. Resume or cancel it first.",
                ),
            ), None
        if state == "IDLE" and (event.callback == "new" or text == "/report"):
            category_step = await self._begin(connection, draft["citizen_id"])
            return await self._prompt(connection, recipient, category_step), None
        elif state != "IDLE" and (text == "/cancel" or action == "cancel"):
            return Prompt(
                chat_id=recipient,
                text=(tr("هل تريد إلغاء هذا البلاغ؟")),
                reply_markup=Keyboard(
                    inline_keyboard=[
                        [
                            Button(
                                text=(tr("نعم، ألغِ البلاغ")),
                                callback_data=f"discard:{draft['client_nonce'].hex}",
                            ),
                            Button(
                                text=(tr("متابعة البلاغ")),
                                callback_data=f"resume:{draft['client_nonce'].hex}",
                            ),
                        ]
                    ]
                ),
            ), None
        elif state != "IDLE" and action == "discard":
            await self._end(connection, draft)
        elif state == "AWAITING_LOCATION" and action == "mygps":
            return Prompt(
                chat_id=recipient,
                text=(
                    tr(
                        "شارك موقعك الحالي إذا كنت في مكان المشكلة. يمكنك "
                        "أيضاً كتابة اسم الحي والمعلم القريب."
                    )
                ),
                reply_markup=LocationKeyboard(
                    keyboard=[[LocationButton(text=(tr("مشاركة موقعي الحالي")))]]
                ),
            ), None
        elif (
            event.photo
            and state != "AWAITING_VOICE_CONFIRM"
            and (state != "AWAITING_MEDIA" or draft["media_count"] >= 3)
        ):
            return await self._prompt(
                connection, recipient, draft, (tr("لم تُضف الصورة. الحد ثلاث صور."))
            ), None
        elif state == "AWAITING_CONFIRM" and action == "submit":
            report_id = await self._submit(connection, draft)
            if report_id:
                reference = report_reference(report_id)
                prefix = tr("تم حفظ البلاغ. الرقم المرجعي: ")
                text = prefix + reference
                text += (
                    (tr("\nالبلاغ بانتظار البلدية. احتفظ بالرقم للمتابعة."))
                    if draft["latitude"] is not None or draft["area"]
                    else (tr("\nاحتفظ بالرقم. قد تطلب البلدية معلومات إضافية عن الموقع."))
                )
                if draft["media_count"]:
                    text += tr("\nقد يتأخر التحليل الآلي للصور دون أن يؤثر ذلك على حفظ البلاغ.")
                if self.tracking_origin:
                    text += tr("\nاستخدم /track لمتابعة البلاغ.")
                if self.report_workflow_enabled and draft["latitude"] is None and not draft["area"]:
                    text += tr("\nلتحديد الموقع، أرسل:\n/info ") + f"{reference}"
                return Prompt(
                    chat_id=recipient,
                    text=text,
                    entities=[
                        TextEntity(
                            type="code",
                            offset=len(prefix.encode("utf-16-le")) // 2,
                            length=len(reference),
                        )
                    ],
                    reply_markup=Keyboard(
                        inline_keyboard=(
                            [
                                [
                                    Button(
                                        text=choose("متابعة البلاغ", "Track my reports"),
                                        callback_data="track",
                                    )
                                ]
                            ]
                            if self.tracking_origin
                            else []
                        )
                        + [
                            [
                                Button(
                                    text=choose("القائمة الرئيسية", "Main menu"),
                                    callback_data="home",
                                )
                            ]
                        ]
                    ),
                ), report_id
            return await self._prompt(
                connection, recipient, draft, (tr("التصنيف لم يعد متاحاً."))
            ), None
        else:
            # The locked row is still current. Successful writes refresh it with RETURNING.
            notice = await self._apply_input(connection, event, draft, action, raw)
            voice_navigation = state == "AWAITING_VOICE_CONFIRM" and action in {
                "editvoice",
                "resume",
            }
            prompt = await self._prompt(
                connection, recipient, draft, notice, editing_voice=action == "editvoice"
            )
            if action and event.callback_message and (state != draft["state"] or voice_navigation):
                # The new nonce invalidates controls in every earlier copy of this step.
                prompt.method = "editMessageText"
                prompt.message_id = event.callback_message
            return prompt, None
        current = await self._read_conversation(connection, draft["citizen_id"])
        assert current is not None
        return await self._prompt(connection, recipient, current), None

    async def _information_response(
        self, connection: AsyncConnection[DictRow], event: Input, draft: DictRow, text: str
    ) -> Prompt | None:
        command, _, reference = text.partition(" ")
        waiting = draft["state"] == "AWAITING_INFO_RESPONSE"
        if command != "/info" and not waiting:
            return None
        citizen = draft["citizen_id"]

        def reply(message: str) -> Prompt:
            return Prompt(chat_id=event.sender.id, text=message)

        if command == "/info" and draft["id"]:
            return reply(tr("أكمل مسودة البلاغ الحالية أو ألغها قبل إرسال معلومات إضافية."))
        if waiting and command == "/cancel":
            await self._end_information(connection, citizen)
            return reply(tr("تم إلغاء الرد. يمكنك العودة من خلال أمر البلاغ."))
        if command == "/info" and not re.fullmatch(r"BLG-[A-F0-9]{32}", reference):
            return reply(tr("استخدم أمر /info متبوعاً بالرقم المرجعي الوارد في الإشعار."))
        criteria, value = (
            ("reference", reference) if command == "/info" else ("id", draft["awaiting_report_id"])
        )
        report = await (
            await connection.execute(
                f"""SELECT * FROM reports WHERE municipality_id=%s AND citizen_id=%s
                    AND {criteria}=%s AND status='NEEDS_INFORMATION'
                    AND information_due_at > now() FOR UPDATE""",
                (self.municipality_id, citizen, value),
            )
        ).fetchone()
        if report is None:
            if waiting and command != "/info":
                await self._end_information(connection, citizen)
            return reply(tr("لا يوجد طلب معلومات نشط لهذا البلاغ."))
        if command == "/info":
            await connection.execute(
                """UPDATE telegram_conversations SET state='AWAITING_INFO_RESPONSE',
                    awaiting_report_id=%s,updated_at=clock_timestamp() WHERE citizen_id=%s""",
                (report["id"], citizen),
            )
        if command in {"/info", "/start"}:
            return reply(
                (report["information_prompt"] or tr("أرسل نقطة الموقع أو اسم الحي ومعلماً قريباً."))
                + choose(
                    "\nيمكنك إرفاق صور (٣ إجمالاً) قبل إرسال الرد النصي أو الموقع.",
                    "\nYou can attach photos (three total) before sending your text or location.",
                )
            )
        if event.photo:
            return reply(
                choose(
                    "لم تُرفق الصورة. الحد ٣ صور للبلاغ و٥ ميغابايت للصورة. أرسل نصاً أو موقعاً.",
                    "Three photos per report, 5 MB each. Send text or location.",
                )
            )
        if (not text or text.startswith("/") or len(text) > 600) and not event.location:
            return reply(tr("أرسل المعلومات المطلوبة في رسالة نصية قصيرة أو أرسل نقطة الموقع."))
        fields: dict[str, object] = {"information_due_at": None}
        notes = text
        if event.location:
            fields.update(
                latitude=event.location.latitude,
                longitude=event.location.longitude,
                location_text=None,
                area=None,
                location_confidence="EXACT",
            )
            notes = tr("أرسل المواطن نقطة موقع.")
        elif report["location_confidence"] not in {"EXACT", "APPROXIMATE"}:
            if written_quality(text) != "named":
                return reply(tr("الموقع غير واضح. أرسل نقطة الموقع أو اسم الحي ومعلماً قريباً."))
            fields.update(location_text=text, area=text, location_confidence="APPROXIMATE")
        resume = "SUBMITTED"
        if report["current_employee_id"]:
            # The report lock covers the latest transition into this wait.
            history = await (
                await connection.execute(
                    """SELECT previous_status FROM report_status_history
                    WHERE municipality_id=%s AND report_id=%s AND new_status='NEEDS_INFORMATION'
                    ORDER BY created_at DESC,id DESC LIMIT 1""",
                    (self.municipality_id, report["id"]),
                )
            ).fetchone()
            if not history or history["previous_status"] not in {"ACCEPTED", "IN_PROGRESS"}:
                return reply(
                    choose(
                        "تعذّر استئناف العمل. راجع البلدية.",
                        "Contact the municipality to resume work.",
                    )
                )
            resume = history["previous_status"]
        if report["information_requested_at"]:
            pause = datetime.now(UTC) - report["information_requested_at"]
            target = "review_due_at" if resume == "SUBMITTED" else "resolution_due_at"
            if report[target]:
                fields[target] = report[target] + pause
        await change_status(
            connection, report, resume, action="INFO_PROVIDED", reason=notes, fields=fields
        )
        await self._end_information(connection, citizen)
        if resume != "SUBMITTED":
            return reply(
                choose(
                    "حُفظت المعلومات الإضافية وعاد البلاغ إلى الموظف المسؤول.",
                    "Your reply was saved and returned to the assigned employee.",
                )
            )
        return reply(tr("حُفظت المعلومات الإضافية وعاد البلاغ إلى قائمة المراجعة."))

    async def _end_information(self, connection: AsyncConnection[DictRow], citizen: UUID) -> None:
        await connection.execute(
            """UPDATE telegram_conversations SET state='IDLE', awaiting_report_id=NULL,
                  updated_at=clock_timestamp() WHERE citizen_id=%s""",
            (citizen,),
        )

    async def _apply_input(
        self,
        connection: AsyncConnection[DictRow],
        event: Input,
        draft: DictRow,
        action: str,
        raw: str,
    ) -> str:
        state = draft["state"]
        next_state = ""
        if event.callback and not action:
            return tr("هذا الزر لا يخص المسودة الحالية.")
        if state == "AWAITING_CATEGORY" and action.startswith("c") and len(action) == 23:
            try:
                category = UUID(bytes=base64.urlsafe_b64decode(action[1:] + "=="))
            except ValueError:
                return tr("التصنيف غير متاح.")
            valid = await (
                await connection.execute(
                    """
                    UPDATE report_drafts d SET category_id = c.id FROM issue_categories c
                    WHERE d.id = %s AND c.id = %s AND c.municipality_id = %s AND c.is_active
                    RETURNING d.id
                    """,
                    (draft["id"], category, self.municipality_id),
                )
            ).fetchone()
            if valid is None:
                return tr("التصنيف غير متاح.")
            next_state = "AWAITING_DESCRIPTION"
        elif state == "AWAITING_VOICE_CONFIRM" and action in {"editvoice", "resume"}:
            next_state = state
        elif state in {"AWAITING_DESCRIPTION", "AWAITING_VOICE_CONFIRM", "AWAITING_CLARIFICATION"}:
            next_state = await self._description(connection, draft, raw, action)
            if not next_state and len(raw) > MAX_DESCRIPTION:
                return tr("الوصف طويل جداً. أرسل وصفاً أقصر.")
            if state == "AWAITING_VOICE_CONFIRM" and not next_state:
                return tr("أرسل النص المصحّح كاملاً في رسالة واحدة.")
            if event.voice:
                if isinstance(self.asr, DisabledASR):
                    return tr("التسجيل الصوتي غير متاح حالياً. اكتب وصف المشكلة.")
                return tr("أرسل تسجيلاً صوتياً لا يتجاوز دقيقة واحدة و٥ ميغابايت، أو أرسل نصاً.")
        elif state == "AWAITING_MEDIA" and action in {"done", "skip"}:
            next_state = "AWAITING_LOCATION"
        elif state == "AWAITING_MEDIA" and event.photo:
            return tr("لم تُضف الصورة. الحد ٥ ميغابايت لكل صورة.")
        elif state == "AWAITING_MEDIA" and action == "back":
            next_state = "AWAITING_DESCRIPTION"
        elif state == "AWAITING_LOCATION" and action == "back":
            next_state = "AWAITING_MEDIA"
        elif state == "AWAITING_LOCATION":
            next_state = await self._location(connection, event, draft, raw)
        elif state == "AWAITING_CONFIRM" and action in {"editloc", "edittext"}:
            await connection.execute(
                """
                UPDATE report_drafts SET location_clarified = CASE WHEN %s = 'editloc' THEN false
                                             ELSE location_clarified END
                WHERE id = %s
                """,
                (action, draft["id"]),
            )
            next_state = "AWAITING_LOCATION" if action == "editloc" else "AWAITING_DESCRIPTION"
        # Even a same-step edit must replace the single-use controls.
        if next_state:
            await self._set_state(
                connection,
                draft["citizen_id"],
                next_state,
                draft["id"],
                refresh=draft,
                rotate_nonce=True,
            )
        return ""

    async def _description(
        self, connection: AsyncConnection[DictRow], draft: DictRow, raw: str, action: str
    ) -> str:
        state = draft["state"]
        if (state == "AWAITING_VOICE_CONFIRM" and action == "voice") or (
            state == "AWAITING_CLARIFICATION" and action == "skipdetail"
        ):
            return "AWAITING_MEDIA"
        if not raw.strip() or raw.lstrip().startswith("/") or len(raw) > MAX_DESCRIPTION:
            return ""
        if state == "AWAITING_VOICE_CONFIRM":
            await connection.execute(
                "UPDATE report_drafts SET description = %s WHERE id = %s", (raw, draft["id"])
            )
            return "AWAITING_VOICE_CONFIRM"
        description = f"{draft['description']}\n{raw}" if state == "AWAITING_CLARIFICATION" else raw
        if len(description) > MAX_DESCRIPTION:
            return ""
        clarify = (
            len(normalize_arabic(description).split()) < 3 and draft["clarification_count"] < 2
        )
        await connection.execute(
            """
            UPDATE report_drafts SET description = %s, input_method = 'TEXT', voice_file_id = NULL,
                asr_provider = NULL, asr_model = NULL, asr_duration_ms = NULL, asr_outcome = NULL,
                clarification_count = clarification_count + %s WHERE id = %s
            """,
            (description, int(clarify), draft["id"]),
        )
        return "AWAITING_CLARIFICATION" if clarify else "AWAITING_MEDIA"

    async def _location(
        self, connection: AsyncConnection[DictRow], event: Input, draft: DictRow, raw: str
    ) -> str:
        if event.location:
            await connection.execute(
                """
                UPDATE report_drafts SET latitude = %s, longitude = %s, location_text = NULL,
                    area = NULL WHERE id = %s
                """,
                (event.location.latitude, event.location.longitude, draft["id"]),
            )
            return "AWAITING_CONFIRM"
        if not raw.strip() or raw.startswith("/") or len(raw) > MAX_LOCATION:
            return ""
        attempted_clarification = draft["location_clarified"]
        initial = (draft["location_text"] or "") if attempted_clarification else ""
        area = written_area(initial, raw)
        combined = f"{initial}، {raw}" if initial else raw
        await connection.execute(
            """
            UPDATE report_drafts SET latitude = NULL, longitude = NULL,
                location_text = %s, area = %s, location_clarified = %s WHERE id = %s
            """,
            (combined, area, attempted_clarification or not area, draft["id"]),
        )
        return "AWAITING_CONFIRM" if area or attempted_clarification else "AWAITING_LOCATION"

    async def _submit(self, connection: AsyncConnection[DictRow], draft: DictRow) -> UUID | None:
        if not draft["description"] or not draft["input_method"]:
            return None
        report_id = uuid4()
        reference = report_reference(report_id)
        exact = draft["latitude"] is not None
        confidence = "EXACT" if exact else "APPROXIMATE" if draft["area"] else "UNKNOWN"
        status = "NEEDS_INFORMATION" if confidence == "UNKNOWN" else "SUBMITTED"
        row = await (
            await connection.execute(
                """
                INSERT INTO reports (
                    id,municipality_id,citizen_id,category_id,reference,description,
                    normalized_description,input_method,status,latitude,longitude,location_text,area,
                    location_confidence,client_nonce,review_due_at,
                    asr_provider,asr_model,asr_duration_ms
                )
                SELECT %s,%s,%s,c.id,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,
                    now() + c.review_target_hours * interval '1 hour',%s,%s,%s
                FROM issue_categories c WHERE c.id = %s AND c.municipality_id = %s AND c.is_active
                ON CONFLICT (client_nonce) DO NOTHING RETURNING id
                """,
                (
                    report_id,
                    self.municipality_id,
                    draft["citizen_id"],
                    reference,
                    draft["description"],
                    normalize_arabic(draft["description"]),
                    draft["input_method"],
                    status,
                    draft["latitude"],
                    draft["longitude"],
                    draft["location_text"],
                    draft["area"],
                    confidence,
                    draft["client_nonce"],
                    draft["asr_provider"],
                    draft["asr_model"],
                    draft["asr_duration_ms"],
                    draft["category_id"],
                    self.municipality_id,
                ),
            )
        ).fetchone()
        if row is None:
            return None
        needs_location = self.report_workflow_enabled and status == "NEEDS_INFORMATION"
        if needs_location:
            fields = await information_fields(connection, self.municipality_id, None)
            await connection.execute(
                "UPDATE reports SET information_requested_at=%s,information_due_at=%s WHERE id=%s",
                (fields["information_requested_at"], fields["information_due_at"], report_id),
            )
        # Send ordered writes together. Synchronize before acknowledging the update.
        async with connection.pipeline() if AsyncPipeline.is_supported() else nullcontext():
            await connection.execute(
                """
                WITH initial_history AS (
                    INSERT INTO report_status_history
                        (municipality_id,report_id,new_status,actor_type,citizen_visible)
                    VALUES (%s,%s,%s,'SYSTEM',true)
                ), moved AS (
                    DELETE FROM draft_attachments WHERE draft_id = %s
                    RETURNING id,municipality_id,storage_path,media_type,mime_type,
                              file_size,display_order
                )
                INSERT INTO report_attachments
                    (id,municipality_id,report_id,storage_path,media_type,mime_type,file_size,display_order)
                SELECT id,municipality_id,%s,storage_path,media_type,mime_type,
                       file_size,display_order
                FROM moved
                """,
                (self.municipality_id, report_id, status, draft["id"], report_id),
            )
            await self._set_state(connection, draft["citizen_id"], "IDLE", None)
            await connection.execute("DELETE FROM report_drafts WHERE id = %s", (draft["id"],))
            await enqueue_notification(
                connection,
                self.municipality_id,
                draft["citizen_id"],
                "SUBMITTED",
                report_id,
                report_id,
                payload={"needs_location": True} if needs_location else None,
            )
        return report_id
