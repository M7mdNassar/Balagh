import hmac
import logging
from time import monotonic
from uuid import uuid4

from fastapi import APIRouter, BackgroundTasks, HTTPException, Request
from psycopg import Error as DatabaseError
from pydantic import ValidationError

from balagh.processing.intake import Intake, UpdateBusy
from balagh.processing.telegram import Update, private_input

router = APIRouter()
logger = logging.getLogger(__name__)
MAX_UPDATE_BYTES = 128 * 1024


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
    if event is None:
        return {"ok": True}
    try:
        prompt, report_id = await intake.handle(event)
    except (UpdateBusy, DatabaseError) as error:
        logger.warning("telegram_retry request_id=%s reason=%s", request_id, type(error).__name__)
        raise HTTPException(503, "Retry Telegram update") from None
    callback = event.callback or ""
    kind = (
        "asr"
        if event.voice or callback.startswith("retry:")
        else ("image" if event.photo else "intake")
    )
    logger.info(
        "telegram_processed",
        extra={
            "fields": {
                "request_id": str(request_id),
                "kind": kind,
                "duration_ms": int((monotonic() - started) * 1000),
            }
        },
    )
    if update.callback_query and update.callback_query.id:
        background_tasks.add_task(intake.acknowledge_callback, update.callback_query.id)
    if report_id:
        background_tasks.add_task(intake.enqueue_report_images, report_id)
    if prompt is None:
        return {"ok": True}
    return prompt.model_dump(exclude_none=True)
