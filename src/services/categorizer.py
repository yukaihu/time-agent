"""Activity categoriser — classifies raw user text into categories.

TODO:
- Add custom user-defined categories via settings.
"""

from __future__ import annotations

import logging
import re

from llm.base import LLMProvider, Message

logger = logging.getLogger(__name__)

KNOWN_CATEGORIES = [
    "research", "stock", "video", "phone", "admin",
    "meeting", "reading", "fitness", "other",
]

SYSTEM_PROMPT = (
    "You are a classifier. Given a user's text response about what they are doing, "
    "assign it exactly ONE category from this list: {categories}. "
    "Category meanings:\n"
    "  research: 科研工作、写论文、跑实验、写代码、仿真\n"
    "  stock: 研究股票、看盘、分析行情、投资相关\n"
    "  video: 剪视频、制作视频内容\n"
    "  phone: 玩手机、刷社交媒体、摸鱼、娱乐\n"
    "  admin: 处理杂事、回邮件、填表格、日常事务\n"
    "  meeting: 开会、与别人讨论工作\n"
    "  reading: 读文献、看书、学习新知识\n"
    "  fitness: 运动、健身、锻炼\n"
    "Return ONLY the category name, nothing else."
)


class Categorizer:
    """Classifies activity text into known categories via LLM or keyword fallback."""

    def __init__(self, llm: LLMProvider | None = None) -> None:
        self.llm = llm

    def categorize(self, text: str) -> str:
        """Classify text and return the category name.

        Falls back to simple keyword matching if LLM is unavailable.
        """
        if not self.llm:
            return self._keyword_fallback(text)

        categories_str = ", ".join(KNOWN_CATEGORIES)
        try:
            resp = self.llm.call(
                messages=[
                    Message("system", SYSTEM_PROMPT.format(categories=categories_str)),
                    Message("user", text),
                ],
                temperature=0.0,
                max_tokens=10,
            )
            cleaned = re.sub(r"[^a-zA-Z]", "", resp.strip().lower())
            if cleaned in KNOWN_CATEGORIES:
                return cleaned
        except RuntimeError as exc:
            logger.warning("Categorization LLM failed, falling back: %s", exc)

        return self._keyword_fallback(text)

    @staticmethod
    def _keyword_fallback(text: str) -> str:
        """Keyword-based fallback categorisation."""
        low = text.lower()
        mapping = {
            # research
            "code": "research", "program": "research", "debug": "research",
            "build": "research", "compile": "research", "script": "research",
            "api": "research", "simul": "research", "specfem": "research",
            "experiment": "research", "paper": "research", "thesis": "research",
            "lab": "research", "dataset": "research", "model": "research",
            "algorithm": "research",
            # stock
            "stock": "stock", "股票": "stock", "基金": "stock", "行情": "stock",
            "k线": "stock", "大盘": "stock", "美股": "stock", "a股": "stock",
            "etf": "stock", "财报": "stock",
            # video
            "video": "video", "剪": "video", "剪辑": "video", "视频": "video", "pr": "video",
            "final cut": "video", "达芬奇": "video", "davinci": "video",
            "ae": "video", "premiere": "video",
            # phone / rest / entertainment
            "phone": "phone", "手机": "phone", "微信": "phone", "小红书": "phone",
            "抖音": "phone", "b站": "phone", "youtube": "phone", "刷": "phone",
            "摸鱼": "phone", "游戏": "phone", "game": "phone", "娱乐": "phone",
            "rest": "phone", "sleep": "phone", "nap": "phone", "break": "phone",
            "relax": "phone", "躺": "phone",
            # admin
            "email": "admin", "邮件": "admin", "表格": "admin", "report": "admin",
            "spreadsheet": "admin", "报销": "admin", "form": "admin",
            "填表": "admin", "杂事": "admin", "事务": "admin",
            # meeting
            "meeting": "meeting", "开会": "meeting", "call": "meeting",
            "discuss": "meeting", "讨论": "meeting", "组会": "meeting",
            "汇报": "meeting",
            # reading
            "read": "reading", "读书": "reading", "看书": "reading",
            "文献": "reading", "journal": "reading", "article": "reading",
            "book": "reading",
            # fitness
            "fitness": "fitness", "健身": "fitness", "exercise": "fitness",
            "运动": "fitness", "跑步": "fitness", "run": "fitness",
            "gym": "fitness", "举铁": "fitness", "瑜伽": "fitness",
            "yoga": "fitness", "游泳": "fitness", "swim": "fitness",
            "walk": "fitness", "散步": "fitness",
        }
        for keyword, cat in mapping.items():
            if keyword in low:
                return cat
        return "other"
