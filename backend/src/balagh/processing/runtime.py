import re
from dataclasses import dataclass
from urllib.parse import urlsplit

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
from balagh.processing.groq import Groq
from balagh.processing.intake import Intake
from balagh.processing.jobs import Consumer, Jobs


@dataclass(frozen=True)
class Runtime:
    intake: Intake
    consumer: Consumer


def provider_client() -> http.AsyncClient:
    # Reuse warm Telegram connections while a user types between steps.
    return http.AsyncClient(
        timeout=8,
        follow_redirects=False,
        trust_env=False,
        limits=http.Limits(max_connections=100, max_keepalive_connections=20, keepalive_expiry=30),
    )


def service_url(url: HttpUrl) -> str:
    local = url.host in {"localhost", "127.0.0.1", "[::1]"}
    if (url.scheme != "https" and not local) or any(
        value is not None for value in (url.username, url.password, url.query, url.fragment)
    ):
        raise ValueError("Service URLs must use HTTPS or loopback and contain no credentials.")
    return str(url)


def build_dependencies(
    settings: Settings, client: http.AsyncClient
) -> tuple[Jobs, TelegramAPI, SupabaseStorage]:
    database_url = settings.processing_database_url
    bot_token = settings.telegram_bot_token
    storage_url = settings.supabase_url
    storage_key = settings.storage_key
    bucket = settings.private_media_bucket
    if not (database_url and bot_token and storage_url and storage_key and bucket):
        raise ValueError(
            "Durable processing requires all runtime database, Telegram and Storage settings."
        )
    database = Database(database_url.get_secret_value())
    jobs = Jobs(database)
    token = bot_token.get_secret_value()
    if not re.fullmatch(r"[0-9]+:[A-Za-z0-9_-]+", token):
        raise ValueError("Invalid Telegram bot token format.")
    storage = SupabaseStorage(
        client, service_url(storage_url), storage_key.get_secret_value(), bucket
    )
    telegram = TelegramAPI(client, token)
    if settings.mini_app_enabled:
        if not settings.citizen_lifecycle_enabled or not settings.app_base_url:
            raise ValueError("Mini App requires citizen tracking and APP_BASE_URL")
        telegram.mini_url = service_url(settings.app_base_url).rstrip("/") + "/mini"
    return jobs, telegram, storage


def build_runtime(settings: Settings, client: http.AsyncClient) -> Runtime:
    municipality = settings.intake_municipality_id
    webhook_secret = settings.telegram_webhook_secret
    if (
        not municipality
        or not webhook_secret
        or not re.fullmatch(r"[A-Za-z0-9_-]{1,256}", webhook_secret.get_secret_value())
    ):
        raise ValueError("Telegram intake requires a municipality and a valid webhook secret.")
    tracking_origin = None
    if settings.citizen_lifecycle_enabled:
        if not settings.app_base_url:
            raise ValueError("Citizen tracking requires APP_BASE_URL.")
        tracking_origin = service_url(settings.app_base_url).rstrip("/")
        origins = {entry.strip() for entry in settings.allowed_origins.split(",")}
        if urlsplit(tracking_origin).path or tracking_origin not in origins:
            raise ValueError("Citizen tracking requires an approved application origin.")
    jobs, telegram, storage = build_dependencies(settings, client)
    asr: ASR = FixtureASR() if settings.use_fixture_adapters else DisabledASR()
    if settings.groq_asr_enabled and settings.groq_api_key and not settings.use_fixture_adapters:
        asr = Groq(client, settings.groq_api_key.get_secret_value())
    return Runtime(
        Intake(
            jobs.database,
            jobs,
            telegram,
            storage,
            asr,
            municipality,
            report_workflow_enabled=settings.report_workflow_enabled,
            tracking_origin=tracking_origin,
            mini_app_enabled=settings.mini_app_enabled,
            tracking_ttl=settings.website_auth_token_ttl_seconds,
            citizen_rag_enabled=settings.citizen_rag_enabled,
        ),
        build_consumer(settings, client, dependencies=(jobs, telegram, storage)),
    )


def build_consumer(
    settings: Settings,
    client: http.AsyncClient,
    *,
    dependencies: tuple[Jobs, TelegramAPI, SupabaseStorage] | None = None,
) -> Consumer:
    jobs, telegram, storage = dependencies or build_dependencies(settings, client)
    vision: Vision = FixtureVision() if settings.use_fixture_adapters else DisabledVision()
    if settings.groq_vision_enabled and settings.groq_api_key and not settings.use_fixture_adapters:
        vision = Groq(client, settings.groq_api_key.get_secret_value())
    app_url = service_url(settings.app_base_url) if settings.app_base_url else None
    return Consumer(jobs, telegram, storage, vision, app_url)
