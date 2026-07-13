"""Tests for service layer: categorizer, summarizer stub, memory extractor stub."""

from __future__ import annotations

from services.categorizer import Categorizer
from services.memory_extractor import MemoryExtractor
from services.summarizer import Summarizer


class TestCategorizer:
    """Categorizer tests — keyword fallback when no LLM."""

    def test_keyword_fallback_research(self) -> None:
        """Should detect research category from coding keywords."""
        cat = Categorizer(llm=None)
        assert cat.categorize("Writing Python code") == "research"
        assert cat.categorize("Debugging the build system") == "research"

    def test_keyword_fallback_phone(self) -> None:
        """Should detect phone/rest category."""
        cat = Categorizer(llm=None)
        assert cat.categorize("Taking a nap") == "phone"
        assert cat.categorize("Sleeping") == "phone"

    def test_keyword_fallback_other(self) -> None:
        """Should fall back to other for unknown text."""
        cat = Categorizer(llm=None)
        result = cat.categorize("Something completely unrelated xyz123")
        assert result == "other"


class TestSummarizerStub:
    """Summarizer returns placeholder when LLM is unavailable."""

    def test_no_llm_returns_placeholder(self) -> None:
        """Without an LLM, summarizer should return a placeholder."""
        summary = Summarizer(llm=None)
        # This should not raise
        result = summary.generate_daily_summary("2026-06-15", [])
        assert "No activities" in result


class TestMemoryExtractor:
    """Memory extractor returns empty list without LLM."""

    def test_no_llm_returns_empty(self) -> None:
        """Without an LLM, memory extraction should return []."""
        extractor = MemoryExtractor(llm=None)
        result = extractor.extract([])
        assert result == []

    def test_parse_response_format(self) -> None:
        """Should correctly parse pipe-delimited LLM output."""
        sample = (
            "INSIGHT|Always focused on deep work in the morning|0.9|focus,morning\n"
            "INSIGHT|Tends to procrastinate on admin tasks|0.7|procrastination,admin\n"
        )
        result = MemoryExtractor._parse_response(sample)
        assert len(result) == 2
        assert result[0]["content"] == "Always focused on deep work in the morning"
        assert result[0]["importance_score"] == 0.9
        assert result[1]["tags"] == "procrastination,admin"
