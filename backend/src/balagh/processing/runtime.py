from dataclasses import dataclass

import httpx2 as http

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
    telegram = TelegramAPI(client, bot_token.get_secret_value())
    storage = SupabaseStorage(client, str(storage_url), storage_key.get_secret_value(), bucket)
    asr: ASR = FixtureASR() if settings.use_fixture_adapters else DisabledASR()
    vision: Vision = FixtureVision() if settings.use_fixture_adapters else DisabledVision()
    app_url = str(settings.app_base_url) if settings.app_base_url else None
    return Runtime(
        Intake(database, jobs, telegram, storage, asr, municipality),
        Consumer(jobs, telegram, storage, vision, app_url),
    )
