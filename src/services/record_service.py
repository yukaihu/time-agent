"""Record service — orchestrates activity ingestion, categorisation,
and persistence.

This is the central entry point for all user-submitted activity data.

TODO:
- Add batch import from CSV / JSON.
- Add duplicate detection for near-identical submissions.
- Add validation rules for response length and content.
"""

from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone

from sqlalchemy.orm import Session

from database.models import Activity
from services.categorizer import Categorizer

logger = logging.getLogger(__name__)


class RecordService:
    """Manages activity record creation and categorisation.

    Attributes:
        categorizer: Category assignment service.
    """

    def __init__(self, categorizer: Categorizer | None = None) -> None:
        self.categorizer = categorizer

    def create_record(
        self,
        session: Session,
        response: str,
        source: str = "web",
        message: str = "你现在在做什么？",
        created_at: datetime | None = None,
    ) -> Activity:
        """Persist a new activity record.

        Args:
            session: SQLAlchemy session.
            response: User's reply text.
            source: Origin of the record (web/email/reminder/system).
            message: The prompt that triggered this response.
            created_at: Optional explicit timestamp. If provided, used for
                both ``day_key`` and ``created_at`` (converted to UTC).
                If None, uses current local time (for web submissions).

        Returns:
            The persisted ``Activity`` instance.
        """
        from config import get_settings
        settings = get_settings()

        if created_at is not None:
            # Use the provided timestamp (e.g., from email Date header)
            # Convert to UTC for storage, use local time for day_key
            if created_at.tzinfo is None:
                # Naive datetime assumed to be UTC
                created_at = created_at.replace(tzinfo=timezone.utc)
            # Convert to UTC for storage
            utc_created = created_at.astimezone(timezone.utc)
            # Compute day_key from local time
            local_time = utc_created.astimezone(
                timezone(timedelta(hours=settings.timezone_offset))
            )
            day_key = local_time.strftime("%Y-%m-%d")
        else:
            # Web submission: use current local time
            local_now = datetime.now(timezone.utc).astimezone(
                timezone(timedelta(hours=settings.timezone_offset))
            )
            day_key = local_now.strftime("%Y-%m-%d")
            utc_created = datetime.now(timezone.utc)

        category = "other"
        if self.categorizer:
            category = self.categorizer.categorize(response)

        record = Activity(
            message=message,
            response=response,
            source=source,
            category=category,
            day_key=day_key,
            processed_status="done",
            created_at=utc_created,
        )
        session.add(record)
        session.commit()
        session.refresh(record)
        logger.info("Created activity #%d: [%s] %s", record.id, category, response[:50])
        return record
