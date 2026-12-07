"""Application configuration.

All settings come from environment variables (or a local `.env` file) so that
no URLs, ports, credentials, or secrets are ever hard-coded. See `.env.example`.
"""
from __future__ import annotations

from functools import lru_cache
from typing import Literal

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

Environment = Literal["development", "testing", "production"]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    # ---- Application ----
    environment: Environment = "development"
    app_name: str = "JARVIS"
    app_version: str = "0.1.0"
    log_level: str = "INFO"
    log_json: bool = False

    # ---- Security ----
    secret_key: str = "dev-insecure-secret-change-me"
    cors_origins: str = "http://localhost:5173,http://127.0.0.1:5173"

    # ---- Database ----
    database_url: str = "mysql+aiomysql://root:password@127.0.0.1:3306/jarvis"

    # ---- AI provider ----
    ai_provider: Literal["mock", "gemini", "anthropic", "openai"] = "mock"
    ai_model: str = "claude-sonnet-4-5"
    ai_api_key: str = ""
    ai_max_tokens: int = 8192
    ai_temperature: float = 0.7

    # ---- Telegram (optional) ----
    # Create a bot with @BotFather and paste its token here. Leave empty to disable.
    telegram_bot_token: str = ""
    # Comma-separated Telegram chat IDs allowed to talk to the bot. Anyone else is
    # refused (and told their chat ID so you can add it). Empty = nobody allowed.
    telegram_allowed_chat_ids: str = ""

    # ---- Personalisation ----
    # How JARVIS addresses you ("sir", "ma'am", your name...). Empty = no title.
    address_as: str = "sir"
    # Default city for weather when you don't name one, e.g. "Colombo".
    home_location: str = ""
    # Webcam to use (0, 1, ...). -1 = pick the first camera that shows a real picture.
    camera_index: int = -1

    # ---- Single-user dev mode ----
    dev_user_email: str = "owner@jarvis.local"
    dev_user_name: str = "Owner"

    @field_validator("cors_origins")
    @classmethod
    def _strip_origins(cls, v: str) -> str:
        return v.strip()

    @property
    def cors_origin_list(self) -> list[str]:
        """CORS origins as a clean list. Never expands to a bare wildcard."""
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]

    @property
    def telegram_allowed_ids(self) -> set[int]:
        ids: set[int] = set()
        for part in self.telegram_allowed_chat_ids.split(","):
            part = part.strip()
            if part.lstrip("-").isdigit():
                ids.add(int(part))
        return ids

    @property
    def is_production(self) -> bool:
        return self.environment == "production"

    @property
    def sync_database_url(self) -> str:
        """Synchronous form of the DB URL (used by Alembic's offline mode)."""
        return self.database_url.replace("+aiomysql", "+pymysql").replace(
            "+asyncmy", "+pymysql"
        )


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
