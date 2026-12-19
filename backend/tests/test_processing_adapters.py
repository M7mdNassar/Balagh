import asyncio
import json
from collections.abc import AsyncIterator

import httpx2 as http
import pytest

from balagh.processing.adapters import AdapterError, Media, SupabaseStorage, TelegramAPI


def test_answer_entities_and_progress_do_not_interpret_html() -> None:
    async def respond(request: http.Request) -> http.Response:
        payload = json.loads(request.content)
        if request.url.path.endswith("/sendChatAction"):
            assert payload == {"chat_id": 42, "action": "typing"}
            return http.Response(200, json={"ok": True, "result": True})
        assert "parse_mode" not in payload
        assert [row[0]["callback_data"] for row in payload["reply_markup"]["inline_keyboard"]] == [
            "ask",
            "home",
        ]
        if payload["text"] == "لا توجد إجابة موثوقة":
            assert "entities" not in payload
            return http.Response(200, json={"ok": True, "result": {"message_id": 8}})
        assert (
            payload["text"] == "المياه\n• 🚰 أبلغ <b>هنا</b>\n\nالمصادر\n• https://example.org/a__b"
        )
        encoded = payload["text"].encode("utf-16-le")
        assert [
            encoded[2 * e["offset"] : 2 * (e["offset"] + e["length"])].decode("utf-16-le")
            for e in payload["entities"]
        ] == ["المياه", "أبلغ", "المصادر"]
        return http.Response(200, json={"ok": True, "result": {"message_id": 7}})

    async def run() -> None:
        async with http.AsyncClient(transport=http.MockTransport(respond)) as client:
            telegram = TelegramAPI(client, "fixture")
            await telegram.typing(42)
            await telegram.send(42, "لا توجد إجابة موثوقة", question_reply=True)
            await telegram.send(
                42,
                "## المياه\n- 🚰 **أبلغ** <b>[هنا](javascript:test)</b>\n\nالمصادر\n• https://example.org/a__b",
                question_reply=True,
            )

    asyncio.run(run())


def test_upstream_requests_and_bounded_download() -> None:
    requests: list[http.Request] = []

    async def respond(request: http.Request) -> http.Response:
        requests.append(request)
        path = request.url.path
        if path.endswith("/getFile"):
            return http.Response(200, json={"ok": True, "result": {"file_path": "photos/a.jpg"}})
        if path.endswith("/sendMessage"):
            return http.Response(200, json={"ok": True, "result": {"message_id": 17}})
        if path.endswith("/answerCallbackQuery"):
            return http.Response(200, json={"ok": True, "result": True})
        if request.method == "GET":

            async def content() -> AsyncIterator[bytes]:
                yield b"binary"

            return http.Response(200, content=content())
        if request.method == "DELETE":
            assert json.loads(await request.aread()) == {"prefixes": ["some/path"]}
            return http.Response(200, json=[])
        assert "multipart/form-data" in request.headers["Content-Type"]
        assert b"image/jpeg" in await request.aread()
        return http.Response(200, json={})

    async def run() -> None:
        async with http.AsyncClient(transport=http.MockTransport(respond)) as client:
            telegram = TelegramAPI(client, "test-token")
            with pytest.raises(AdapterError, match="file_too_large"):
                await telegram.download("test-file", 3)
            assert await telegram.send(42, "fixture report") == 17
            await telegram.acknowledge_callback("test-callback")
            storage = SupabaseStorage(client, "https://storage.example", "test-key", "private")
            await storage.put("some/path", Media(b"jpeg", "image/jpeg"))
            assert await storage.get("some/path", 10) == b"binary"
            await storage.delete("some/path")
            with pytest.raises(AdapterError, match="invalid_storage_path"):
                await storage.get("../path", 10)

    asyncio.run(run())
    requested_hosts = {request.url.host for request in requests}
    assert requested_hosts == {"api.telegram.org", "storage.example"}
    assert requests[1].headers["Accept-Encoding"] == "identity"


def test_telegram_rate_limit_is_classified_without_response_body() -> None:
    def respond(_request: http.Request) -> http.Response:
        return http.Response(
            429, json={"description": "private response", "parameters": {"retry_after": 54}}
        )

    async def run() -> None:
        async with http.AsyncClient(transport=http.MockTransport(respond)) as client:
            telegram = TelegramAPI(client, "test-token")
            with pytest.raises(AdapterError) as error:
                await telegram.send(42, "fixture report")
            assert str(error.value) == "rate_limited"
            assert error.value.retry_after == 54

    asyncio.run(run())
