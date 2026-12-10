"""Typed application settings, loaded once from environment / .env."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="COS_",
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        # KEY= (empty) means "not set", so blank lines in .env / Secrets can't break startup.
        env_ignore_empty=True,
    )

    # Runtime
    env: Literal["development", "production"] = "development"
    log_level: str = "INFO"
    timezone: str = "Africa/Kigali"

    # Model provider: "auto" uses Claude when it has credentials, otherwise OpenAI.
    llm_provider: Literal["auto", "claude", "openai"] = "auto"

    # Claude
    model: str = "claude-opus-5-5"
    effort: Literal["low", "medium", "high", "xhigh", "max"] = "medium"
    refusal_fallback: bool = True
    max_tokens: int = 16_000
    daily_budget_usd: float = Field(default=2.0, ge=0)
    max_tool_iterations: int = Field(default=12, ge=1, le=50)
    # OpenAI (only used when the provider resolves to "openai"; key: OPENAI_API_KEY)
    openai_model: str | None = None
    openai_reasoning_effort: Literal["low", "medium", "high"] | None = None
    # USD per million tokens, for the daily budget. Unset => priced conservatively high.
    openai_price_input: float | None = None
    openai_price_output: float | None = None
    openai_price_cached: float | None = None

    # A conversation session is reset (memory carries continuity) after this many
    # turns or idle hours. Keeps history append-only and requests small.
    session_max_turns: int = 30
    session_idle_hours: int = 6

    # Storage
    database_url: str = "sqlite+aiosqlite:///./cos.db"
    memory_dir: Path = Path("./memory")
    logbook_dir: Path | None = None  # defaults to <memory_dir>/logbook

    # Telegram
    telegram_bot_token: SecretStr | None = None
    telegram_webhook_secret: SecretStr | None = None
    telegram_owner_chat_id: int | None = None

    # Inbound webhooks
    webhook_token: SecretStr | None = None

    # Integrations (read-only)
    github_token: SecretStr | None = None
    github_org: str = "afrisinc"
    k8s_enabled: bool = False

    # Speech-to-text
    stt_url: str | None = None
    stt_model: str = "Systran/faster-whisper-small"

    @property
    def is_production(self) -> bool:
        return self.env == "production"


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()
