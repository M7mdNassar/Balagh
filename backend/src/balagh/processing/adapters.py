import re
from dataclasses import dataclass
from io import BytesIO
from typing import Protocol
from urllib.parse import quote

import httpx2 as http
from PIL import Image
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

from balagh.processing.locale import choose, tr


class AdapterError(Exception):
    """A classified failure safe to persist and log."""

    def __init__(self, code: str, *, transient: bool = True, retry_after: int = 0) -> None:
        super().__init__(code)
        self.code = code
        self.transient = transient
        self.retry_after = retry_after


class MediaResult(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, frozen=True)
    text: str = Field(min_length=1, max_length=4000)
    provider: str = Field(min_length=1, max_length=80)
    model: str = Field(min_length=1, max_length=80)

    @field_validator("text", "provider", "model")
    @classmethod
    def disallow_null_bytes(cls, value: str) -> str:
        if "\x00" in value:
            raise ValueError("Provider output contains a null byte")
        return value


@dataclass(frozen=True)
class Media:
    content: bytes
    mime_type: str


class ASR(Protocol):
    async def transcribe(self, audio: Media) -> MediaResult: ...


class Vision(Protocol):
    async def describe(self, image: Media) -> MediaResult: ...


class Telegram(Protocol):
    async def download(self, file_id: str, limit: int) -> bytes: ...
    async def typing(self, recipient: int) -> None: ...
    async def send(self, recipient: int, text: str, *, question_reply: bool = False) -> int: ...
    async def acknowledge_callback(self, callback_id: str) -> None: ...


class Storage(Protocol):
    async def put(self, path: str, media: Media) -> None: ...
    async def get(self, path: str, limit: int) -> bytes: ...
    async def delete(self, path: str) -> None: ...


class FixtureASR:
    async def transcribe(self, audio: Media) -> MediaResult:
        return MediaResult(text="توجد حفرة في الطريق", provider="fixture", model="arabic-v1")


class FixtureVision:
    async def describe(self, image: Media) -> MediaResult:
        return MediaResult(text="وصف اختباري للصورة", provider="fixture", model="image-v1")


class DisabledASR:
    async def transcribe(self, audio: Media) -> MediaResult:
        raise AdapterError("asr_unconfigured", transient=False)


class DisabledVision:
    async def describe(self, image: Media) -> MediaResult:
        raise AdapterError("vlm_unconfigured", transient=False)


def check_response(response: http.Response) -> None:
    status = response.status_code
    if status == 429:
        value = response.headers.get("Retry-After", "")
        delay = int(value) if value.isascii() and value.isdigit() and len(value) < 8 else 0
        raise AdapterError("rate_limited", retry_after=delay)
    if not response.is_success:
        raise AdapterError("upstream_http_error", transient=status >= 500 or status == 408)


async def read_bounded(
    client: http.AsyncClient, url: str, limit: int, headers: dict[str, str] | None = None
) -> bytes:
    try:
        request_headers = {**(headers or {}), "Accept-Encoding": "identity"}
        async with client.stream("GET", url, headers=request_headers) as response:
            check_response(response)
            if response.headers.get("Content-Encoding", "identity").lower() != "identity":
                raise AdapterError("unexpected_content_encoding", transient=False)
            data = bytearray()
            async for chunk in response.aiter_raw(chunk_size=64 * 1024):
                if len(data) + len(chunk) > limit:
                    raise AdapterError("file_too_large", transient=False)
                data.extend(chunk)
            return bytes(data)
    except http.RequestError:
        raise AdapterError("upstream_transport_error") from None


class FileInfo(BaseModel):
    file_path: str = Field(pattern=r"^[A-Za-z0-9_-]+(?:/[A-Za-z0-9_.-]+)+$", max_length=256)


class Delivery(BaseModel):
    message_id: int


def answer_message(text: str) -> dict[str, object]:
    """Format a validated answer separately from its server-generated source list."""
    parts = re.split(r"(\n\n(?:المصادر|Sources)\n)", text)
    if len(parts) < 3:
        return {"text": text}
    body, heading, references = "".join(parts[:-2]), parts[-2], parts[-1]
    entities: list[dict[str, object]] = []
    output: list[str] = []
    offset = 0

    def append(value: str, bold: bool = False) -> None:
        nonlocal offset
        units = len(value.encode("utf-16-le")) // 2
        if bold and value.strip() and len(entities) < 80:
            entities.append({"type": "bold", "offset": offset, "length": units})
        output.append(value)
        offset += units

    for line in body.splitlines():
        title = bool(re.match(r"^#{1,6}\s+", line.strip()))
        line = re.sub(r"^#{1,6}\s+", "", line.strip())
        line = re.sub(r"^[-*+]\s+", "• ", line)
        line = re.sub(r"^>\s*", "› ", line)
        line = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", line)
        for i, run in enumerate(
            re.split(r"(\*\*[^*]+\*\*|__[^_]+__|\x60[^\x60]+\x60|\*[^*]+\*)", line)
        ):
            if i % 2:
                trim = 2 if run.startswith(("**", "__")) else 1
                append(run[trim:-trim], True)
            else:
                append(run, title)
        append("\n")
    append("\n")
    append(heading.strip(), True)
    append("\n" + references)
    return {
        "text": "".join(output),
        "entities": entities,
        "link_preview_options": {"is_disabled": True},
    }


class TelegramAPI:
    def __init__(self, client: http.AsyncClient, token: str) -> None:
        self.client = client
        self.mini_url: str | None = None
        self.api = f"https://api.telegram.org/bot{token}"
        self.files = f"https://api.telegram.org/file/bot{token}"

    async def _request(self, method: str, data: dict[str, object]) -> object:
        try:
            response = await self.client.post(f"{self.api}/{method}", json=data)
            if response.status_code == 429:
                try:
                    delay = int(response.json()["parameters"]["retry_after"])
                except (KeyError, ValueError, TypeError):
                    check_response(response)
                else:
                    raise AdapterError("rate_limited", retry_after=max(0, min(delay, 3600)))
            check_response(response)
            body = response.json()
            if not isinstance(body, dict) or body.get("ok") is not True or "result" not in body:
                raise AdapterError("invalid_telegram_response")
            return body["result"]
        except http.RequestError:
            raise AdapterError("upstream_transport_error") from None
        except ValueError:
            raise AdapterError("invalid_telegram_response") from None

    async def download(self, file_id: str, limit: int) -> bytes:
        try:
            info = FileInfo.model_validate(await self._request("getFile", {"file_id": file_id}))
        except ValidationError:
            raise AdapterError("invalid_telegram_file", transient=False) from None
        if any(segment in {".", ".."} for segment in info.file_path.split("/")):
            raise AdapterError("invalid_telegram_file", transient=False)
        return await read_bounded(self.client, f"{self.files}/{info.file_path}", limit)

    async def typing(self, recipient: int) -> None:
        await self._request("sendChatAction", {"chat_id": recipient, "action": "typing"})

    async def send(self, recipient: int, text: str, *, question_reply: bool = False) -> int:
        payload: dict[str, object] = {"chat_id": recipient, "text": text}
        if question_reply:
            payload.update(answer_message(text))
            payload["reply_markup"] = {
                "inline_keyboard": [
                    [{"text": tr("سؤال آخر"), "callback_data": "ask"}],
                    [
                        {
                            "text": choose("العودة إلى بلاغ", "Back to Balagh"),
                            "callback_data": "home",
                        }
                    ],
                ]
            }
        if self.mini_url:
            match = re.search(r"BLG-[A-F0-9]{32}", text) if not question_reply else None
            url = self.mini_url + (f"?report={match[0][4:]}" if match else "")
            payload["reply_markup"] = {
                "inline_keyboard": [
                    [{"text": choose("فتح بلاغ", "Open Balagh"), "web_app": {"url": url}}]
                ]
            }
        try:
            result = await self._request("sendMessage", payload)
            return Delivery.model_validate(result).message_id
        except ValidationError:
            raise AdapterError("invalid_telegram_response") from None

    async def edit_step(self, payload: dict[str, object]) -> None:
        await self._request("editMessageText", payload)

    async def acknowledge_callback(self, callback_id: str) -> None:
        await self._request("answerCallbackQuery", {"callback_query_id": callback_id})


def storage_headers(key: str) -> dict[str, str]:
    if key.startswith("sb_secret_"):
        return {"apikey": key}
    return {"Authorization": f"Bearer {key}", "apikey": key}


class SupabaseStorage:
    def __init__(self, client: http.AsyncClient, base_url: str, key: str, bucket: str) -> None:
        self.client = client
        self.base_url = f"{base_url.rstrip('/')}/storage/v1/object"
        self.headers = storage_headers(key)
        self.bucket = bucket

    def _file_url(self, path: str, *, authenticated: bool = False) -> str:
        if any(not re.fullmatch(r"[a-zA-Z0-9_-]+", part) for part in path.split("/")):
            raise AdapterError("invalid_storage_path", transient=False)
        prefix = "/authenticated" if authenticated else ""
        return f"{self.base_url}{prefix}/{quote(self.bucket, safe='')}/{path}"

    async def put(self, path: str, media: Media) -> None:
        headers = {**self.headers, "x-upsert": "true"}
        try:
            response = await self.client.post(
                self._file_url(path),
                files={"file": ("photo", media.content, media.mime_type)},
                headers=headers,
            )
            check_response(response)
        except http.RequestError:
            raise AdapterError("upstream_transport_error") from None

    async def get(self, path: str, limit: int) -> bytes:
        return await read_bounded(
            self.client, self._file_url(path, authenticated=True), limit, self.headers
        )

    async def delete(self, path: str) -> None:
        try:
            self._file_url(path)  # Validate the key before sending it to Storage.
            response = await self.client.request(
                "DELETE",
                f"{self.base_url}/{quote(self.bucket, safe='')}",
                headers=self.headers,
                json={"prefixes": [path]},
            )
            check_response(response)
        except http.RequestError:
            raise AdapterError("upstream_transport_error") from None


IMAGE_TYPES = {"JPEG": "image/jpeg", "PNG": "image/png", "WEBP": "image/webp"}
MAX_IMAGE_PIXELS = 16_000_000
Image.MAX_IMAGE_PIXELS = MAX_IMAGE_PIXELS


def image_media(content: bytes) -> Media:
    try:
        with Image.open(BytesIO(content), formats=list(IMAGE_TYPES)) as image:
            if image.width * image.height > MAX_IMAGE_PIXELS or getattr(
                image, "is_animated", False
            ):
                raise AdapterError("unsupported_image", transient=False)
            mime_type = IMAGE_TYPES[image.format or ""]
            image.load()
            return Media(content, mime_type)
    except (OSError, ValueError, SyntaxError, Image.DecompressionBombError):
        raise AdapterError("unsupported_image", transient=False) from None
