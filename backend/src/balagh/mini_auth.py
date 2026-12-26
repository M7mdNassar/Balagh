"""Verify Telegram's raw launch assertion once, then use an isolated in-memory bearer."""

import hmac
import time
from urllib.parse import parse_qsl
from uuid import UUID

from fastapi import HTTPException, Request
from psycopg import AsyncConnection
from psycopg.rows import DictRow
from pydantic import ValidationError

from balagh.processing.telegram import User
from balagh.staff.auth import TOKEN_PATTERN, session_hash


def verify(raw: str, bot_token: str) -> tuple[int, str]:
    try:
        pairs = parse_qsl(
            raw, strict_parsing=True, keep_blank_values=True, max_num_fields=32, errors="strict"
        )
        data = dict(pairs)
        if len(data) != len(pairs) or any("\n" in k or "\n" in v for k, v in pairs):
            raise ValueError
        signature = data.pop("hash")
        check = "\n".join(f"{k}={data[k]}" for k in sorted(data))
        key = hmac.digest(b"WebAppData", bot_token.encode(), "sha256")
        expected = hmac.digest(key, check.encode(), "sha256").hex()
        if (
            not hmac.compare_digest(signature, expected)
            or not -30 <= time.time() - int(data["auth_date"]) <= 300
        ):
            raise ValueError
        user = User.model_validate_json(data["user"])
        if user.is_bot or data.get("chat_type", "private") not in {"private", "sender"}:
            raise ValueError
        return user.id, session_hash(expected)
    except (KeyError, ValueError, TypeError, ValidationError):
        raise HTTPException(401, "Reopen from Telegram") from None


async def owner(conn: AsyncConnection[DictRow], request: Request) -> DictRow:
    settings = request.app.state.settings
    intake = request.app.state.intake
    prefix, _, token = request.headers.get("authorization", "").partition(" ")
    if (
        not settings.mini_app_enabled
        or not intake
        or prefix != "Bearer"
        or not TOKEN_PATTERN.fullmatch(token)
    ):
        raise HTTPException(401)
    tenant: UUID = intake.municipality_id
    row = await (
        await conn.execute(
            """SELECT s.municipality_id,s.citizen_id,c.telegram_user_id
            FROM mini_sessions s JOIN citizen_accounts c ON
            (c.municipality_id,c.id)=(s.municipality_id,s.citizen_id)
        JOIN municipalities m ON m.id=s.municipality_id
        WHERE s.session_hash=%s AND s.municipality_id=%s AND s.expires_at>now()
        AND m.is_active AND NOT c.is_blocked""",
            (session_hash(token), tenant),
        )
    ).fetchone()
    allowed = request.app.state.telegram_ingress.allowed
    if not row or (allowed and row["telegram_user_id"] not in allowed):
        raise HTTPException(401, "Reopen from Telegram")
    return row
