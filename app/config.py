"""App settings, read from environment variables and the .env file."""

from pathlib import Path

from dotenv import load_dotenv
from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

BASE_DIR = Path(__file__).resolve().parent.parent

# Also put .env into the process environment: each LangChain provider reads its own API key
# variable from there (ANTHROPIC_API_KEY, OPENAI_API_KEY, GOOGLE_API_KEY, ...).
# Variables already set in the shell win over the file.
load_dotenv(BASE_DIR / ".env")


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=BASE_DIR / ".env", env_file_encoding="utf-8", extra="ignore"
    )

    # Which LLM answers the chat: any provider LangChain's init_chat_model knows
    # (anthropic, openai, google_genai, mistralai, ollama, ...) with that provider's model name.
    model_provider: str = "google_genai"
    model_name: str = "gemini-3.5-flash-lite"
    model_effort: str = "medium"  # Anthropic only: low | medium | high (more = more thinking)
    db_path: Path = Path("data/clinic.db")
    clinic_timezone: str = "Asia/Jerusalem"
    slot_minutes: int = 30

    @field_validator("db_path")
    @classmethod
    def resolve_db_path(cls, value: Path) -> Path:
        # A relative path means "relative to the project folder", wherever the app is started from.
        return value if value.is_absolute() else BASE_DIR / value


settings = Settings()
