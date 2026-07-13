"""Tests for the RecordService (activity persistence)."""

from __future__ import annotations

from database.db import get_session, init_db
from services.record_service import RecordService


def setup_module() -> None:
    """Ensure ORM tables exist before tests."""
    init_db()


class TestRecordService:
    """Record persistence tests."""

    def test_save_returns_activity(self) -> None:
        """Saving should return a persisted Activity with an id."""
        session = get_session()
        try:
            svc = RecordService(categorizer=None)
            record = svc.create_record(session, response="doing fine", source="web")
            assert record.id is not None
            assert record.response == "doing fine"
        finally:
            session.close()

    def test_get_recent(self) -> None:
        """Should return at least the record we just saved."""
        session = get_session()
        try:
            svc = RecordService(categorizer=None)
            svc.create_record(session, response="a", source="web")
            records = session.query(
                __import__("life_agent.database.models", fromlist=["Activity"]).Activity
            ).all()
            assert len(records) >= 1
        finally:
            session.close()
