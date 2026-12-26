"""Citizen-only Mini App adapter. Shared Intake transitions own the report lifecycle."""

import asyncio
import io
import secrets
import time
import wave
from typing import Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, BackgroundTasks, HTTPException, Query, Request, Response
from PIL import Image, ImageOps
from psycopg import AsyncConnection
from psycopg.rows import DictRow
from pydantic import BaseModel, ConfigDict, Field

from balagh import citizen
from balagh.knowledge.search import sources_active_in_transaction
from balagh.location import conflicting_entrances
from balagh.mini_auth import owner, verify
from balagh.processing.adapters import AdapterError, DisabledASR, Media, image_media
from balagh.processing.groq import ASR_MODEL, Groq
from balagh.processing.intake import (
    MAX_DESCRIPTION,
    MAX_LOCATION,
    MAX_VOICE_BYTES,
    MAX_VOICE_SECONDS,
    Intake,
    report_reference,
)
from balagh.processing.jobs import IMAGE_LIMIT
from balagh.processing.telegram import Input, Location, TelegramFile, User, Voice
from balagh.processing.usage import execution
from balagh.staff.auth import session_hash

router = APIRouter(prefix="/mini")
Conn = AsyncConnection[DictRow]


class Launch(BaseModel):
    init_data: str = Field(min_length=1, max_length=8192)


class Change(BaseModel):
    model_config = ConfigDict(extra="forbid")
    action: Literal[
        "start",
        "category",
        "save",
        "describe",
        "skipdetail",
        "voice",
        "photos",
        "location",
        "editloc",
        "edittext",
        "editphotos",
        "editcategory",
        "language",
        "cancelreply",
    ]
    nonce: UUID | None = None
    category: UUID | None = None
    text: str = Field(default="", max_length=MAX_DESCRIPTION, pattern=r"^[^\x00]*$")
    point: Location | None = None


class Submit(BaseModel):
    nonce: UUID


class Reply(BaseModel):
    text: str = Field(default="", max_length=600, pattern=r"^[^\x00]*$")
    point: Location | None = None


class Question(BaseModel):
    key: UUID
    text: str = Field(max_length=400, pattern=r"^[^\x00]*$")


def runtime(request: Request) -> Intake:
    bot: Intake | None = request.app.state.intake
    if not bot or not request.app.state.settings.mini_app_enabled:
        raise HTTPException(404)
    citizen.database(request, write=request.method != "GET")
    return bot


async def current(conn: Conn, bot: Intake, actor: DictRow) -> DictRow:
    draft = await bot._read_conversation(conn, actor["citizen_id"])
    if not draft:
        raise HTTPException(403)
    if draft["expired"]:
        await bot._end(conn, draft, expired=True)
        return {**draft, "id": None, "state": "IDLE", "client_nonce": None}
    return draft


def check(d: DictRow, nonce: UUID | None, *steps: str) -> None:
    if (
        not d["id"]
        or not nonce
        or d["client_nonce"] != nonce
        or (steps and d["state"] not in steps)
    ):
        raise HTTPException(409, "Refresh draft")


async def view(conn: Conn, d: DictRow) -> DictRow | None:
    if not d["id"]:
        return None
    photos = (
        await (
            await conn.execute(
                "SELECT id FROM draft_attachments WHERE draft_id=%s AND "
                "media_type='IMAGE' ORDER BY display_order",
                (d["id"],),
            )
        ).fetchall()
        if d["media_count"]
        else []
    )
    return {
        **{
            k: d[k]
            for k in (
                "state",
                "category_id",
                "description",
                "input_method",
                "latitude",
                "longitude",
                "location_text",
                "area",
                "location_clarified",
                "expires_at",
            )
        },
        "edit": d["mini_edit"] if d["edit_step"] == str(d["client_nonce"]) else None,
        "conflict": conflicting_entrances(d["description"] or "", d["area"] or ""),
        "nonce": d["client_nonce"],
        "photos": [p["id"] for p in photos],
    }


async def home_data(conn: Conn, bot: Intake, actor: DictRow) -> DictRow:
    d = await current(conn, bot, actor)
    data = await (
        await conn.execute(
            """WITH mine AS (
        SELECT r.id,r.reference,r.received_at,r.status,r.closure_type,c.slug,c.name
        FROM reports r JOIN issue_categories c
        ON (r.municipality_id,r.category_id)=(c.municipality_id,c.id)
        WHERE r.municipality_id=%s AND r.citizen_id=%s)
        SELECT count(*) FILTER (WHERE status NOT IN ('CLOSED','REJECTED','RESOLVED')) AS active,
            count(*) FILTER (WHERE status='RESOLVED' OR (status='CLOSED' AND
            closure_type='VERIFIED')) AS resolved,
        (SELECT json_agg(x) FROM (SELECT id,reference,received_at,status,slug,name FROM mine
         ORDER BY (status='NEEDS_INFORMATION') DESC,received_at DESC LIMIT 4)x) recent,
            (SELECT json_agg(x) FROM (SELECT id,slug,name FROM issue_categories WHERE
            municipality_id=%s AND is_active ORDER BY slug)x) categories
        FROM mine""",
            (bot.municipality_id, d["citizen_id"], bot.municipality_id),
        )
    ).fetchone()
    assert data
    return {
        **data,
        "categories": data["categories"] or [],
        "recent": data["recent"] or [],
        "locale": d["locale"] or "ar",
        "draft": await view(conn, d),
        "expired": d["expired"],
        "reply": d["awaiting_report_id"],
        "speech": not isinstance(bot.asr, DisabledASR),
        "questions": bot.citizen_rag_enabled,
    }


@router.post("/session")
async def launch(request: Request, body: Launch) -> DictRow:
    bot = runtime(request)
    secret = request.app.state.settings.telegram_bot_token
    if not secret:
        raise HTTPException(503)
    uid, digest = verify(body.init_data, secret.get_secret_value())
    allow = request.app.state.telegram_ingress.allowed
    if allow and uid not in allow:
        raise HTTPException(403)
    token = secrets.token_urlsafe(32)
    async with bot.database.transaction() as conn:
        actor = await (
            await conn.execute(
                """WITH cleanup AS (DELETE FROM mini_sessions WHERE expires_at<now())
            INSERT INTO
                mini_sessions(launch_hash,session_hash,municipality_id,citizen_id,expires_at)
            SELECT %s,%s,c.municipality_id,c.id,now()+interval '2 hours'
            FROM citizen_accounts c JOIN municipalities m ON m.id=c.municipality_id
            JOIN telegram_conversations t ON t.citizen_id=c.id AND
                t.municipality_id=c.municipality_id
            WHERE c.municipality_id=%s AND c.telegram_user_id=%s AND m.is_active AND NOT
                c.is_blocked
            ON CONFLICT DO NOTHING RETURNING citizen_id,municipality_id""",
                (digest, session_hash(token), bot.municipality_id, uid),
            )
        ).fetchone()
        if not actor:
            raise HTTPException(403, "Start or reopen Balagh in Telegram")
        return {"token": token, **await home_data(conn, bot, actor)}


@router.get("/home")
async def home(request: Request) -> DictRow:
    bot = runtime(request)
    async with bot.database.transaction() as conn:
        return await home_data(conn, bot, await owner(conn, request))


@router.get("/draft")
async def draft(request: Request) -> DictRow | None:
    bot = runtime(request)
    async with bot.database.transaction() as conn:
        return await view(conn, await current(conn, bot, await owner(conn, request)))


@router.patch("/draft")
async def change(request: Request, body: Change) -> DictRow | None:
    bot = runtime(request)
    async with bot.database.transaction() as conn:
        actor = await owner(conn, request)
        d = await current(conn, bot, actor)
        a = body.action
        cid = d["citizen_id"]
        raw = body.text.strip()
        if a == "language" and raw in {"en", "ar"}:
            await conn.execute(
                "UPDATE telegram_conversations SET locale=%s WHERE citizen_id=%s", (raw, cid)
            )
            return await view(conn, d)
        if a == "cancelreply" and d["state"] == "AWAITING_INFO_RESPONSE":
            await bot._end_information(conn, cid)
            return None
        if a == "start":
            if d["state"] != "IDLE":
                raise HTTPException(409)
            await bot._begin(conn, cid)
            return await view(conn, await current(conn, bot, actor))
        check(d, body.nonce)
        step = d["state"]
        target = ""
        if a == "save" and step in {
            "AWAITING_DESCRIPTION",
            "AWAITING_VOICE_CONFIRM",
            "AWAITING_CLARIFICATION",
            "AWAITING_LOCATION",
        }:
            if step == "AWAITING_LOCATION" and len(body.text) > MAX_LOCATION:
                raise HTTPException(422)
            # Tie unsent text to this revision. Navigating in chat invalidates it.
            revision = uuid4()
            saved = await (
                await conn.execute(
                    """
                WITH stamp AS (
                    UPDATE telegram_conversations SET updated_at=clock_timestamp()
                    WHERE citizen_id=%s RETURNING active_draft_id
                )
                UPDATE report_drafts d SET mini_edit=%s,edit_step=%s,client_nonce=%s,
                    expires_at=now()+interval '30 minutes'
                FROM stamp WHERE d.id=stamp.active_draft_id RETURNING d.*
                """,
                    (cid, body.text, str(revision), revision),
                )
            ).fetchone()
            if not saved:
                raise HTTPException(409)
            return await view(conn, {**saved, "state": step})
        elif a == "category" and step == "AWAITING_CATEGORY":
            row = await conn.execute(
                """UPDATE report_drafts d SET category_id=c.id FROM issue_categories c
            WHERE d.id=%s AND c.id=%s AND c.municipality_id=d.municipality_id AND
                    c.is_active""",
                (d["id"], body.category),
            )
            if not row.rowcount:
                raise HTTPException(409)
            target = "AWAITING_DESCRIPTION"
        elif a == "describe" and step in {"AWAITING_DESCRIPTION", "AWAITING_CLARIFICATION"}:
            target = await bot._description(conn, d, raw, "")
        elif a == "skipdetail" and step == "AWAITING_CLARIFICATION":
            target = "AWAITING_MEDIA"
        elif a == "voice" and step == "AWAITING_VOICE_CONFIRM":
            if await bot._description(conn, d, raw, ""):
                target = "AWAITING_MEDIA"
        elif a == "photos" and step == "AWAITING_MEDIA":
            target = "AWAITING_LOCATION"
        elif a == "location" and step == "AWAITING_LOCATION":
            target = await bot._location(
                conn, Input(0, User(id=actor["telegram_user_id"]), location=body.point), d, raw
            )
        elif a in {"edittext", "editcategory", "editphotos", "editloc"}:
            previous = {
                "AWAITING_DESCRIPTION": "editcategory",
                "AWAITING_CLARIFICATION": "edittext",
                "AWAITING_VOICE_CONFIRM": "edittext",
                "AWAITING_MEDIA": "edittext",
                "AWAITING_LOCATION": "editphotos",
            }
            if step != "AWAITING_CONFIRM" and previous.get(step) != a:
                raise HTTPException(409, "Finish the current step")
            target = {
                "edittext": "AWAITING_DESCRIPTION",
                "editcategory": "AWAITING_CATEGORY",
                "editphotos": "AWAITING_MEDIA",
                "editloc": "AWAITING_LOCATION",
            }[a]
            if a == "editloc":
                await conn.execute(
                    "UPDATE report_drafts SET location_clarified=false WHERE id=%s", (d["id"],)
                )
        if not target:
            raise HTTPException(422, "Invalid step")
        if d["mini_edit"] is not None:
            await conn.execute(
                "UPDATE report_drafts SET mini_edit=NULL,edit_step=NULL WHERE id=%s", (d["id"],)
            )
        await bot._set_state(conn, cid, target, d["id"], refresh=d, rotate_nonce=True)
        return await view(conn, d)


@router.delete("/draft")
async def discard(request: Request, nonce: UUID) -> None:
    bot = runtime(request)
    async with bot.database.transaction() as conn:
        d = await current(conn, bot, await owner(conn, request))
        check(d, nonce)
        await bot._end(conn, d)


@router.post("/draft/submit")
async def submit(request: Request, body: Submit, tasks: BackgroundTasks) -> DictRow:
    bot = runtime(request)
    async with bot.database.transaction() as conn:
        actor = await owner(conn, request)
        d = await current(conn, bot, actor)
        if not d["id"] or d["client_nonce"] != body.nonce:
            prior = await (
                await conn.execute(
                    "SELECT id,reference FROM reports WHERE "
                    "municipality_id=%s AND citizen_id=%s AND "
                    "client_nonce=%s",
                    (bot.municipality_id, d["citizen_id"], body.nonce),
                )
            ).fetchone()
            if prior:
                return prior
        check(d, body.nonce, "AWAITING_CONFIRM")
        rid = await bot._submit(conn, d)
        if not rid:
            raise HTTPException(409, "Check category")
    tasks.add_task(bot.enqueue_report_images, rid)
    return {"id": rid, "reference": report_reference(rid)}


async def bounded(request: Request, limit: int) -> bytes:
    buf = bytearray()
    async for chunk in request.stream():
        if len(buf) + len(chunk) > limit:
            raise HTTPException(413)
        buf.extend(chunk)
    return bytes(buf)


def sanitize(data: bytes) -> Media:
    try:
        image_media(data)
        with Image.open(io.BytesIO(data)) as src:
            pic = ImageOps.exif_transpose(src).convert("RGB")
            pic.thumbnail((2048, 2048))
            output = io.BytesIO()
            pic.save(output, "JPEG", quality=86)
            if output.tell() > IMAGE_LIMIT:
                raise HTTPException(413)
            return Media(output.getvalue(), "image/jpeg")
    except (AdapterError, ValueError, OSError):
        raise HTTPException(422, "Unsupported photo") from None


def recording(data: bytes) -> Media:
    # Rebuild mono PCM WAV without metadata or trailing bytes.
    try:
        with wave.open(io.BytesIO(data)) as wav:
            frames = wav.getnframes()
            if (wav.getnchannels(), wav.getsampwidth(), wav.getframerate()) != (
                1,
                2,
                16000,
            ) or not 0 < frames <= 16000 * MAX_VOICE_SECONDS:
                raise ValueError
            samples = wav.readframes(frames)
            if len(samples) != frames * 2:
                raise ValueError
        output = io.BytesIO()
        with wave.open(output, "wb") as dest:
            dest.setparams((1, 2, 16000, frames, "NONE", "NONE"))
            dest.writeframes(samples)
        return Media(output.getvalue(), "audio/wav")
    except (wave.Error, EOFError, ValueError, RuntimeError, OverflowError):
        raise HTTPException(422, "Unsupported audio") from None


@router.post("/draft/photos")
@router.post("/draft/transcribe")
@router.post("/reports/{report_id}/photos")
async def upload(request: Request, nonce: UUID, report_id: UUID | None = None) -> DictRow | None:
    bot = runtime(request)
    voice = request.url.path.endswith("/transcribe")
    async with bot.database.transaction() as conn:
        actor = await owner(conn, request)
        d = await current(conn, bot, actor)
        if report_id:
            if voice or not bot.report_workflow_enabled or d["awaiting_report_id"] != report_id:
                raise HTTPException(409)
        else:
            check(d, nonce, "AWAITING_DESCRIPTION" if voice else "AWAITING_MEDIA")
        event = Input(
            0,
            User(id=actor["telegram_user_id"]),
            voice=Voice(file_id="mini", duration=0) if voice else None,
            photo=None if voice else TelegramFile(file_id="mini"),
        )
        if request.app.state.telegram_ingress.throttled(event, time.monotonic()):
            raise HTTPException(429)
        work = await bot._prepare_media(conn, event, d, uuid4())
        if not work:
            raise HTTPException(422)
    data = await bounded(request, MAX_VOICE_BYTES if voice else IMAGE_LIMIT)
    started = time.monotonic()
    media = None
    result = None
    try:
        async with bot.media_slots:
            if voice:
                audio = recording(data)
                async with execution(
                    bot.database,
                    bot.municipality_id,
                    work.draft_id,
                    "speech",
                    ASR_MODEL,
                    enabled=isinstance(bot.asr, Groq),
                ):
                    result = await bot.asr.transcribe(audio)
                    if not result.text.strip() or len(result.text) > MAX_DESCRIPTION:
                        raise HTTPException(422)
            else:
                assert work.storage_path
                media = await asyncio.to_thread(sanitize, data)
                await bot.storage.put(work.storage_path, media)
    except (AdapterError, TimeoutError):
        raise HTTPException(503, "Retry or use text") from None
    async with bot.database.transaction() as conn:
        d = await current(conn, bot, await owner(conn, request))
        if report_id:
            await bot._attach_reply(conn, d, work, media)
            row = await (
                await conn.execute(
                    "SELECT id FROM report_attachments WHERE report_id=%s AND storage_path=%s",
                    (report_id, work.storage_path),
                )
            ).fetchone()
            if not row:
                raise HTTPException(409)
            return row
        check(d, nonce, work.state)
        if d["id"] != work.draft_id or d["updated_at"] != work.revision:
            raise HTTPException(409)
        await bot._persist_media(
            conn, d, work, media, result, None, int((time.monotonic() - started) * 1000)
        )
        await bot._set_state(
            conn, d["citizen_id"], d["state"], d["id"], refresh=d, rotate_nonce=True
        )
        return await view(conn, d)


@router.delete("/draft/photos/{photo_id}")
async def remove_photo(request: Request, photo_id: UUID, nonce: UUID) -> DictRow | None:
    bot = runtime(request)
    async with bot.database.transaction() as conn:
        d = await current(conn, bot, await owner(conn, request))
        check(d, nonce, "AWAITING_MEDIA", "AWAITING_LOCATION", "AWAITING_CONFIRM")
        old = await (
            await conn.execute(
                """DELETE FROM draft_attachments WHERE draft_id=%s AND id=%s
            AND media_type='IMAGE' RETURNING storage_path,display_order""",
                (d["id"], photo_id),
            )
        ).fetchone()
        if not old:
            raise HTTPException(404)
        await conn.execute(
            "INSERT INTO draft_upload_intents(storage_path,municipality_id) VALUES(%s,%s)",
            (old["storage_path"], bot.municipality_id),
        )
        for idx in range(old["display_order"] + 1, d["media_count"] + 1):
            await conn.execute(
                "UPDATE draft_attachments SET display_order=display_order-1 "
                "WHERE draft_id=%s AND display_order=%s AND "
                "media_type='IMAGE'",
                (d["id"], idx),
            )
        await conn.execute(
            "UPDATE report_drafts SET media_count=media_count-1 WHERE id=%s", (d["id"],)
        )
        await bot._set_state(
            conn, d["citizen_id"], "AWAITING_MEDIA", d["id"], refresh=d, rotate_nonce=True
        )
        return await view(conn, d)


@router.get("/photos/{photo_id}")
async def photo(request: Request, photo_id: UUID) -> Response:
    bot = runtime(request)
    async with bot.database.transaction() as conn:
        a = await owner(conn, request)
        row = await (
            await conn.execute(
                """SELECT a.storage_path,a.mime_type FROM draft_attachments a
            JOIN report_drafts d ON d.id=a.draft_id WHERE a.id=%s AND d.municipality_id=%s
                 AND d.citizen_id=%s
             AND d.ended_at IS NULL AND d.expires_at>now() AND a.media_type='IMAGE'
             UNION ALL SELECT a.storage_path,a.mime_type FROM report_attachments a
            JOIN reports r ON r.id=a.report_id WHERE a.id=%s AND r.municipality_id=%s AND
                 r.citizen_id=%s AND a.media_type='IMAGE'""",
                (photo_id, bot.municipality_id, a["citizen_id"]) * 2,
            )
        ).fetchone()
    if not row:
        raise HTTPException(404)
    try:
        data = await bot.storage.get(row["storage_path"], IMAGE_LIMIT)
    except AdapterError:
        raise HTTPException(503) from None
    return Response(
        data, media_type=row["mime_type"], headers={"X-Content-Type-Options": "nosniff"}
    )


@router.get("/reports")
async def listing(
    request: Request,
    offset: int = Query(0, ge=0, le=100000),
    q: str = Query("", max_length=40, pattern="^[a-zA-Z0-9-]*$"),
    status: str = Query("", max_length=32),
) -> list[DictRow]:
    bot = runtime(request)
    async with bot.database.transaction() as conn:
        actor = await owner(conn, request)
        return await (
            await conn.execute(
                """SELECT r.id,r.status,r.reference,r.received_at,c.slug,c.name
            FROM reports r JOIN issue_categories c ON c.id=r.category_id
            WHERE r.municipality_id=%s AND r.citizen_id=%s AND strpos(r.reference,%s)>0
            AND (%s='' OR r.status=%s)
            ORDER BY (r.status='NEEDS_INFORMATION') DESC,r.received_at DESC,r.id LIMIT 21
                OFFSET %s""",
                (bot.municipality_id, actor["citizen_id"], q.upper(), status, status, offset),
            )
        ).fetchall()


@router.get("/reports/{report_id}")
async def details(request: Request, report_id: UUID, offset: int = Query(0, ge=0)) -> DictRow:
    bot = runtime(request)
    async with bot.database.transaction() as conn:
        actor = await owner(conn, request)
        # A single snapshot for all actions and public detail fields.
        row = await (
            await conn.execute(
                """
            SELECT r.id,r.reference,r.status,r.received_at,r.latitude,r.longitude,
                r.description,r.location_text,c.name,c.slug,r.version,r.closure_type,
                r.public_resolution AS resolution,
                CASE WHEN r.status='NEEDS_INFORMATION' THEN r.information_prompt END
                    AS information_prompt,
                r.status='NEEDS_INFORMATION' AND r.information_due_at>now() AS waiting,
                ARRAY(SELECT id FROM report_attachments WHERE report_id=r.id
                    AND media_type='IMAGE' ORDER BY display_order) AS photos,
                (SELECT json_agg(h) FROM (
                    SELECT new_status,created_at FROM report_status_history
                    WHERE municipality_id=r.municipality_id AND report_id=r.id AND citizen_visible
                    ORDER BY created_at DESC,id DESC LIMIT 51 OFFSET %s
                ) h) AS history,
                (SELECT rating FROM report_feedback WHERE report_id=r.id) AS rating,
                (SELECT coalesce(decision,'PENDING') FROM report_reopen_requests
                    WHERE report_id=r.id AND created_at>=coalesce((
                        SELECT max(created_at) FROM report_status_history
                        WHERE report_id=r.id AND new_status='RESOLVED'),'-infinity')
                    ORDER BY created_at DESC,id DESC LIMIT 1) AS reopen_status
            FROM reports r JOIN issue_categories c
                ON (c.municipality_id,c.id)=(r.municipality_id,r.category_id)
            WHERE r.municipality_id=%s AND r.citizen_id=%s AND r.id=%s""",
                (offset, bot.municipality_id, actor["citizen_id"], report_id),
            )
        ).fetchone()
        if not row:
            raise HTTPException(404)
        history = row["history"] or []
        row["history"] = history[:50][::-1]
        row["older_history"] = len(history) > 50
        row["waiting"] = bool(row["waiting"] and bot.report_workflow_enabled)
        row["can_reopen"] = citizen.reopenable(row) and not row["reopen_status"]
        row["can_feedback"] = row.pop("closure_type") == "VERIFIED" and not row["rating"]
        return row


@router.post("/reports/{report_id}/information")
async def information(request: Request, report_id: UUID, body: Reply, version: int) -> DictRow:
    bot = runtime(request)
    if not bot.report_workflow_enabled:
        raise HTTPException(404)
    async with bot.database.transaction() as conn:
        actor = await owner(conn, request)
        d = await current(conn, bot, actor)
        if d["id"] or d["awaiting_report_id"] not in (None, report_id):
            raise HTTPException(409)
        row = await (
            await conn.execute(
                """SELECT reference FROM reports WHERE id=%s AND municipality_id=%s AND
                    citizen_id=%s
            AND version=%s AND status='NEEDS_INFORMATION' AND information_due_at>now()
                    FOR UPDATE""",
                (report_id, bot.municipality_id, d["citizen_id"], version),
            )
        ).fetchone()
        if not row:
            raise HTTPException(409)
        event = Input(0, User(id=actor["telegram_user_id"]), location=body.point)
        if not d["awaiting_report_id"]:
            await bot._information_response(conn, event, d, "/info " + row["reference"])
            d = await current(conn, bot, actor)
        if not body.point and not body.text.strip():
            return {"ready": True}
        if body.text.strip().startswith("/"):
            raise HTTPException(422)
        await bot._information_response(conn, event, d, body.text.strip())
        state = await current(conn, bot, actor)
        if state["awaiting_report_id"]:
            raise HTTPException(422, "Check location")
        return {"sent": True}


@router.post("/questions")
async def ask(request: Request, body: Question) -> DictRow:
    bot = runtime(request)
    if not bot.citizen_rag_enabled:
        raise HTTPException(404)
    if not body.text.strip():
        raise HTTPException(422)
    async with bot.database.transaction() as conn:
        actor = await owner(conn, request)
        if request.app.state.telegram_ingress.throttled(
            Input(0, User(id=actor["telegram_user_id"]), text="/ask"), time.monotonic()
        ):
            raise HTTPException(429)
        params = (bot.municipality_id, actor["citizen_id"], body.key)
        row = await conn.execute(
            """INSERT INTO knowledge_questions (municipality_id,citizen_id,mini_key,question)
            VALUES(%s,%s,%s,%s) ON CONFLICT DO NOTHING""",
            (*params, body.text.strip()),
        )
        if not row.rowcount:
            prior = await (
                await conn.execute(
                    "SELECT mini_key FROM knowledge_questions WHERE "
                    "municipality_id=%s AND citizen_id=%s AND mini_key=%s",
                    params,
                )
            ).fetchone()
            if not prior:
                raise HTTPException(409, "Question already pending")
    return {"key": body.key}


@router.get("/questions/{key}")
async def answer(request: Request, key: UUID) -> DictRow:
    bot = runtime(request)
    if not bot.citizen_rag_enabled:
        raise HTTPException(404)
    async with bot.database.transaction() as conn:
        actor = await owner(conn, request)
        row = await (
            await conn.execute(
                """SELECT outcome,mini_answer,cited_document_ids FROM knowledge_questions
            WHERE municipality_id=%s AND citizen_id=%s AND mini_key=%s
            AND (finished_at IS NULL OR finished_at>now()-interval '10 minutes')""",
                (bot.municipality_id, actor["citizen_id"], key),
            )
        ).fetchone()
        if not row:
            raise HTTPException(404)
        if row["outcome"] == "ANSWERED":
            ids = row["cited_document_ids"]
            if ids and await sources_active_in_transaction(conn, bot.municipality_id, ids):
                return {"state": "answered", "answer": row["mini_answer"]}
        return {"state": "waiting" if not row["outcome"] else "unavailable"}
