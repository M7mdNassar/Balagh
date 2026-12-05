import re
from dataclasses import dataclass

import httpx2 as http
from pydantic import HttpUrl

from balagh.core.config import Settings
from balagh.processing.adapters import (
    ASR,
    DisabledASR,
    DisabledVision,
    FixtureASR,
    FixtureVision,
    SupabaseStorage,
    TelegramAPI,
    Vision,
)
from balagh.processing.database import Database
from balagh.processing.intake import Intake
from balagh.processing.jobs import Consumer, Jobs


@dataclass(frozen=True)
class Runtime:
    intake: Intake
    consumer: Consumer


def service_url(url: HttpUrl) -> str:
    local = url.host in {"localhost", "127.0.0.1", "[::1]"}
    if (url.scheme != "https" and not local) or any(
        value is not None for value in (url.username, url.password, url.query, url.fragment)
    ):
        raise ValueError("Service URLs must use HTTPS or loopback and contain no credentials.")
    return str(url)


def build_runtime(settings: Settings, client: http.AsyncClient) -> Runtime:
    database_url = settings.processing_database_url
    bot_token = settings.telegram_bot_token
    storage_url = settings.supabase_url
    storage_key = settings.supabase_service_role_key
    bucket = settings.private_media_bucket
    municipality = settings.intake_municipality_id
    if not all(
        (
            database_url,
            bot_token,
            storage_url,
            storage_key,
            bucket,
            municipality,
            settings.telegram_webhook_secret,
        )
    ):
        raise ValueError(
            "Durable processing requires all runtime database, Telegram and Storage settings."
        )
    assert database_url and bot_token and storage_url and storage_key and bucket and municipality
    database = Database(database_url.get_secret_value())
    jobs = Jobs(database)
    token = bot_token.get_secret_value()
    if not re.fullmatch(r"[0-9]+:[A-Za-z0-9_-]+", token):
        raise ValueError("Invalid Telegram bot token format.")
    storage = SupabaseStorage(
        client, service_url(storage_url), storage_key.get_secret_value(), bucket
    )
    telegram = TelegramAPI(client, token)
    asr: ASR = FixtureASR() if settings.use_fixture_adapters else DisabledASR()
    vision: Vision = FixtureVision() if settings.use_fixture_adapters else DisabledVision()
    app_url = service_url(settings.app_base_url) if settings.app_base_url else None
    return Runtime(
        Intake(database, jobs, telegram, storage, asr, municipality),
        Consumer(jobs, telegram, storage, vision, app_url),
    )
