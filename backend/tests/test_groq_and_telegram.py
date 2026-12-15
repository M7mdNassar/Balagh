import asyncio
import json
import logging
from time import monotonic
from unittest.mock import AsyncMock, Mock
from uuid import UUID

import httpx2 as http
import pytest
from fastapi.testclient import TestClient
from test_durable_processing import HEADERS, WEBHOOK, fixture_photo

from balagh.main import app
from balagh.processing.adapters import AdapterError, Media, TelegramAPI
from balagh.processing.database import Database
from balagh.processing.groq import ASR_MODEL, VISION_MODEL, Groq
from balagh.processing.telegram import Input, Prompt


def test_groq_media_models_and_validated_arabic(monkeypatch: pytest.MonkeyPatch) -> None:

    logged = Mock()
    monkeypatch.setattr(logging.getLogger("balagh.processing.groq"), "info", logged)

    def upstream(request: http.Request) -> http.Response:
        assert request.url.host == "api.groq.com"
        if request.url.path.endswith("/audio/transcriptions"):
            assert ASR_MODEL.encode() in request.content
            assert b"arabic-not-a-real-recording" in request.content
            return http.Response(200, json={"text": "في حفرة جنب المدرسة"})
        body = json.loads(request.content)
        assert body["model"] == VISION_MODEL
        image = body["messages"][1]["content"][1]["image_url"]["url"]
        assert image.startswith("data:image/jpeg;base64,")
        return http.Response(
            200,
            json={
                "usage": {"total_tokens": 120, "other": "sensitive"},
                "choices": [
                    {
                        "message": {"content": '{"description":"صورة طريق"}'},
                        "finish_reason": "stop",
                    }
                ],
            },
        )

    async def verify() -> None:
        async with http.AsyncClient(transport=http.MockTransport(upstream)) as client:
            groq = Groq(client, "fixture")
            result = await groq.transcribe(Media(b"arabic-not-a-real-recording", "audio/ogg"))
            assert result.model == ASR_MODEL and result.text == "في حفرة جنب المدرسة"
            caption = await groq.describe(Media(fixture_photo(), "image/jpeg"))
            assert caption.model == VISION_MODEL and caption.text == "صورة طريق"
        async with http.AsyncClient(
            transport=http.MockTransport(
                lambda _: http.Response(429, headers={"Retry-After": "20"})
            )
        ) as client:
            with pytest.raises(AdapterError) as error:
                await Groq(client, "fixture").transcribe(Media(b"fixture", "audio/ogg"))
            assert error.value.transient

    asyncio.run(verify())
    fields = [call.kwargs["extra"]["fields"] for call in logged.call_args_list]
    assert fields[1]["total_tokens"] == 120 and fields[2]["transport"] == "rate_limited"
    assert all(word not in str(fields) for word in ("fixture", "sensitive", "المدرسة", "صورة"))


def test_ack_runs_while_webhook_processing_is_pending(monkeypatch: pytest.MonkeyPatch) -> None:
    stamps: dict[str, float] = {}

    class SlowIntake:
        database = Database("")

        async def acknowledge_callback(self, callback_id: str, request_id: UUID) -> None:
            assert callback_id == "fixture-callback"
            stamps["ack"] = monotonic()

        async def handle(self, event: Input) -> tuple[Prompt, None]:
            stamps["processing"] = monotonic()
            await asyncio.sleep(0.120)
            stamps["committed"] = monotonic()
            return Prompt(chat_id=event.sender.id, text="الخطوة التالية"), None

    class DummyRuntime:
        intake = SlowIntake()

    monkeypatch.setattr("balagh.main.build_runtime", lambda *_: DummyRuntime())
    monkeypatch.setenv("DURABLE_PROCESSING_ENABLED", "true")
    monkeypatch.setenv("TELEGRAM_WEBHOOK_SECRET", HEADERS["X-Telegram-Bot-Api-Secret-Token"])
    payload = {
        "update_id": 77,
        "callback_query": {
            "id": "fixture-callback",
            "from": {"id": 41},
            "data": "new",
            "message": {"message_id": 5, "chat": {"id": 41, "type": "private"}},
        },
    }
    with TestClient(app) as client:
        response = client.post(WEBHOOK, json=payload, headers=HEADERS)
    assert response.status_code == 200
    assert stamps["ack"] < stamps["committed"]
    lead_ms = round((stamps["committed"] - stamps["ack"]) * 1000)
    print(f"Callback acknowledgement started {lead_ms} ms before simulated commit")


@pytest.mark.parametrize("fallback", [False, True])
def test_webhook_measures_edit_without_content(
    monkeypatch: pytest.MonkeyPatch, fallback: bool
) -> None:
    telegram = Mock(spec=TelegramAPI)
    telegram.edit_step = AsyncMock(side_effect=AdapterError("fixture") if fallback else None)
    intake = Mock(database=Database(""), telegram=telegram)
    intake.handle = AsyncMock(
        return_value=(
            Prompt(method="editMessageText", message_id=9, chat_id=41, text="private fixture"),
            None,
        )
    )
    intake.acknowledge_callback = AsyncMock()
    logged = Mock()
    monkeypatch.setattr(logging.getLogger("balagh.processing.webhook"), "info", logged)
    monkeypatch.setattr("balagh.main.build_runtime", lambda *_: Mock(intake=intake))
    monkeypatch.setenv("DURABLE_PROCESSING_ENABLED", "true")
    monkeypatch.setenv("TELEGRAM_WEBHOOK_SECRET", HEADERS["X-Telegram-Bot-Api-Secret-Token"])
    payload = {
        "update_id": 78,
        "callback_query": {
            "id": "private-callback",
            "from": {"id": 41},
            "data": "new",
            "message": {"message_id": 9, "chat": {"id": 41, "type": "private"}},
        },
    }
    with TestClient(app) as client:
        response = client.post(WEBHOOK, json=payload, headers=HEADERS)
    assert response.status_code == 200
    assert response.json().get("method") == ("sendMessage" if fallback else None)
    fields = logged.call_args.kwargs["extra"]["fields"]
    assert fields["delivery"] == ("edit_fallback" if fallback else "editMessageText")
    assert fields["webhook_ms"] >= fields["duration_ms"]
    assert fields["edit_ms"] >= 0 and "private" not in str(fields)
