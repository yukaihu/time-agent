"""APScheduler-based background task scheduler.

TODO:
- Add job persistence (APScheduler job store) so jobs survive restarts.
- Add per-job logging and error handling.
- Add a way to manually trigger any job from the web UI.
"""

from __future__ import annotations

import logging

from apscheduler.schedulers.background import BackgroundScheduler

logger = logging.getLogger(__name__)


class TaskScheduler:
    """Manages all background scheduled tasks."""

    def __init__(self) -> None:
        self.scheduler = BackgroundScheduler()

    def start(self) -> None:
        """Start the scheduler and register default jobs."""
        from config import get_settings
        settings = get_settings()

        # Calculate check-in interval in minutes
        interval_minutes = settings.check_interval_minutes
        if interval_minutes <= 0:
            interval_minutes = 60

        # Email poll runs 5 minutes before each check-in interval
        email_poll_interval = max(interval_minutes - 5, 1)

        # Run reminder check every minute so it can fire at exact scheduled times
        self.scheduler.add_job(
            "life_agent.app:_job_reminder",
            "cron",
            minute="*",
            id="hourly_reminder",
            name="Hourly Check-in Reminder",
            replace_existing=True,
        )

        self.scheduler.add_job(
            "life_agent.app:_job_email_poll",
            "interval",
            minutes=email_poll_interval,
            id="email_poll",
            name="Email Inbox Poll",
            replace_existing=True,
        )

        self.scheduler.add_job(
            "life_agent.app:_job_daily_summary",
            "cron",
            hour=23,
            minute=55,
            id="daily_summary",
            name="Daily Summary Generation",
            replace_existing=True,
        )

        self.scheduler.add_job(
            "life_agent.app:_job_memory_extraction",
            "cron",
            day_of_week="sun",
            hour=23,
            minute=50,
            id="weekly_memory",
            name="Weekly Memory Extraction",
            replace_existing=True,
        )

        # Weekly report: every Monday at 23:55
        self.scheduler.add_job(
            "life_agent.app:_job_weekly_report",
            "cron",
            day_of_week="mon",
            hour=23,
            minute=55,
            id="weekly_report",
            name="Weekly Report Generation",
            replace_existing=True,
        )

        # Monthly report: 1st of each month at 23:55
        self.scheduler.add_job(
            "life_agent.app:_job_monthly_report",
            "cron",
            day=1,
            hour=23,
            minute=55,
            id="monthly_report",
            name="Monthly Report Generation",
            replace_existing=True,
        )

        self.scheduler.start()
        logger.info("Scheduler started with 6 jobs (check_interval=%dmin, email_poll=%dmin)",
                     interval_minutes, email_poll_interval)

    def restart(self) -> None:
        """Restart the scheduler with updated settings.

        Shuts down existing jobs and re-registers them using the
        latest configuration values.
        """
        try:
            self.scheduler.shutdown(wait=False)
        except Exception:
            pass
        self.start()
        logger.info("Scheduler restarted with updated settings")

    def shutdown(self) -> None:
        """Shutdown the scheduler gracefully."""
        if self.scheduler.running:
            self.scheduler.shutdown(wait=False)
            logger.info("Scheduler shut down")
