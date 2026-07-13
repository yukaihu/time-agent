"""SQLAlchemy ORM models for the Life Agent.

Defines five persistent entities:
- ``Activity``: individual user check-in records.
- ``DailySummary``: generated daily digest stored in Markdown and SQLite.
- ``Memory``: long-term extracted insights from historical activities.
- ``ReminderEvent``: tracking of scheduled check-in reminders.
- ``PeriodicReport``: generated weekly/monthly reports.

TODO:
- Add indexes on ``day_key`` and ``created_at`` for efficient queries.
- Add soft-delete flag for archival.
- Add ``tags`` JSON column to Activity for future tagging.
"""

from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import (
    DateTime,
    Enum,
    Float,
    ForeignKey,
    Integer,
    String,
    Text,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


class Base(DeclarativeBase):
    """Base class for all ORM models."""

    pass


class Activity(Base):
    """Represents a single user check-in record.

    Attributes:
        id: Primary key.
        message: The reminder prompt sent to the user.
        response: User's reply content.
        source: Where the response came from (web/email/reminder/system).
        category: Auto-classified category.
        processed_status: Whether LLM processing is done.
        day_key: Date key for grouping (YYYY-MM-DD).
        created_at: Timestamp.
    """

    __tablename__ = "activities"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    message: Mapped[str] = mapped_column(Text, nullable=False, default="你现在在做什么？")
    response: Mapped[str] = mapped_column(Text, nullable=False, default="")
    source: Mapped[str] = mapped_column(String(20), nullable=False, default="web")
    category: Mapped[str] = mapped_column(String(30), nullable=False, default="other")
    processed_status: Mapped[str] = mapped_column(
        String(20),
        nullable=False,
        default="pending",
    )
    day_key: Mapped[str] = mapped_column(String(10), nullable=False, default="")
    created_at: Mapped[datetime] = mapped_column(
        DateTime,
        default=lambda: datetime.now(timezone.utc),
    )

    memories: Mapped[list["Memory"]] = relationship(
        "Memory",
        back_populates="activity",
        cascade="all, delete-orphan",
    )

    def __repr__(self) -> str:
        return (
            f"<Activity(id={self.id}, source={self.source}, "
            f"category={self.category}, day_key={self.day_key})>"
        )


class DailySummary(Base):
    """Stores a generated daily digest.

    Attributes:
        id: Primary key.
        day_key: The date this summary covers (YYYY-MM-DD).
        summary_markdown: Main summary Markdown content.
        analyst_markdown: Four analyst perspectives Markdown content.
        created_at: When the summary was first generated.
        updated_at: Last modification time.
    """

    __tablename__ = "daily_summaries"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    day_key: Mapped[str] = mapped_column(String(10), unique=True, nullable=False)
    summary_markdown: Mapped[str] = mapped_column(Text, nullable=False, default="")
    analyst_markdown: Mapped[str] = mapped_column(Text, nullable=False, default="")
    created_at: Mapped[datetime] = mapped_column(
        DateTime,
        default=lambda: datetime.now(timezone.utc),
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime,
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
    )

    def __repr__(self) -> str:
        return f"<DailySummary(day_key={self.day_key})>"


class Memory(Base):
    """Long-term extracted insight from activities.

    Attributes:
        id: Primary key.
        content: The memory text.
        source_activity_id: FK to the originating activity.
        created_at: Extraction timestamp.
        importance_score: 0.0 - 1.0 relevance rating.
        tags: Comma-separated tag string.
    """

    __tablename__ = "memories"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    source_activity_id: Mapped[int | None] = mapped_column(
        Integer,
        ForeignKey("activities.id"),
        nullable=True,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime,
        default=lambda: datetime.now(timezone.utc),
    )
    importance_score: Mapped[float] = mapped_column(Float, default=0.5)
    tags: Mapped[str] = mapped_column(String(200), default="")

    activity: Mapped[Activity | None] = relationship("Activity", back_populates="memories")

    def __repr__(self) -> str:
        return f"<Memory(id={self.id}, importance={self.importance_score})>"


class ReminderEvent(Base):
    """Tracks each scheduled check-in reminder.

    Attributes:
        id: Primary key.
        scheduled_at: When the reminder was supposed to fire.
        sent_at: Actual send time (NULL if failed).
        status: success / failed / pending / acknowledged.
        error_message: If status is failed.
        user_response_at: When the user replied after this reminder.
    """

    __tablename__ = "reminder_events"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    scheduled_at: Mapped[datetime] = mapped_column(
        DateTime,
        default=lambda: datetime.now(timezone.utc),
    )
    sent_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    status: Mapped[str] = mapped_column(String(20), default="pending")
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    user_response_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)

    def __repr__(self) -> str:
        return f"<ReminderEvent(id={self.id}, status={self.status})>"


class PeriodicReport(Base):
    """Stores generated weekly/monthly reports.

    Attributes:
        id: Primary key.
        period_type: "weekly" or "monthly".
        period_key: e.g. "2026-W25" for weekly, "2026-06" for monthly.
        start_date: Period start (YYYY-MM-DD).
        end_date: Period end (YYYY-MM-DD).
        report_markdown: Full report Markdown content.
        source: "manual" or "auto".
        created_at: Generation timestamp.
    """

    __tablename__ = "periodic_reports"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    period_type: Mapped[str] = mapped_column(String(10), nullable=False)
    period_key: Mapped[str] = mapped_column(String(20), nullable=False)
    start_date: Mapped[str] = mapped_column(String(10), nullable=False)
    end_date: Mapped[str] = mapped_column(String(10), nullable=False)
    report_markdown: Mapped[str] = mapped_column(Text, nullable=False, default="")
    source: Mapped[str] = mapped_column(String(10), nullable=False, default="auto")
    created_at: Mapped[datetime] = mapped_column(
        DateTime,
        default=lambda: datetime.now(timezone.utc),
    )

    def __repr__(self) -> str:
        return f"<PeriodicReport(type={self.period_type}, key={self.period_key})>"


