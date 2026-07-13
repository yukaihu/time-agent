"""Long-term memory extractor.

TODO:
- Add periodic extraction triggered by the scheduler.
- Add deduplication of similar memories.
- Add TTL-based decay for older memories.
"""

from __future__ import annotations

import logging
from typing import Any

from llm.base import LLMProvider, Message

logger = logging.getLogger(__name__)

SYSTEM_PROMPT = (
    "You are a memory analyst. From the following user activity log entries, "
    "extract up to 5 important long-term insights, habits, or patterns. "
    "For each insight, provide:\n"
    "1. The insight content (1-2 sentences).\n"
    "2. An importance score from 0.0 to 1.0.\n"
    "3. Up to 3 comma-separated tags.\n\n"
    "Format each insight as:\n"
    "INSIGHT|content|importance_score|tag1,tag2\n\n"
    "Be specific and grounded in the actual data. No fluff."
)


class MemoryExtractor:
    """Extracts long-term memories from activity history.

    Attributes:
        llm: LLM provider instance.
    """

    def __init__(self, llm: LLMProvider | None = None) -> None:
        self.llm = llm

    def extract(
        self,
        activities: list[dict[str, Any]],
        limit: int = 20,
    ) -> list[dict[str, Any]]:
        """Analyse activities and return structured memory dicts.

        Args:
            activities: Recent activity records.
            limit: Maximum number of activities to analyse.

        Returns:
            List of dicts with keys: ``content``, ``importance_score``,
            ``tags``.
        """
        if not activities:
            return []

        activity_lines = []
        for act in activities[:limit]:
            ts = act.get("created_at", "?")
            cat = act.get("category", "?")
            content = act.get("content", "")
            activity_lines.append(f"- [{ts}] [{cat}] {content}")
        prompt_text = "\n".join(activity_lines)

        if not self.llm:
            logger.warning("No LLM available for memory extraction")
            return []

        try:
            resp = self.llm.call(
                messages=[
                    Message("system", SYSTEM_PROMPT),
                    Message("user", f"Activities to analyse:\n{prompt_text}"),
                ],
                temperature=0.3,
                max_tokens=2048,
            )
            return self._parse_response(resp)
        except RuntimeError as exc:
            logger.error("Memory extraction failed: %s", exc)
            return []

    @staticmethod
    def _parse_response(text: str) -> list[dict[str, Any]]:
        """Parse LLM pipe-delimited output into memory dicts.

        Format: INSIGHT|content|importance_score|tag1,tag2
        """
        memories: list[dict[str, Any]] = []
        for line in text.split("\n"):
            line = line.strip()
            if not line.startswith("INSIGHT|"):
                continue
            parts = line.split("|", 3)
            if len(parts) < 3:
                continue
            # parts[0] = "INSIGHT", parts[1] = content,
            # parts[2] = importance_score, parts[3] = tags (optional)
            try:
                score = float(parts[2].strip())
            except ValueError:
                score = 0.5
            memories.append({
                "content": parts[1].strip(),
                "importance_score": score,
                "tags": parts[3].strip() if len(parts) > 3 else "",
            })
        return memories
