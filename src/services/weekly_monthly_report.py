"""Weekly and monthly report generation service.

Provides LLM-powered analysis over arbitrary date ranges (weekly and
monthly) using previously generated daily analyst reports as input.

Features:
- Reads daily reports from data/daily_reports/ directory.
- Persists generated reports to DB and file system.
- Monthly reports aggregate weekly reports for efficiency.
- Auto/manual source tracking with skip logic.
"""

from __future__ import annotations

import logging
import re
from datetime import datetime, timedelta, timezone
from enum import Enum
from pathlib import Path
from typing import Any

from config import get_settings
from paths import PROJECT_ROOT
from llm.base import LLMProvider, Message

logger = logging.getLogger(__name__)




# Prompt for weekly report generation from daily reports
WEEKLY_ANALYST_SYSTEM = (
    "You are a team of three analysts reviewing a user's weekly activity "
    "based on their daily analyst reports. Generate THREE separate analyses "
    "from different perspectives. Use the format:\n\n"
    "=== 产品经理 ===\n"
    "{analysis}\n\n"
    "=== 数据分析师 ===\n"
    "{analysis}\n\n"
    "=== 时间教练 ===\n"
    "{analysis}\n\n"
    "Each analysis must cover:\n"
    "1. 整体行动和表现总结\n"
    "2. 存在的问题和做得好的地方\n"
    "3. 可以改进的具体步骤\n\n"
    "Be specific, grounded in the actual daily reports, and actionable. "
    "Write in Chinese."
)

# Prompt for monthly report generation from weekly reports + daily gaps
MONTHLY_ANALYST_SYSTEM = (
    "You are a team of three analysts reviewing a user's monthly activity "
    "based on their weekly analyst reports and any daily gaps. Generate THREE "
    "separate analyses from different perspectives. Use the format:\n\n"
    "=== 产品经理 ===\n"
    "{analysis}\n\n"
    "=== 数据分析师 ===\n"
    "{analysis}\n\n"
    "=== 时间教练 ===\n"
    "{analysis}\n\n"
    "Each analysis must cover:\n"
    "1. 整体行动和表现总结\n"
    "2. 存在的问题和做得好的地方\n"
    "3. 可以改进的具体步骤\n\n"
    "Be specific, grounded in the weekly reports and daily data, and actionable. "
    "Write in Chinese."
)


class PeriodType(str, Enum):
    """Type of periodic report."""
    WEEKLY = "weekly"
    MONTHLY = "monthly"


class WeeklyMonthlyReportService:
    """Generates weekly and monthly reports via the LLM.

    Attributes:
        llm: LLM provider instance.
    """

    def __init__(self, llm: LLMProvider | None = None) -> None:
        self.llm = llm
        settings = get_settings()
        self.reports_dir = PROJECT_ROOT / settings.data_dir / "reports"
        self.daily_reports_dir = PROJECT_ROOT / settings.data_dir / "daily_reports"
        self.reports_dir.mkdir(parents=True, exist_ok=True)
        self.weekly_dir = self.reports_dir / "weekly"
        self.monthly_dir = self.reports_dir / "monthly"
        self.weekly_dir.mkdir(parents=True, exist_ok=True)
        self.monthly_dir.mkdir(parents=True, exist_ok=True)
        self.daily_reports_dir.mkdir(parents=True, exist_ok=True)

    def build_period_dates(
        self,
        period_type: PeriodType,
        reference_date: str | None = None,
    ) -> tuple[str, str]:
        """Compute the start and end dates for a given period.

        Args:
            period_type: ``weekly`` or ``monthly``.
            reference_date: Optional ``YYYY-MM-DD`` string. Defaults to today.

        Returns:
            Tuple of ``(start_date, end_date)`` as ``YYYY-MM-DD`` strings.
        """
        now_local = datetime.now(timezone.utc).astimezone(
            timezone(timedelta(hours=get_settings().timezone_offset))
        )
        ref = (
            datetime.strptime(reference_date, "%Y-%m-%d")
            if reference_date
            else now_local.replace(hour=0, minute=0, second=0, microsecond=0)
        )

        if period_type == PeriodType.WEEKLY:
            start = ref - timedelta(days=ref.weekday())
            end = start + timedelta(days=6)
        else:
            start = ref.replace(day=1)
            if start.month == 12:
                end = start.replace(year=start.year + 1, month=1, day=1) - timedelta(days=1)
            else:
                end = start.replace(month=start.month + 1, day=1) - timedelta(days=1)

        return start.strftime("%Y-%m-%d"), end.strftime("%Y-%m-%d")

    def generate_period_key(
        self,
        period_type: PeriodType,
        start_date: str,
        end_date: str,
    ) -> str:
        """Generate a unique period key for storage."""
        if period_type == PeriodType.WEEKLY:
            dt = datetime.strptime(start_date, "%Y-%m-%d")
            iso_cal = dt.isocalendar()
            return f"{iso_cal[0]}-W{iso_cal[1]:02d}"
        else:
            dt = datetime.strptime(start_date, "%Y-%m-%d")
            return dt.strftime("%Y-%m")

    def _load_daily_reports(
        self,
        start_date: str,
        end_date: str,
    ) -> list[dict[str, Any]]:
        """Load daily analyst reports from the daily_reports directory.

        Args:
            start_date: Period start YYYY-MM-DD.
            end_date: Period end YYYY-MM-DD.

        Returns:
            List of dicts with day_key and report content.
        """
        reports = []
        start_dt = datetime.strptime(start_date, "%Y-%m-%d")
        end_dt = datetime.strptime(end_date, "%Y-%m-%d")

        current = start_dt
        while current <= end_dt:
            day_key = current.strftime("%Y-%m-%d")
            report_file = self.daily_reports_dir / f"{day_key}.md"
            if report_file.exists():
                content = report_file.read_text(encoding="utf-8")
                if content.strip():
                    reports.append({
                        "day_key": day_key,
                        "report": content,
                    })
            current += timedelta(days=1)

        logger.info("Loaded %d daily reports for %s to %s", len(reports), start_date, end_date)
        return reports

    def _build_weekly_prompt(
        self,
        daily_reports: list[dict[str, Any]],
    ) -> str:
        """Build prompt text from daily reports for weekly analysis."""
        if not daily_reports:
            return "No daily reports available for this period."

        lines = ["Here are the daily analyst reports for this week:\n"]
        for dr in daily_reports:
            lines.append(f"--- {dr['day_key']} ---")
            lines.append(dr["report"])
            lines.append("")
        return "\n".join(lines)

    def _build_monthly_prompt(
        self,
        weekly_reports: list[dict[str, Any]],
        daily_reports: list[dict[str, Any]],
    ) -> str:
        """Build prompt text from weekly reports + daily gaps for monthly analysis."""
        lines = ["Here is the monthly activity summary:\n"]

        # Start with weekly reports
        if weekly_reports:
            lines.append("## Weekly Reports")
            for wr in weekly_reports:
                lines.append(wr["report"])
                lines.append("")

        # Then add daily gaps not covered by weekly reports
        if daily_reports:
            lines.append("## Additional Daily Details")
            for dr in daily_reports:
                lines.append(f"--- {dr['day_key']} ---")
                lines.append(dr["report"])
                lines.append("")

        return "\n".join(lines) if lines else "No reports available for this period."

    def generate_period_report(
        self,
        period_type: PeriodType,
        start_date: str,
        end_date: str,
        source: str = "manual",
        session: Any = None,
    ) -> str:
        """Generate a weekly or monthly analyst report from daily reports.

        Falls back to raw activity records if no daily reports exist.

        Args:
            period_type: Type of period.
            start_date: Period start YYYY-MM-DD.
            end_date: Period end YYYY-MM-DD.
            source: "manual" or "auto".
            session: SQLAlchemy session for DB persistence.

        Returns:
            Markdown report string with analyst perspectives.
        """
        if period_type == PeriodType.WEEKLY:
            system_prompt = WEEKLY_ANALYST_SYSTEM
            daily_reports = self._load_daily_reports(start_date, end_date)
            prompt_text = self._build_weekly_prompt(daily_reports)

            # Fallback: if no daily reports, use raw activities
            if "No daily reports" in prompt_text and session:
                prompt_text = self._load_activities_as_prompt(session, start_date, end_date)
        else:
            system_prompt = MONTHLY_ANALYST_SYSTEM
            weekly_reports = self._load_weekly_reports(start_date, end_date)
            daily_reports = self._load_daily_reports(start_date, end_date)
            prompt_text = self._build_monthly_prompt(weekly_reports, daily_reports)

            # Fallback: if no data at all, use raw activities
            if ("No reports" in prompt_text or "No data" in prompt_text) and session:
                prompt_text = self._load_activities_as_prompt(session, start_date, end_date)

        if not prompt_text or "No" in prompt_text:
            report = f"# {period_type.title()} Report — {start_date} to {end_date}\n\nNo data available for this period."
            self._save_report(period_type, start_date, end_date, source, report, 0, session)
            return report

        try:
            if not self.llm:
                logger.error("LLM not configured")
                report = f"# {period_type.title()} Report — {start_date} to {end_date}\n\n**LLM not configured.**"
                self._save_report(period_type, start_date, end_date, source, report, 0, session)
                return report

            resp = self.llm.call(
                messages=[
                    Message("system", system_prompt),
                    Message("user", f"Period: {start_date} 至 {end_date}\n\n{prompt_text}"),
                ],
                temperature=0.7,
                max_tokens=4096,
            )
            report = resp.strip()
            self._save_report(period_type, start_date, end_date, source, report, 0, session)
            return report
        except RuntimeError as exc:
            logger.error("Period report generation failed: %s", exc)
            report = f"# {period_type.title()} Report — {start_date} to {end_date}\n\n**Generation failed:** {exc}"
            self._save_report(period_type, start_date, end_date, source, report, 0, session)
            return report

    def _load_weekly_reports(
        self,
        start_date: str,
        end_date: str,
    ) -> list[dict[str, Any]]:
        """Load existing weekly reports within a date range."""
        reports = []
        start_dt = datetime.strptime(start_date, "%Y-%m-%d")
        end_dt = datetime.strptime(end_date, "%Y-%m-%d")

        # Align to Monday
        week_start = start_dt - timedelta(days=start_dt.weekday())
        while week_start <= end_dt:
            week_end = week_start + timedelta(days=6)
            week_key = self.generate_period_key(PeriodType.WEEKLY,
                week_start.strftime("%Y-%m-%d"),
                week_end.strftime("%Y-%m-%d"),
            )
            report_file = self.weekly_dir / f"{week_key}.md"
            if report_file.exists():
                content = report_file.read_text(encoding="utf-8")
                if content.strip():
                    reports.append({
                        "period_key": week_key,
                        "start_date": week_start.strftime("%Y-%m-%d"),
                        "end_date": week_end.strftime("%Y-%m-%d"),
                        "report": content,
                    })
            week_start += timedelta(days=7)

        logger.info("Loaded %d weekly reports for monthly analysis", len(reports))
        return reports

    def _load_activities_as_prompt(
        self,
        session: Any,
        start_date: str,
        end_date: str,
    ) -> str:
        """Fallback: load raw activity records for a date range.

        Args:
            session: SQLAlchemy session.
            start_date: Period start YYYY-MM-DD.
            end_date: Period end YYYY-MM-DD.

        Returns:
            Formatted activity prompt text.
        """
        from database.models import Activity

        activities = (
            session.query(Activity)
            .filter(Activity.source.in_(["web", "email"]))
            .filter(Activity.day_key >= start_date)
            .filter(Activity.day_key <= end_date)
            .order_by(Activity.created_at)
            .all()
        )

        if not activities:
            return "No activities recorded during this period."

        lines = [f"Raw activity records from {start_date} to {end_date}:"]
        for a in activities:
            ts = a.created_at
            if ts.tzinfo:
                from datetime import timezone as tz
                ts = ts.astimezone(tz(timedelta(hours=get_settings().timezone_offset)))
            ts_str = ts.strftime("%H:%M")
            lines.append(f"- [{ts_str}] [{a.category}] {a.response}")
        return "\n".join(lines)

    def _save_report(
        self,
        period_type: PeriodType,
        start_date: str,
        end_date: str,
        source: str,
        report_markdown: str,
        activity_count: int,
        session: Any = None,
    ) -> None:
        """Save report to both DB and file system."""
        period_key = self.generate_period_key(period_type, start_date, end_date)

        if period_type == PeriodType.WEEKLY:
            file_path = self.weekly_dir / f"{period_key}.md"
        else:
            file_path = self.monthly_dir / f"{period_key}.md"

        file_path.write_text(report_markdown, encoding="utf-8")
        logger.info("Saved %s report to file: %s", period_type, file_path)

        if session:
            from database.models import PeriodicReport
            existing = (
                session.query(PeriodicReport)
                .filter_by(period_key=period_key)
                .first()
            )
            if existing:
                existing.report_markdown = report_markdown
                existing.source = source
                existing.updated_at = datetime.now(timezone.utc)
            else:
                new_report = PeriodicReport(
                    period_type=period_type.value,
                    period_key=period_key,
                    start_date=start_date,
                    end_date=end_date,
                    report_markdown=report_markdown,
                    source=source,
                )
                session.add(new_report)
            try:
                session.commit()
            except Exception:
                session.rollback()
                logger.exception("Failed to save report to DB")

    def get_saved_report(
        self,
        period_type: PeriodType,
        start_date: str,
        end_date: str,
        session: Any = None,
    ) -> str | None:
        """Retrieve a previously generated report from DB or file."""
        period_key = self.generate_period_key(period_type, start_date, end_date)

        if session:
            from database.models import PeriodicReport
            report_record = (
                session.query(PeriodicReport)
                .filter_by(period_key=period_key)
                .first()
            )
            if report_record and report_record.report_markdown:
                return report_record.report_markdown

        if period_type == PeriodType.WEEKLY:
            file_path = self.weekly_dir / f"{period_key}.md"
        else:
            file_path = self.monthly_dir / f"{period_key}.md"

        if file_path.exists():
            return file_path.read_text(encoding="utf-8")

        return None

    def get_all_reports(
        self,
        period_type: PeriodType | None = None,
        session: Any = None,
    ) -> list[dict[str, Any]]:
        """List all saved periodic reports."""
        reports = []

        if session:
            from database.models import PeriodicReport
            query = session.query(PeriodicReport)
            if period_type:
                query = query.filter_by(period_type=period_type.value)
            query = query.order_by(PeriodicReport.created_at.desc())

            for r in query.all():
                reports.append({
                    "id": r.id,
                    "period_type": r.period_type,
                    "period_key": r.period_key,
                    "start_date": r.start_date,
                    "end_date": r.end_date,
                    "source": r.source,
                    "created_at": r.created_at.isoformat() if r.created_at else "",
                })

        dirs = {
            PeriodType.WEEKLY: self.weekly_dir,
            PeriodType.MONTHLY: self.monthly_dir,
        }

        for ptype, dirpath in dirs.items():
            if period_type and ptype != period_type:
                continue
            for f in dirpath.glob("*.md"):
                period_key = f.stem
                if any(r["period_key"] == period_key for r in reports):
                    continue
                try:
                    content = f.read_text(encoding="utf-8")
                    reports.append({
                        "id": None,
                        "period_type": ptype.value,
                        "period_key": period_key,
                        "start_date": "",
                        "end_date": "",
                        "source": "unknown",
                        "created_at": f.stat().st_ctime_isoformat() if hasattr(f.stat(), 'st_ctime_isoformat') else "",
                        "has_report": bool(content.strip()),
                    })
                except Exception:
                    pass

        reports.sort(key=lambda r: r.get("created_at", ""), reverse=True)
        return reports

    def should_skip_auto(
        self,
        period_type: PeriodType,
        start_date: str,
        end_date: str,
        session: Any = None,
    ) -> bool:
        """Check if auto-generation should be skipped because manual exists."""
        period_key = self.generate_period_key(period_type, start_date, end_date)

        if session:
            from database.models import PeriodicReport
            manual_report = (
                session.query(PeriodicReport)
                .filter_by(period_key=period_key, source="manual")
                .first()
            )
            if manual_report:
                logger.info("Skipping auto %s report for %s (manual exists)", period_type, period_key)
                return True

        return False

    def get_daily_reports_list(
        self,
        start_date: str,
        end_date: str,
    ) -> list[dict[str, Any]]:
        """Get list of available daily reports in a date range.

        Used by the frontend to show which days have reports.
        """
        reports = []
        start_dt = datetime.strptime(start_date, "%Y-%m-%d")
        end_dt = datetime.strptime(end_date, "%Y-%m-%d")

        current = start_dt
        while current <= end_dt:
            day_key = current.strftime("%Y-%m-%d")
            report_file = self.daily_reports_dir / f"{day_key}.md"
            if report_file.exists():
                content = report_file.read_text(encoding="utf-8")
                reports.append({
                    "day_key": day_key,
                    "has_report": bool(content.strip()),
                    "file_path": str(report_file),
                })
            current += timedelta(days=1)

        return reports
