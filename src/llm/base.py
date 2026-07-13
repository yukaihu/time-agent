"""Abstract LLM provider base class.

All summarisation, classification, and memory extraction must go
through this interface so that swapping providers is a one-line change.

TODO:
- Add ``generate_stream()`` for SSE-based streaming responses.
- Add ``count_tokens()`` utility.
- Add structured JSON output mode (pydantic response models).
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any


class Message:
    """Simple chat message representation."""

    def __init__(self, role: str, content: str) -> None:
        self.role = role
        self.content = content

    def to_dict(self) -> dict[str, str]:
        return {"role": self.role, "content": self.content}


class LLMProvider(ABC):
    """Abstract base for all LLM API adapters.

    Subclasses implement ``call()`` using their respective HTTP clients.
    """

    @abstractmethod
    def call(
        self,
        messages: list[Message],
        temperature: float = 0.7,
        max_tokens: int = 4096,
        **kwargs: Any,
    ) -> str:
        """Send a chat completion request and return the assistant text.

        Args:
            messages: List of role/content pairs.
            temperature: Sampling temperature.
            max_tokens: Maximum completion tokens.
            **kwargs: Provider-specific extra params.

        Returns:
            The assistant's response text.

        Raises:
            RuntimeError: On API errors or timeouts.
        """
        ...
