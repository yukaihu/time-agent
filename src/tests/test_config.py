"""Tests for configuration loading and validation."""

from __future__ import annotations

import os
import tempfile
from pathlib import Path

from config import Settings, reload_settings


class TestConfig:
    """Settings loading tests."""

    def _make_settings(self, **overrides) -> Settings:
        """Create a Settings instance from a temp .env file."""
        env_content = "\n".join(f"{k}={v}" for k, v in overrides.items())
        tmp = tempfile.NamedTemporaryFile(mode="w", suffix=".env", delete=False, encoding="utf-8")
        tmp.write(env_content)
        tmp.close()

        # Temporarily override the module-level env file
        orig = Settings.model_config.get("env_file", ".env")
        Settings.model_config = {"env_file": tmp.name, "env_file_encoding": "utf-8", "extra": "ignore"}

        try:
            return Settings()
        finally:
            Settings.model_config = {"env_file": orig, "env_file_encoding": "utf-8", "extra": "ignore"}
            Path(tmp.name).unlink(missing_ok=True)

    def test_default_database_url(self) -> None:
        settings = self._make_settings()
        assert settings.database_url.endswith("life_agent.db")

    def test_default_interval(self) -> None:
        settings = self._make_settings()
        assert settings.check_interval_seconds == 3600

    def test_llm_ready_false_without_key(self) -> None:
        settings = self._make_settings()
        assert settings.llm_ready is False

    def test_email_ready_false_without_smtp(self) -> None:
        settings = self._make_settings()
        assert settings.email_ready is False

    def test_llm_ready_true_with_key(self) -> None:
        settings = self._make_settings(LLM_API_KEY="test-key")
        assert settings.llm_ready is True

    def test_default_reminder_hours(self) -> None:
        settings = self._make_settings()
        assert settings.reminder_start_hour == 8
        assert settings.reminder_end_hour == 22

    def test_reminder_active_true(self) -> None:
        settings = self._make_settings()
        assert settings.reminder_active is True
