"""SQLAlchemy engine and session factories.

TODO:
- Switch to ``async_sessionmaker`` when LangGraph integration begins.
- Add connection-pool tuning for SQLite (check_same_thread=False).
- Add health-check endpoint for the DB.
"""

from __future__ import annotations

from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

from config import get_settings

_engine = None
_sync_session_factory: sessionmaker[Session] | None = None


def get_engine():
    """Return a lazily-created ``SQLAlchemy`` engine."""
    global _engine
    if _engine is None:
        settings = get_settings()
        _engine = create_engine(
            settings.database_url,
            echo=False,
            connect_args={"check_same_thread": False},
        )
    return _engine


def get_session_factory() -> sessionmaker[Session]:
    """Return a lazily-created synchronous session factory."""
    global _sync_session_factory
    if _sync_session_factory is None:
        _sync_session_factory = sessionmaker(bind=get_engine())
    return _sync_session_factory


def get_session() -> Session:
    """Return a new ``Session`` bound to the engine."""
    return get_session_factory()()


def init_db() -> None:
    """Create all tables defined in ``database.models``.

    TODO:
    - Replace with Alembic ``upgrade head`` once migrations exist.
    """
    from database import models  # noqa: F401 — registers ORM classes.

    engine = get_engine()
    models.Base.metadata.create_all(bind=engine)
