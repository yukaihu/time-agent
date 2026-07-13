"""Tests for database models and CRUD operations."""

from __future__ import annotations

import uuid

import pytest
from sqlalchemy import select

from database.db import get_session, init_db
from database.models import Activity, DailySummary, Memory, ReminderEvent


@pytest.fixture(autouse=True)
def setup_db():
    """Ensure tables exist before each test."""
    init_db()
    yield
    # Clean up test data after each test to avoid cross-test pollution
    session = get_session()
    try:
        session.query(Activity).delete()
        session.query(DailySummary).delete()
        session.query(Memory).delete()
        session.query(ReminderEvent).delete()
        session.commit()
    except Exception:
        session.rollback()
    finally:
        session.close()


def _uniq_day(prefix: str = "test") -> str:
    """Generate a unique day_key for tests."""
    return f"{prefix}_{uuid.uuid4().hex[:8]}"


class TestActivityModel:
    """Activity CRUD tests."""

    def test_create_and_query(self) -> None:
        """Should persist and retrieve an activity."""
        session = get_session()
        day = _uniq_day("act")
        try:
            act = Activity(
                response="Writing code",
                source="web",
                category="coding",
                day_key=day,
            )
            session.add(act)
            session.commit()
            session.refresh(act)

            assert act.id is not None
            assert act.response == "Writing code"
            assert act.category == "coding"

            result = session.execute(
                select(Activity).where(Activity.day_key == day)
            ).scalar_one()
            assert result.id == act.id
        finally:
            session.close()

    def test_day_key_groups_activities(self) -> None:
        """Activities with different day_keys should be separable."""
        session = get_session()
        day_a = _uniq_day("grp_a")
        day_b = _uniq_day("grp_b")
        try:
            for day in [day_a, day_b]:
                session.add(Activity(response=f"Test {day}", day_key=day))
            session.commit()

            q_a = session.execute(
                select(Activity).where(Activity.day_key == day_a)
            ).scalars().all()
            assert len(q_a) == 1
            assert q_a[0].day_key == day_a
        finally:
            session.close()


class TestDailySummaryModel:
    """DailySummary CRUD tests."""

    def test_create_summary(self) -> None:
        """Should persist a daily summary."""
        session = get_session()
        day = _uniq_day("sum")
        try:
            ds = DailySummary(
                day_key=day,
                summary_markdown="# Test summary",
            )
            session.add(ds)
            session.commit()
            session.refresh(ds)

            assert ds.id is not None
            assert ds.day_key == day
        finally:
            session.close()


class TestMemoryModel:
    """Memory CRUD tests."""

    def test_create_memory(self) -> None:
        """Should persist a memory with importance score."""
        session = get_session()
        try:
            mem = Memory(
                content="Always productive in the morning",
                importance_score=0.8,
                tags="habit,morning",
            )
            session.add(mem)
            session.commit()
            session.refresh(mem)

            assert mem.id is not None
            assert mem.importance_score == 0.8
        finally:
            session.close()


class TestReminderEventModel:
    """ReminderEvent CRUD tests."""

    def test_create_reminder_event(self) -> None:
        """Should persist a reminder event."""
        session = get_session()
        try:
            ev = ReminderEvent(status="sent")
            session.add(ev)
            session.commit()
            session.refresh(ev)

            assert ev.id is not None
            assert ev.status == "sent"
        finally:
            session.close()
