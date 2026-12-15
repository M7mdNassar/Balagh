import asyncio
import hmac
import logging
from collections import OrderedDict
from time import monotonic
from uuid import uuid4

from fastapi import APIRouter, BackgroundTasks, HTTPException, Request
from psycopg import Error as DatabaseError
from pydantic import ValidationError
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from balagh.processing.adapters import AdapterError, TelegramAPI
from balagh.processing.database import DatabaseTimings, database_timings
from balagh.processing.intake import Intake, UpdateBusy
from balagh.processing.telegram import Input, Prompt, Update, private_input

router = APIRouter()
logger = logging.getLogger(__name__)
MAX_UPDATE_BYTES = 128 * 1024


class WebhookTiming:
    """Measure through the final ASGI body, excluding post-response tasks."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or scope["path"] != "/telegram/webhook":
            await self.app(scope, receive, send)
            return
        started = monotonic()

        async def timed_send(message: Message) -> None:
            await send(message)
            if message["type"] == "http.response.body" and not message.get("more_body"):
                fields = scope.get("state", {}).get("telegram_timings")
                if fields is not None:
                    fields["webhook_ms"] = int((monotonic() - started) * 1000)
                    logger.info("telegram_processed", extra={"fields": fields})

        await self.app(scope, receive, timed_send)


class TelegramIngress:
    def __init__(self, allowed_user_ids: str) -> None:
        self.allowed = frozenset(int(value) for value in allowed_user_ids.split(",") if value)
        self.attempts: OrderedDict[tuple[int, str], tuple[float, int]] = OrderedDict()

    def admits(self, event: Input) -> bool:
        return not self.allowed or event.sender.id in self.allowed

    def throttled(self, event: Input, now: float) -> bool:
        if event.voice or (event.callback or "").startswith("retry:"):
            kind, limit = "voice", 3
        elif event.photo:
            kind, limit = "photo", 8
        elif event.text and event.text.lstrip().startswith("/"):
            kind, limit = "command", 10
        else:
            return False
        key = (event.sender.id, kind)
        until, count = self.attempts.get(key, (now + 60, 0))
        if now >= until:
            until, count = now + 60, 0
        if count >= limit:
            return True
        self.attempts[key] = (until, count + 1)
        self.attempts.move_to_end(key)
        if len(self.attempts) > 4096:
            self.attempts.popitem(last=False)
        return False


async def wait_for_callback(task: asyncio.Task[None]) -> None:
    await task


@router.post("/telegram/webhook", response_model=None)
async def webhook(request: Request, background_tasks: BackgroundTasks) -> dict[str, object]:
    intake: Intake | None = getattr(request.app.state, "intake", None)
    if intake is None:
        raise HTTPException(503, "Telegram intake disabled")
    expected = request.app.state.settings.telegram_webhook_secret.get_secret_value()
    actual = request.headers.get("X-Telegram-Bot-Api-Secret-Token", "")
    if not hmac.compare_digest(actual.encode(), expected.encode()):
        raise HTTPException(403, "Invalid webhook secret")
    started = monotonic()
    request_id = uuid4()
    body = bytearray()
    async for chunk in request.stream():
        if len(body) + len(chunk) > MAX_UPDATE_BYTES:
            raise HTTPException(413, "Telegram update too large")
        body.extend(chunk)
    try:
        update = Update.model_validate_json(body)
    except ValidationError:
        raise HTTPException(400, "Invalid Telegram update") from None
    event = private_input(update)
    ingress: TelegramIngress = request.app.state.telegram_ingress
    if event is None or not ingress.admits(event):
        return {"ok": True}
    callback_id = update.callback_query.id if update.callback_query else None
    if callback_id:
        # Acknowledge the tap independently of the database and the resulting message.
        acknowledgement = asyncio.create_task(intake.acknowledge_callback(callback_id, request_id))
        background_tasks.add_task(wait_for_callback, acknowledgement)
    if ingress.throttled(event, started):
        return Prompt(
            chat_id=event.sender.id,
            text="انتظر دقيقة ثم حاول مجدداً.\nPlease wait a minute and try again.",
        ).model_dump(exclude_none=True)
    timings = DatabaseTimings()
    token = database_timings.set(timings)
    try:
        prompt, report_id = await intake.handle(event)
    except (UpdateBusy, DatabaseError) as error:
        logger.warning(
            "telegram_retry",
            extra={
                "fields": {
                    "request_id": str(request_id),
                    "error_class": type(error).__name__,
                    "duration_ms": int((monotonic() - started) * 1000),
                    "db_connect_ms": timings.connect_ms,
                    "db_transaction_body_ms": timings.transaction_body_ms,
                    "db_transaction_exit_ms": timings.transaction_exit_ms,
                }
            },
        )
        raise HTTPException(503, "Retry Telegram update") from None
    finally:
        database_timings.reset(token)
    callback = event.callback or ""
    kind = (
        "asr"
        if event.voice or callback.startswith("retry:")
        else ("image" if event.photo else "intake")
    )
    fields: dict[str, object] = {
        "request_id": str(request_id),
        "kind": kind,
        "callback": callback_id is not None,
        "duration_ms": int((monotonic() - started) * 1000),
        "db_connect_ms": timings.connect_ms,
        "db_transactions": timings.transactions,
        "db_transaction_body_ms": timings.transaction_body_ms,
        "db_transaction_exit_ms": timings.transaction_exit_ms,
        "delivery": prompt.method if prompt else "no_prompt",
    }
    request.state.telegram_timings = fields
    if report_id:
        background_tasks.add_task(intake.enqueue_report_images, report_id)
    if prompt is None:
        return {"ok": True}
    if prompt.method == "editMessageText" and isinstance(intake.telegram, TelegramAPI):
        edit_started = monotonic()
        try:
            async with asyncio.timeout(0.6):
                await intake.telegram.edit_step(
                    prompt.model_dump(exclude={"method"}, exclude_none=True)
                )
            return {"ok": True}
        except (AdapterError, TimeoutError):
            # A replacement carries the same single-use controls as the committed step.
            prompt.method = "sendMessage"
            prompt.message_id = None
            fields["delivery"] = "edit_fallback"
        finally:
            fields["edit_ms"] = int((monotonic() - edit_started) * 1000)
    return prompt.model_dump(exclude_none=True)
