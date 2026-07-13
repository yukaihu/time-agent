"""Agnes-compatible LLM provider.

Wraps any OpenAI-style REST API (including the user's Agnes API) behind
the standard ``LLMProvider`` interface.  All request/response detail is
isolated in this file.

TODO:
- Add retry with exponential back-off.
- Add response caching for identical prompts.
- Add structured JSON mode (response_format=object).
"""

from __future__ import annotations

import logging
from typing import Any

import httpx

from llm.base import LLMProvider, Message
from config import get_settings

logger = logging.getLogger(__name__)


class AgnesProvider(LLMProvider):
    """OpenAI-compatible HTTP adapter for the Agnes API.

    Attributes:
        api_key: API key from config.
        base_url: Base URL from config.
        model: Model name from config.
        timeout: Request timeout in seconds.
    """

    def __init__(
        self,
        api_key: str | None = None,
        base_url: str | None = None,
        model: str | None = None,
        timeout: int | None = None,
    ) -> None:
        cfg = get_settings()
        self.api_key = api_key or cfg.llm_api_key
        self.base_url = base_url or cfg.llm_base_url
        self.model = model or cfg.llm_model
        self.timeout = timeout or cfg.llm_timeout
        self._client = httpx.Client(
            base_url=self.base_url.rstrip("/"),
            headers={"Authorization": f"Bearer {self.api_key}"},
            timeout=self.timeout,
        )

    def call(
        self,
        messages: list[Message],
        temperature: float = 0.7,
        max_tokens: int = 4096,
        **kwargs: Any,
    ) -> str:
        """Send a chat completion request to the Agnes-compatible API.

        Args:
            messages: List of chat messages.
            temperature: Sampling temperature.
            max_tokens: Max output tokens.
            **kwargs: Extra params forwarded to the API.

        Returns:
            Assistant response text.

        Raises:
            RuntimeError: On HTTP errors or missing response content.
        """
        payload: dict[str, Any] = {
            "model": self.model,
            "messages": [m.to_dict() for m in messages],
            "temperature": temperature,
            "max_tokens": max_tokens,
        }
        payload.update(kwargs)

        logger.debug("LLM call: model=%s messages=%d", self.model, len(messages))

        try:
            resp = self._client.post("/chat/completions", json=payload)
            resp.raise_for_status()
            data = resp.json()
            content = data["choices"][0]["message"]["content"]
            return content.strip()
        except httpx.HTTPStatusError as exc:
            logger.error("LLM HTTP error: %s", exc.response.text)
            raise RuntimeError(f"LLM HTTP {exc.response.status_code}: {exc.response.text}") from exc
        except (KeyError, IndexError, TypeError) as exc:
            logger.error("LLM unexpected response format: %s", resp.text)
            raise RuntimeError(f"LLM unexpected response: {exc}") from exc
        except httpx.TimeoutException as exc:
            logger.error("LLM request timed out after %ds", self.timeout)
            raise RuntimeError(f"LLM timeout after {self.timeout}s") from exc

    def close(self) -> None:
        """Close the underlying HTTP client."""
        self._client.close()
