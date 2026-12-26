from pathlib import Path
from typing import Annotated
from uuid import UUID

from pydantic import AfterValidator, AwareDatetime, Field, HttpUrl, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

# Local commands run from backend/. Installed processes can use environment variables.
ENV_FILE = Path("../.env")


def telegram_user_ids(value: str) -> str:
    if value and any(
        not item.isascii() or not item.isdecimal() or len(item) > 19 or not 0 < int(item) < 2**63
        for item in (part.strip() for part in value.split(","))
    ):
        raise ValueError("Use a comma-separated list of positive Telegram user IDs.")
    return value


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=ENV_FILE,
        env_file_encoding="utf-8",
        env_ignore_empty=True,
        extra="ignore",
        hide_input_in_errors=True,
    )

    render_git_commit: str = ""
    app_base_url: HttpUrl | None = None
    web_dist_dir: Path | None = None
    worker_mode: bool = False
    worker_log_file: Path | None = None
    mini_app_enabled: bool = False
    website_auth_token_ttl_seconds: int = Field(default=180, gt=0)

    durable_processing_enabled: bool = False
    processing_database_url: SecretStr | None = None
    telegram_bot_token: SecretStr | None = None
    telegram_webhook_secret: SecretStr | None = None
    telegram_allowed_user_ids: Annotated[str, AfterValidator(telegram_user_ids)] = ""
    supabase_url: HttpUrl | None = None
    supabase_secret_key: SecretStr | None = None
    supabase_service_role_key: SecretStr | None = None
    private_media_bucket: str | None = Field(default=None, pattern=r"^[a-zA-Z0-9_-]+$")
    intake_municipality_id: UUID | None = None
    use_fixture_adapters: bool = False

    staff_review_enabled: bool = False
    session_secret: SecretStr | None = None
    allowed_origins: str = ""
    report_analysis_from: AwareDatetime | None = None
    report_analysis_enabled: bool = False
    report_workflow_enabled: bool = False
    report_auto_close_enabled: bool = False
    citizen_lifecycle_enabled: bool = False
    employee_rag_enabled: bool = False
    citizen_rag_enabled: bool = False
    groq_api_key: SecretStr | None = None
    groq_analytics_enabled: bool = False
    groq_asr_enabled: bool = False
    groq_vision_enabled: bool = False
    balagh_embedding_model_dir: Path | None = None

    @property
    def analytics_available(self) -> bool:
        return bool(
            self.groq_analytics_enabled and self.groq_api_key and not self.use_fixture_adapters
        )

    @property
    def storage_key(self) -> SecretStr | None:
        return self.supabase_secret_key or self.supabase_service_role_key
