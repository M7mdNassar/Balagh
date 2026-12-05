import asyncio
import json
from collections.abc import AsyncIterator

import httpx2 as http
import pytest

from balagh.processing.adapters import AdapterError, Media, SupabaseStorage, TelegramAPI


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
