"""App settings, read from environment variables and the .env file."""

from pathlib import Path
from typing import Optional

from pydantic import SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

BASE_DIR = Path(__file__).resolve().parent.parent


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=BASE_DIR / ".env", env_file_encoding="utf-8", extra="ignore"
    )

    anthropic_api_key: Optional[SecretStr] = None
    model_name: str = "claude-opus-5-5"
    model_effort: str = "medium"  # low | medium | high: more effort = more thinking, slower
    db_path: Path = Path("data/clinic.db")
    clinic_timezone: str = "Asia/Jerusalem"
    slot_minutes: int = 30

    @field_validator("db_path")
    @classmethod
    def resolve_db_path(cls, value: Path) -> Path:
        # A relative path means "relative to the project folder", wherever the app is started from.
        return value if value.is_absolute() else BASE_DIR / value


settings = Settings()
