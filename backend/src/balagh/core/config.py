from pathlib import Path
from uuid import UUID

from pydantic import Field, HttpUrl, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

# Local commands run from backend/. Installed processes can use environment variables.
ENV_FILE = Path("../.env")


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=ENV_FILE,
        env_file_encoding="utf-8",
        env_ignore_empty=True,
        extra="ignore",
        hide_input_in_errors=True,
    )

    app_base_url: HttpUrl | None = None
    worker_mode: bool = False
    website_auth_token_ttl_seconds: int = Field(default=180, gt=0)

    durable_processing_enabled: bool = False
    processing_database_url: SecretStr | None = None
    telegram_bot_token: SecretStr | None = None
    telegram_webhook_secret: SecretStr | None = None
    supabase_url: HttpUrl | None = None
    supabase_service_role_key: SecretStr | None = None
    private_media_bucket: str | None = Field(default=None, pattern=r"^[a-zA-Z0-9_-]+$")
    intake_municipality_id: UUID | None = None
    use_fixture_adapters: bool = False

    staff_review_enabled: bool = False
    session_secret: SecretStr | None = None
    allowed_origins: str = ""
    report_analysis_enabled: bool = False
