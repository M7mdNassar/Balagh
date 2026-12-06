"""Inspect or change the pilot bot webhook from an authorized operator shell."""

import argparse
import asyncio
import json
import re
from typing import Literal
from urllib.parse import urlsplit

import httpx2 as http
from pydantic import BaseModel, ValidationError

from balagh.core.config import Settings
from balagh.processing.adapters import AdapterError

Action = Literal["status", "set", "rollback"]


class Bot(BaseModel):
    username: str


class Webhook(BaseModel):
    url: str
    pending_update_count: int
    last_error_date: int | None = None


def endpoint(origin: str) -> str:
    url = urlsplit(origin)
    if not (
        url.scheme == "https"
        and url.hostname
        and url.path in {"", "/"}
        and url.port in {None, 443}
        and not (url.username or url.password or url.query or url.fragment)
        and re.fullmatch(r"https://[A-Za-z0-9.-]+(?::443)?/?", origin)
    ):
        raise ValueError("Use the exact public HTTPS origin.")
    return origin.rstrip("/") + "/telegram/webhook"


async def bot_method(
    client: http.AsyncClient, token: str, method: str, payload: dict[str, object]
) -> object:
    try:
        response = await client.post(f"https://api.telegram.org/bot{token}/{method}", json=payload)
        response.raise_for_status()
        result = response.json()
        if not isinstance(result, dict) or result.get("ok") is not True:
            raise ValueError
        return result["result"]
    except (http.HTTPError, ValueError, KeyError):
        raise AdapterError("telegram_operator_request_failed") from None


async def manage(
    client: http.AsyncClient,
    token: str,
    bot_username: str,
    action: Action,
    public_url: str,
    previous_url: str,
    secret: str,
) -> dict[str, object]:
    bot = Bot.model_validate(await bot_method(client, token, "getMe", {}))
    if bot.username.casefold() != bot_username.lstrip("@").casefold():
        raise ValueError("The credential belongs to a different Telegram bot.")
    info = Webhook.model_validate(await bot_method(client, token, "getWebhookInfo", {}))
    if action != "status":
        if action == "set":
            if info.url not in {previous_url, public_url}:
                raise ValueError("The current webhook differs from the expected previous webhook.")
            destination = public_url
        else:
            if info.url != public_url:
                raise ValueError("The current webhook differs from the cutover target.")
            destination = previous_url
        if destination:
            if not re.fullmatch(r"[A-Za-z0-9_-]{1,256}", secret):
                raise ValueError("Set the destination's valid Telegram webhook secret.")
            changed = await bot_method(
                client,
                token,
                "setWebhook",
                {
                    "url": destination,
                    "secret_token": secret,
                    "allowed_updates": ["message", "callback_query"],
                    "max_connections": 4,
                    "drop_pending_updates": False,
                },
            )
        else:
            changed = await bot_method(
                client, token, "deleteWebhook", {"drop_pending_updates": False}
            )
        info = Webhook.model_validate(await bot_method(client, token, "getWebhookInfo", {}))
        if changed is not True or info.url != destination:
            raise ValueError("Telegram did not verify the requested webhook state.")
    return {
        "bot": bot.username,
        "webhook_configured": bool(info.url),
        "matches_target": info.url == public_url,
        "matches_previous": bool(previous_url and info.url == previous_url),
        "pending_updates": info.pending_update_count,
        "last_error_date": info.last_error_date,
    }


async def run(args: argparse.Namespace) -> dict[str, object]:
    settings = Settings()
    token = settings.telegram_bot_token
    secret = settings.telegram_webhook_secret
    if not token or not re.fullmatch(r"[0-9]+:[A-Za-z0-9_-]+", token.get_secret_value()):
        raise ValueError("Set a valid TELEGRAM_BOT_TOKEN.")
    if args.command != "status" and args.confirm_bot != args.bot:
        raise ValueError("Use --confirm-bot with the exact bot username for a write.")
    async with http.AsyncClient(timeout=8, trust_env=False, follow_redirects=False) as client:
        return await manage(
            client,
            token.get_secret_value(),
            args.bot,
            args.command,
            endpoint(args.origin),
            endpoint(args.previous_origin) if args.previous_origin else "",
            secret.get_secret_value() if secret else "",
        )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("status", "set", "rollback"))
    parser.add_argument("--bot", required=True)
    parser.add_argument("--origin", required=True)
    parser.add_argument("--previous-origin")
    parser.add_argument("--confirm-bot")
    args = parser.parse_args()
    try:
        print(json.dumps(asyncio.run(run(args))))
    except (AdapterError, ValidationError, ValueError):
        parser.exit(
            1, "Bot operation did not verify. Check the bot, expected webhook and credentials.\n"
        )


if __name__ == "__main__":
    main()
