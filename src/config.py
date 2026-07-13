"""Application configuration via environment variables and .env file.

TODO:
- Add validation for missing API keys before first LLM call.
- Add per-environment configs (dev / prod) via env var prefix.
- Add hot-reload support for sensitive fields (API keys).
"""

from __future__ import annotations

from pathlib import Path
from typing import Final

from pydantic import Field, ConfigDict
from pydantic_settings import BaseSettings

PROJECT_ROOT: Final[Path] = Path(__file__).resolve().parent.parent


class Settings(BaseSettings):
    """Centralised settings backed by ``.env`` + ``os.environ``."""

    model_config = ConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # --- Database ---
    database_url: str = Field(
        default="sqlite:///data/life_agent.db",
        description="SQLAlchemy database URL.",
    )

    # --- App ---
    host: str = Field(default="0.0.0.0", description="Bind address.")
    port: int = Field(default=8000, description="HTTP server port.")
    check_interval_seconds: int = Field(
        default=3600,
        description="Seconds between user check-in prompts.",
    )

    @property
    def check_interval_minutes(self) -> int:
        """Return check interval in minutes."""
        return self.check_interval_seconds // 60

    # --- LLM / Agnes API ---
    llm_api_key: str = Field(default="", description="Agnes API key.")
    llm_base_url: str = Field(
        default="https://api.agnes.ai/v1",
        description="Base URL for the Agnes-compatible LLM API.",
    )
    llm_model: str = Field(
        default="agnes-default",
        description="Model name to use for completions.",
    )
    llm_timeout: int = Field(
        default=60,
        description="Request timeout in seconds.",
    )

    # --- Email / SMTP ---
    smtp_host: str = Field(default="", description="SMTP server hostname.")
    smtp_port: int = Field(default=587, description="SMTP server port.")
    smtp_user: str = Field(default="", description="SMTP username.")
    smtp_password: str = Field(default="", description="SMTP password.")
    smtp_enable_tls: bool = Field(default=True, description="Enable STARTTLS.")
    email_from: str = Field(default="", description="Sender email address.")
    email_to: str = Field(default="", description="Recipient email address.")
    email_reminder_enabled: bool = Field(
        default=False,
        description="Enable email-based reminders.",
    )

    # --- Reminder schedule ---
    reminder_start_hour: int = Field(
        default=8,
        description="Start hour for reminder window (0-23).",
    )
    reminder_end_hour: int = Field(
        default=22,
        description="End hour for reminder window (0-23).",
    )
    reminder_active: bool = Field(
        default=True,
        description="Global on/off for all reminders.",
    )
    timezone_offset: int = Field(
        default=10,
        description="UTC offset in hours (e.g. 8 for Beijing, 10 for Canberra).",
    )

    # --- Paths ---
    data_dir: str = Field(default="../data", description="Root data directory.")
    daily_notes_dir: str = Field(default="../data/daily_notes",
        description="Directory for daily Markdown notes.",
    )

    # --- Web ---
    web_reminder_enabled: bool = Field(
        default=True,
        description="Enable in-web reminders.",
    )

    @property
    def llm_ready(self) -> bool:
        """Whether the LLM provider is configured."""
        return bool(self.llm_api_key.strip())

    @property
    def email_ready(self) -> bool:
        """Whether email reminders are fully configured."""
        return all([
            self.smtp_host,
            self.smtp_user,
            self.smtp_password,
            self.email_from,
            self.email_to,
        ])


_settings: Settings | None = None


def get_settings() -> Settings:
    """Return a cached ``Settings`` singleton."""
    global _settings
    if _settings is None:
        _settings = Settings()  # type: ignore[assignment]
    return _settings


def reload_settings() -> Settings:
    """Force-reload settings (useful in tests)."""
    global _settings
    _settings = None
    return get_settings()
