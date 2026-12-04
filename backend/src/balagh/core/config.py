from pathlib import Path

from pydantic import Field, HttpUrl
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
