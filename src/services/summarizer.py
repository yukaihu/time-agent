"""Daily summariser — generates structured daily digests via LLM.

Produces a comprehensive Markdown summary with nine fixed sections plus
four analyst perspectives. Reports are saved to data/daily_reports/ for
later weekly/monthly aggregation.

TODO:
- Cache previous summaries to avoid regenerating unchanged days.
- Add weekly/monthly aggregation summaries.
- Add configurable summary length and detail level.
"""

from __future__ import annotations

import logging
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from config import get_settings
from llm.base import LLMProvider, Message

logger = logging.getLogger(__name__)

from paths import PROJECT_ROOT

MAIN_SUMMARY_SYSTEM = (
    "You are a personal productivity analyst. Based on the user's activity "
    "log for today, generate a comprehensive daily summary in Markdown. "
    "You MUST include ALL of these sections exactly as titled:\n\n"
    "## 1. 今天做了什么\n"
    "## 2. 时间线\n"
    "## 3. 时间使用观察\n"
    "## 4. 状态/能量观察\n"
    "## 5. 今天的亮点\n"
    "## 6. 可以改进的地方\n"
    "## 7. 提升效率建议\n"
    "## 8. 可以试错的方向\n"
    "## 9. 明天建议主线\n\n"
    "Be specific, grounded in the actual data, and actionable. "
    "No generic advice. Write in Chinese."
)

ANALYST_SYSTEM = (
    "You are a team of four analysts reviewing a user's daily activity log. "
    "Generate FOUR separate analyses, each from a different perspective. "
    "Use the format:\n\n"
    "=== 复盘搭子 ===\n"
    "{analysis}\n\n"
    "=== 产品经理 ===\n"
    "{analysis}\n\n"
    "=== 数据分析师 ===\n"
    "{analysis}\n\n"
    "=== 时间教练 ===\n"
    "{analysis}\n\n"
    "Each analysis must be specific to the actual activities, not generic. "
    "Write in Chinese."
)


class Summarizer:
    """Generates daily summaries and analyst perspectives via LLM.

    Attributes:
        llm: LLM provider instance.
    """

    def __init__(self, llm: LLMProvider) -> None:
        self.llm = llm
        from config import get_settings
        self.reports_dir = PROJECT_ROOT / "data" / "daily_reports"

    def generate_daily_summary(
        self,
        day_key: str,
        activities: list[dict[str, Any]],
    ) -> str:
        """Generate a full daily summary in Markdown.

        Args:
            day_key: Date string ``YYYY-MM-DD``.
            activities: List of activity dicts for the day.

        Returns:
            Complete Markdown summary string.
        """
        if not activities:
            return f"# Daily Summary — {day_key}\n\nNo activities recorded today."

        activity_lines = []
        for act in activities:
            ts = act.get("created_at", "?")
            if isinstance(ts, datetime):
                ts = ts.strftime("%H:%M")
            cat = act.get("category", "?")
            content = act.get("content", "")
            activity_lines.append(f"- [{ts}] [{cat}] {content}")
        prompt_text = "\n".join(activity_lines)

        try:
            resp = self.llm.call(
                messages=[
                    Message("system", MAIN_SUMMARY_SYSTEM),
                    Message("user", f"Date: {day_key}\nActivities:\n{prompt_text}"),
                ],
                temperature=0.7,
                max_tokens=4096,
            )
            return resp.strip()
        except RuntimeError as exc:
            logger.error("Daily summary generation failed: %s", exc)
            return f"# Daily Summary — {day_key}\n\n**Summary generation failed:** {exc}"

    def generate_analyst_summaries(
        self,
        day_key: str,
        activities: list[dict[str, Any]],
    ) -> str:
        """Generate four analyst perspectives.

        Args:
            day_key: Date string ``YYYY-MM-DD``.
            activities: List of activity dicts for the day.

        Returns:
            Markdown text containing all four analyst analyses.
        """
        if not activities:
            return "## Analyst Reviews\n\nNo activities to analyse."

        activity_lines = []
        for act in activities:
            ts = act.get("created_at", "?")
            if isinstance(ts, datetime):
                ts = ts.strftime("%H:%M")
            cat = act.get("category", "?")
            content = act.get("content", "")
            activity_lines.append(f"- [{ts}] [{cat}] {content}")
        prompt_text = "\n".join(activity_lines)

        try:
            resp = self.llm.call(
                messages=[
                    Message("system", ANALYST_SYSTEM),
                    Message("user", f"Date: {day_key}\nActivities:\n{prompt_text}"),
                ],
                temperature=0.7,
                max_tokens=4096,
            )
            report_md = resp.strip()

            # Save to file
            file_path = self.reports_dir / f"{day_key}.md"
            file_path.write_text(report_md, encoding="utf-8")
            logger.info("Saved daily analyst report to %s", file_path)

            logger.info("Daily analyst report saved for %s (file: %s)", day_key, file_path)

            return report_md
        except RuntimeError as exc:
            logger.error("Analyst summary generation failed: %s", exc)
            return "## Analyst Reviews\n\n**Generation failed:** " + str(exc)
