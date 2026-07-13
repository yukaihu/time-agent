"""Life Agent — FastAPI application entry point.
测试
TODO:
- Add CORS middleware for mobile device access.
- Add authentication (simple token or session).
- Add API v1 prefix for future REST consumers.
- Add health-check endpoint (/health).
"""

from __future__ import annotations

import logging
import sys
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from fastapi import FastAPI, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse, Response
from jinja2 import Environment, FileSystemLoader
from sqlalchemy.orm import Session

# Ensure project root is on sys.path when running directly.
from paths import PROJECT_ROOT

if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from config import get_settings, reload_settings

from database.db import get_session, init_db
from database.models import Activity, DailySummary, Memory, ReminderEvent, PeriodicReport
from llm.agnes import AgnesProvider
from scheduler import TaskScheduler
from services.categorizer import Categorizer
from services.email import EmailService
from services.email_inbox import EmailInboxListener
from services.markdown_exporter import MarkdownExporter
from services.memory_extractor import MemoryExtractor
from services.record_service import RecordService
from services.summarizer import Summarizer
from services.weekly_monthly_report import PeriodType, WeeklyMonthlyReportService

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger("life_agent")

_scheduler: TaskScheduler | None = None
_llm: AgnesProvider | None = None

_jinja_env = Environment(
    loader=FileSystemLoader(
        str(Path(__file__).resolve().parent / "templates"),
        encoding="utf-8",
    ),
    autoescape=True,
)


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Startup and shutdown hooks."""
    global _scheduler, _llm
    init_db()
    logger.info("Database initialised")
    _llm = AgnesProvider() if get_settings().llm_ready else None
    _scheduler = TaskScheduler()
    _scheduler.start()
    logger.info("Scheduler started")
    yield
    if _scheduler:
        _scheduler.shutdown()
    if _llm:
        _llm.close()
    logger.info("Shutting down")


app = FastAPI(title="Life Agent", version="0.1.0", lifespan=lifespan)


def _render(template_name: str, context: dict[str, Any]) -> str:
    """Render a Jinja2 template to HTML string."""
    tpl = _jinja_env.get_template(template_name)
    return tpl.render(**context)


# ---------------------------------------------------------------------------
# Background jobs
# ---------------------------------------------------------------------------

def _job_reminder() -> None:
    """Check-in reminder job.

    Calculates exact reminder times from start_hour + interval.
    Fires once per scheduled slot, ignoring subsequent calls in the same minute.
    """
    

    settings = get_settings()
    start_hour = settings.reminder_start_hour
    end_hour = settings.reminder_end_hour
    interval_min = settings.check_interval_minutes
    offset_hours = settings.timezone_offset

    now_utc = datetime.now(timezone.utc)
    now_local = now_utc.astimezone(timezone(timedelta(hours=offset_hours)))
    current_min = now_local.hour * 60 + now_local.minute

    # Calculate all reminder times for today
    start_min = start_hour * 60
    end_min = end_hour * 60

    if start_hour <= end_hour:
        # Normal case: e.g. 8 to 22
        reminders_today = []
        t = start_min
        while t < end_min:
            reminders_today.append(t)
            t += interval_min
    else:
        # Wraparound case: e.g. 22 to 6
        reminders_today = []
        t = start_min
        while t < 1440:
            reminders_today.append(t)
            t += interval_min
        t = 0
        while t < end_min:
            reminders_today.append(t)
            t += interval_min

    # Find the first reminder slot that matches current minute
    target_slot = None
    for rmin in reminders_today:
        if rmin == current_min:
            target_slot = rmin
            break

    if target_slot is None:
        return  # Not a reminder time right now

    # Prevent duplicate fires in the same minute
    if getattr(_job_reminder, "_last_slot", None) == target_slot:
        return
    _job_reminder._last_slot = target_slot

    _log_reminder_event("sent", None)

    if settings.email_reminder_enabled and settings.email_ready:
        email_svc = EmailService()
        email_content = EmailService.build_reminder_content(web_url="http://localhost:8000")
        email_svc.send_reminder(email_content)
    else:
        logger.info("Reminder fired (email not enabled or not configured)")


def _log_reminder_event(status: str, error_msg: str | None = None) -> None:
    session = get_session()
    try:
        event = ReminderEvent(status=status, error_message=error_msg)
        if status == "sent":
            event.sent_at = datetime.now(timezone.utc)
        session.add(event)
        session.commit()
    except Exception:
        logger.exception("Failed to log reminder event")
        session.rollback()
    finally:
        session.close()


def _job_daily_summary() -> None:
    """Midnight daily summary generation."""
    session = get_session()
    try:
        now_local = datetime.now(timezone.utc).astimezone(timezone(timedelta(hours=get_settings().timezone_offset)))
        yesterday = (now_local - timedelta(days=1)).strftime("%Y-%m-%d")
        activities = (
            session.query(Activity)
            .filter(Activity.day_key == yesterday)
            .order_by(Activity.created_at)
            .all()
        )
        tz = timezone(timedelta(hours=get_settings().timezone_offset))
        acts_dicts = []
        for a in activities:
            local_ts = a.created_at.astimezone(tz) if a.created_at.tzinfo else a.created_at.replace(tzinfo=timezone.utc).astimezone(tz)
            acts_dicts.append({
                "created_at": local_ts,
                "source": a.source,
                "category": a.category,
                "content": a.response,
            })
        summary_md = ""
        analyst_md = ""
        if _llm and acts_dicts:
            summarizer = Summarizer(_llm)
            summary_md = summarizer.generate_daily_summary(yesterday, acts_dicts)
            analyst_md = summarizer.generate_analyst_summaries(yesterday, acts_dicts)
        existing = session.query(DailySummary).filter_by(day_key=yesterday).first()
        if existing:
            existing.summary_markdown = summary_md
            existing.analyst_markdown = analyst_md
            existing.updated_at = datetime.now(timezone.utc)
        else:
            session.add(DailySummary(
                day_key=yesterday,
                summary_markdown = summary_md,
                analyst_markdown=analyst_md,
            ))
        session.commit()
        exporter = MarkdownExporter(get_settings().daily_notes_dir)
        exporter.export_daily(yesterday, acts_dicts, summary_md)
        logger.info("Daily summary generated for %s", yesterday)
    except Exception:
        logger.exception("Daily summary job failed")
        session.rollback()
    finally:
        session.close()


def _job_memory_extraction() -> None:
    """Weekly memory extraction."""
    session = get_session()
    try:
        if not _llm:
            logger.info("No LLM available for memory extraction")
            return
        activities = (
            session.query(Activity)
            .order_by(Activity.created_at.desc())
            .limit(50)
            .all()
        )
        acts_dicts = [
            {"created_at": a.created_at, "category": a.category, "content": a.response}
            for a in activities
        ]
        extractor = MemoryExtractor(_llm)
        memories = extractor.extract(acts_dicts, limit=20)
        for mem_data in memories:
            mem = Memory(
                content=mem_data["content"],
                importance_score=mem_data.get("importance_score", 0.5),
                tags=mem_data.get("tags", ""),
            )
            session.add(mem)
        session.commit()
        logger.info("Extracted %d memories", len(memories))
    except Exception:
        logger.exception("Memory extraction job failed")
        session.rollback()
    finally:
        session.close()


def _job_email_poll() -> None:
    """Poll email inbox for new replies."""
    listener = EmailInboxListener()
    listener.poll()


def _job_weekly_report() -> None:
    """Auto-generate weekly report every Monday at 23:55."""
    session = get_session()
    try:
        if not _llm:
            logger.info("No LLM available for weekly report")
            return

        now_local = datetime.now(timezone.utc).astimezone(
            timezone(timedelta(hours=get_settings().timezone_offset))
        )

        svc = WeeklyMonthlyReportService(_llm)

        # Calculate last week (Monday to Sunday)
        # If today is Monday, we want last week (7 days ago to 1 day ago from this Monday)
        days_since_monday = now_local.weekday()  # 0=Monday
        if days_since_monday == 0:
            # Today is Monday, generate report for last week
            last_sunday = now_local - timedelta(days=1)
            last_monday = last_sunday - timedelta(days=6)
        else:
            # Not Monday yet this week, skip (should only run on Mondays)
            logger.info("Not Monday yet, skipping weekly report")
            return

        sd = last_monday.strftime("%Y-%m-%d")
        ed = last_sunday.strftime("%Y-%m-%d")
        period_key = svc.generate_period_key(PeriodType.WEEKLY, sd, ed)

        # Check if manual report already exists for this period
        if svc.should_skip_auto(PeriodType.WEEKLY, sd, ed, session):
            logger.info("Skipping auto weekly report for %s (manual exists)", period_key)
            return

        activities = (
            session.query(Activity)
            .filter(Activity.source.in_(["web", "email"]))
            .filter(Activity.day_key >= sd)
            .filter(Activity.day_key <= ed)
            .order_by(Activity.created_at)
            .all()
        )

        acts_dicts = []
        for a in activities:
            acts_dicts.append({
                "created_at": a.created_at,
                "category": a.category,
                "content": a.response,
            })

        report_md = svc.generate_period_report(
            PeriodType.WEEKLY, acts_dicts, sd, ed, source="auto", session=session
        )
        logger.info("Auto weekly report generated for %s (%d activities)", period_key, len(acts_dicts))
    except Exception:
        logger.exception("Weekly report job failed")
        session.rollback()
    finally:
        session.close()


def _job_monthly_report() -> None:
    """Auto-generate monthly report on the 1st of each month at 23:55."""
    session = get_session()
    try:
        if not _llm:
            logger.info("No LLM available for monthly report")
            return

        now_local = datetime.now(timezone.utc).astimezone(
            timezone(timedelta(hours=get_settings().timezone_offset))
        )

        # Only run on the 1st of each month
        if now_local.day != 1:
            logger.info("Not the 1st of the month, skipping monthly report")
            return

        svc = WeeklyMonthlyReportService(_llm)

        # Calculate last month
        if now_local.month == 1:
            last_month_year = now_local.year - 1
            last_month_num = 12
        else:
            last_month_year = now_local.year
            last_month_num = now_local.month - 1

        sd = f"{last_month_year}-{last_month_num:02d}-01"
        # Last day of last month
        if last_month_num == 12:
            next_month_start = f"{last_month_year + 1}-01-01"
        else:
            next_month_start = f"{last_month_year}-{last_month_num + 1:02d}-01"
        
        ed_dt = datetime.strptime(next_month_start, "%Y-%m-%d") - timedelta(days=1)
        ed = ed_dt.strftime("%Y-%m-%d")

        period_key = svc.generate_period_key(PeriodType.MONTHLY, sd, ed)

        # Check if manual report already exists for this period
        if svc.should_skip_auto(PeriodType.MONTHLY, sd, ed, session):
            logger.info("Skipping auto monthly report for %s (manual exists)", period_key)
            return

        # Gather activities
        activities = (
            session.query(Activity)
            .filter(Activity.source.in_(["web", "email"]))
            .filter(Activity.day_key >= sd)
            .filter(Activity.day_key <= ed)
            .order_by(Activity.created_at)
            .all()
        )

        acts_dicts = []
        for a in activities:
            acts_dicts.append({
                "created_at": a.created_at,
                "category": a.category,
                "content": a.response,
                "day_key": a.day_key,
            })

        report_md = svc.generate_period_report(
            PeriodType.MONTHLY, acts_dicts, sd, ed, source="auto", session=session
        )
        logger.info("Auto monthly report generated for %s (%d activities)", period_key, len(acts_dicts))
    except Exception:
        logger.exception("Monthly report job failed")
        session.rollback()
    finally:
        session.close()


# ---------------------------------------------------------------------------
# Routes
# ---------------------------------------------------------------------------

def _utc_to_local(dt):
    """Convert UTC datetime to user's local time for display.

    Handles both timezone-aware and naive datetimes (naive ones
    are assumed to be UTC, as stored in SQLite).
    """
    if dt is None:
        return None
    offset = get_settings().timezone_offset
    if dt.tzinfo is None:
        # Naive datetime from SQLite — assume it's UTC
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone(timedelta(hours=offset)))


@app.get("/", response_class=HTMLResponse)
async def index(request: Request) -> HTMLResponse:
    """Home page."""
    settings = get_settings()
    session = get_session()
    try:
        today = datetime.now(timezone.utc).astimezone(
            timezone(timedelta(hours=get_settings().timezone_offset))
        ).strftime("%Y-%m-%d")
        activities = (
            session.query(Activity)
            .filter(Activity.day_key == today)
            .filter(Activity.source.in_(["web", "email"]))
            .order_by(Activity.created_at.desc())
            .limit(50)
            .all()
        )
        summary = session.query(DailySummary).filter_by(day_key=today).first()
        reminders = (
            session.query(ReminderEvent)
            .order_by(ReminderEvent.scheduled_at.desc())
            .limit(5)
            .all()
        )
        # Convert UTC to local time for display
        for act in activities:
            act.created_at = _utc_to_local(act.created_at)
        if summary:
            summary.created_at = _utc_to_local(summary.created_at)
            summary.updated_at = _utc_to_local(summary.updated_at)
        for r in reminders:
            r.scheduled_at = _utc_to_local(r.scheduled_at)

        html = _render("index.html", {
            "activities": activities,
            "summary": summary,
            "reminders": reminders,
            "llm_ready": settings.llm_ready,
            "email_ready": settings.email_ready,
            "today": today,
            "reminder_start": settings.reminder_start_hour,
            "reminder_end": settings.reminder_end_hour,
            "email_reminder_enabled": settings.email_reminder_enabled,
            "reminder_active": settings.reminder_active,
            "check_interval_minutes": settings.check_interval_minutes,
        })
        return HTMLResponse(content=html, headers={"Cache-Control": "no-store, no-cache"})
    finally:
        session.close()


@app.post("/record")
async def create_record(
    request: Request,
    response: str = Form(...),
    source: str = Form(default="web"),
) -> RedirectResponse:
    """Accept a new activity record."""
    session = get_session()
    try:
        categorizer = Categorizer(llm=_llm) if get_settings().llm_ready else Categorizer(llm=None)
        record_svc = RecordService(categorizer=categorizer)
        record_svc.create_record(session, response, source=source)
    except Exception:
        session.rollback()
        raise HTTPException(status_code=500, detail="Failed to save record")
    finally:
        session.close()
    resp = RedirectResponse(url="/", status_code=303)
    resp.headers["Cache-Control"] = "no-store, no-cache"
    return resp


@app.get("/history", response_class=HTMLResponse)
async def history(request: Request, day: str | None = None) -> HTMLResponse:
    """Show historical activities."""
    session = get_session()
    try:
        if day:
            activities = (
                session.query(Activity)
                .filter(Activity.day_key == day)
                .filter(Activity.source.in_(["web", "email"]))
                .order_by(Activity.created_at)
                .all()
            )
            summaries = (
                session.query(DailySummary)
                .filter(DailySummary.day_key == day)
                .all()
            )
        else:
            activities = (
                session.query(Activity)
                .filter(Activity.source.in_(["web", "email"]))
                .order_by(Activity.created_at.desc())
                .limit(100)
                .all()
            )
            summaries = []
        # Convert UTC to local time for display
        for act in activities:
            act.created_at = _utc_to_local(act.created_at)
        for s in summaries:
            s.created_at = _utc_to_local(s.created_at)
            s.updated_at = _utc_to_local(s.updated_at)

        html = _render("history.html", {
            "activities": activities,
            "summaries": summaries,
            "selected_day": day or datetime.now(timezone.utc).astimezone(
                timezone(timedelta(hours=get_settings().timezone_offset))
            ).strftime("%Y-%m-%d"),
            "check_interval_minutes": get_settings().check_interval_minutes,
        })
        return HTMLResponse(content=html, headers={"Cache-Control": "no-store, no-cache"})
    finally:
        session.close()


@app.get("/api/activities")
def list_activities(day: str | None = None, limit: int = 50) -> list[dict[str, Any]]:
    """JSON API for activities."""
    session = get_session()
    try:
        q = session.query(Activity)
        if day:
            q = q.filter(Activity.day_key == day)
        qs = q.order_by(Activity.created_at.desc()).limit(limit).all()
        return [
            {
                "id": a.id, "message": a.message, "response": a.response,
                "source": a.source, "category": a.category,
                "day_key": a.day_key, "created_at": a.created_at.isoformat(),
            }
            for a in qs
        ]
    finally:
        session.close()


@app.get("/api/status")
def api_status() -> dict[str, Any]:
    """System status."""
    settings = get_settings()
    return {
        "running": True,
        "llm_ready": settings.llm_ready,
        "email_ready": settings.email_ready,
        "email_reminder_enabled": settings.email_reminder_enabled,
        "check_interval_seconds": settings.check_interval_seconds,
        "reminder_start_hour": settings.reminder_start_hour,
        "reminder_end_hour": settings.reminder_end_hour,
        "reminder_active": settings.reminder_active,
    }


@app.post("/api/settings")
async def update_settings(request: Request) -> JSONResponse:
    """Update settings via API."""
    try:
        body = await request.json()
    except Exception:
        return JSONResponse(
            status_code=400,
            content={"success": False, "detail": "请求体必须是有效的 JSON 格式。"},
        )

    if not isinstance(body, dict):
        return JSONResponse(
            status_code=400,
            content={"success": False, "detail": "请求体必须是 JSON 对象。"},
        )
    data: dict[str, Any] = body
    settings = get_settings()
    errors: list[str] = []

    if "email_reminder_enabled" in data:
        val = data["email_reminder_enabled"]
        settings.email_reminder_enabled = bool(val)
        _write_setting("EMAIL_REMINDER_ENABLED", str(bool(val)).lower())

    if "reminder_start_hour" in data:
        val = data["reminder_start_hour"]
        if isinstance(val, int) and 0 <= val <= 23:
            settings.reminder_start_hour = val
            _write_setting("REMINDER_START_HOUR", str(val))
            if _scheduler:
                _scheduler.restart()
        else:
            errors.append("reminder_start_hour must be 0-23")

    if "reminder_end_hour" in data:
        val = data["reminder_end_hour"]
        if isinstance(val, int) and 0 <= val <= 23:
            settings.reminder_end_hour = val
            _write_setting("REMINDER_END_HOUR", str(val))
            if _scheduler:
                _scheduler.restart()
        else:
            errors.append("reminder_end_hour must be 0-23")

    if "timezone_offset" in data:
        val = data["timezone_offset"]
        if isinstance(val, int) and -12 <= val <= 14:
            settings.timezone_offset = val
            _write_setting("TIMEZONE_OFFSET", str(val))
        else:
            errors.append("timezone_offset must be -12 to 14")

    if "check_interval_minutes" in data:
        val = data["check_interval_minutes"]
        if isinstance(val, int) and 10 <= val <= 1440:
            settings.check_interval_seconds = val * 60
            _write_setting("CHECK_INTERVAL_SECONDS", str(val * 60))
            # Reload settings and restart scheduler with new interval
            reload_settings()
            if _scheduler:
                _scheduler.restart()
        else:
            errors.append("check_interval_minutes must be 10-1440")

    if data.get("end_today"):
        _write_setting("REMINDER_ACTIVE", "false")
        logger.info("Reminders disabled by user")

    if data.get("restart"):
        _write_setting("REMINDER_ACTIVE", "true")
        logger.info("Reminders re-enabled by user")

    if errors:
        return JSONResponse(status_code=400, content={"success": False, "errors": errors})
    return JSONResponse(content={"success": True})


def _write_setting(key: str, value: str) -> None:
    """Write a setting to the .env file."""
    env_path = Path(__file__).resolve().parent.parent / ".env"
    if not env_path.exists():
        return
    lines = env_path.read_text(encoding="utf-8").splitlines()
    new_lines = []
    found = False
    for line in lines:
        stripped = line.strip()
        if stripped.startswith(key + "="):
            new_lines.append(f"{key}={value}")
            found = True
        else:
            new_lines.append(line)
    if not found:
        new_lines.append(f"{key}={value}")
    env_path.write_text("\n".join(new_lines), encoding="utf-8")


@app.post("/api/test-email")
def test_email() -> JSONResponse:
    """Manually send a test reminder email."""
    settings = get_settings()
    if not settings.email_ready:
        return JSONResponse(status_code=400, content={
            "success": False,
            "detail": "SMTP 未配置。请先在 .env 文件中填写 SMTP 信息。",
        })
    try:
        email_svc = EmailService()
        content = EmailService.build_reminder_content(web_url="http://localhost:8000")
        sent = email_svc.send_reminder(content)
        if sent:
            return JSONResponse(content={
                "success": True,
                "detail": "✅ 测试邮件已发送到 " + settings.email_to,
            })
        else:
            return JSONResponse(status_code=500, content={
                "success": False,
                "detail": "❌ 邮件发送失败，请检查日志。",
            })
    except Exception as exc:
        logger.exception("Test email failed")
        return JSONResponse(status_code=500, content={
            "success": False,
            "detail": str(exc),
        })


@app.post("/api/poll-email")
def poll_email() -> JSONResponse:
    """Manually trigger email inbox poll."""
    try:
        listener = EmailInboxListener()
        count = listener.poll()
        return JSONResponse(content={
            "success": True,
            "detail": f"✅ 检查完成，处理了 {count} 封新邮件。",
        })
    except Exception as exc:
        logger.exception("Email poll failed")
        return JSONResponse(status_code=500, content={
            "success": False,
            "detail": "❌ 检查失败: " + str(exc),
        })


@app.post("/api/regenerate-analyst/{day_key}")
def regenerate_analyst(day_key: str) -> JSONResponse:
    """Manually trigger analyst summary generation for a specific day."""
    session = get_session()
    try:
        if not _llm:
            return JSONResponse(
                status_code=500,
                content={"success": False, "detail": "❌ LLM 未配置，无法生成分析师报告。"},
            )

        activities = (
            session.query(Activity)
            .filter(Activity.day_key == day_key)
            .order_by(Activity.created_at)
            .all()
        )
        if not activities:
            return JSONResponse(
                status_code=404,
                content={"success": False, "detail": f"❌ 没有找到 {day_key} 的活动记录。"},
            )

        tz = timezone(timedelta(hours=get_settings().timezone_offset))
        acts_dicts = []
        for a in activities:
            local_ts = a.created_at.astimezone(tz) if a.created_at.tzinfo else a.created_at.replace(tzinfo=timezone.utc).astimezone(tz)
            acts_dicts.append({
                "created_at": local_ts,
                "source": a.source,
                "category": a.category,
                "content": a.response,
            })

        summarizer = Summarizer(_llm)
        analyst_md = summarizer.generate_analyst_summaries(day_key, acts_dicts)

        existing = session.query(DailySummary).filter_by(day_key=day_key).first()
        if existing:
            existing.analyst_markdown = analyst_md
            existing.updated_at = datetime.now(timezone.utc)
        else:
            summary_md = summarizer.generate_daily_summary(day_key, acts_dicts)
            session.add(DailySummary(
                day_key=day_key,
                summary_markdown=summary_md,
                analyst_markdown=analyst_md,
            ))

        session.commit()
        return JSONResponse(content={
            "success": True,
            "detail": f"✅ {day_key} 的分析师报告已重新生成。",
        })
    except Exception as exc:
        logger.exception("Regenerate analyst failed")
        session.rollback()
        return JSONResponse(
            status_code=500,
            content={"success": False, "detail": f"❌ 生成失败: {str(exc)}"},
        )
    finally:
        session.close()


@app.get("/api/summaries")
def list_summaries(day: str | None = None, limit: int = 30) -> list[dict[str, Any]]:
    """JSON API for daily summaries including analyst content."""
    session = get_session()
    try:
        q = session.query(DailySummary)
        if day:
            q = q.filter(DailySummary.day_key == day)
        qs = q.order_by(DailySummary.day_key.desc()).limit(limit).all()
        return [
            {
                "id": s.id,
                "day_key": s.day_key,
                "summary_markdown": s.summary_markdown,
                "analyst_markdown": s.analyst_markdown,
                "created_at": s.created_at.isoformat(),
                "updated_at": s.updated_at.isoformat(),
            }
            for s in qs
        ]
    finally:
        session.close()


# ---------------------------------------------------------------------------
# Weekly / Monthly Reports
# ---------------------------------------------------------------------------

@app.get("/weekly-monthly", response_class=HTMLResponse)
async def weekly_monthly_page(request: Request) -> HTMLResponse:
    """Weekly / Monthly report page."""
    html = _render("weekly_monthly.html", {})
    return HTMLResponse(content=html, headers={"Cache-Control": "no-store, no-cache"})


@app.post("/api/weekly-monthly/generate")
async def generate_weekly_monthly_report(req: Request) -> JSONResponse:
    """Generate a weekly or monthly report via LLM."""
    try:
        body = await req.json()
    except Exception:
        return JSONResponse(
            status_code=400,
            content={"success": False, "detail": "请求体必须是有效的 JSON 格式。"},
        )

    pt_str = body.get("period_type", "weekly")
    sd = body.get("start_date")
    ed = body.get("end_date")

    if not sd or not ed:
        return JSONResponse(
            status_code=400,
            content={"success": False, "detail": "需要提供 start_date 和 end_date。"},
        )

    session = get_session()
    try:
        if not _llm:
            return JSONResponse(
                status_code=500,
                content={"success": False, "detail": "❌ LLM 未配置，无法生成报告。"},
            )

        activities = (
            session.query(Activity)
            .filter(Activity.source.in_(["web", "email"]))
            .filter(Activity.day_key >= sd)
            .filter(Activity.day_key <= ed)
            .order_by(Activity.created_at)
            .all()
        )

        acts_dicts = []
        for a in activities:
            acts_dicts.append({
                "created_at": a.created_at,
                "category": a.category,
                "content": a.response,
                "day_key": a.day_key,
            })

        period = PeriodType.WEEKLY if pt_str == "weekly" else PeriodType.MONTHLY
        svc = WeeklyMonthlyReportService(_llm)
        report_md = svc.generate_period_report(
            period, sd, ed, source="manual", session=session
        )

        return JSONResponse(content={
            "success": True,
            "report_markdown": report_md,
            "activity_count": len(activities),
        })
    except Exception as exc:
        logger.exception("Weekly/monthly report generation failed")
        return JSONResponse(
            status_code=500,
            content={"success": False, "detail": f"❌ 生成失败: {str(exc)}"},
        )
    finally:
        session.close()


@app.get("/api/weekly-monthly/history")
def list_weekly_monthly_history(req: Request) -> JSONResponse:
    """List all saved weekly/monthly reports."""
    try:
        period_type = req.query_params.get("type", None)
        pt = PeriodType.WEEKLY if period_type == "weekly" else (
            PeriodType.MONTHLY if period_type == "monthly" else None
        )

        session = get_session()
        try:
            svc = WeeklyMonthlyReportService(llm=None)
            reports = svc.get_all_reports(period_type=pt, session=session)
            return JSONResponse(content={"success": True, "reports": reports})
        finally:
            session.close()
    except Exception as exc:
        logger.exception("Failed to list periodic reports")
        return JSONResponse(
            status_code=500,
            content={"success": False, "detail": str(exc)},
        )


@app.get("/api/weekly-monthly/report/{period_key}")
def get_saved_report(period_key: str, req: Request) -> JSONResponse:
    """Retrieve a previously generated report by period key."""
    try:
        period_type_str = req.query_params.get("type", "weekly")
        pt = PeriodType.WEEKLY if period_type_str == "weekly" else PeriodType.MONTHLY

        session = get_session()
        try:
            svc = WeeklyMonthlyReportService(llm=None)
            # Find the report in DB
            report_record = (
                session.query(PeriodicReport)
                .filter_by(period_key=period_key)
                .first()
            )
            if not report_record or not report_record.report_markdown:
                return JSONResponse(
                    status_code=404,
                    content={"success": False, "detail": "未找到该报告。"},
                )
            return JSONResponse(content={
                "success": True,
                "report_markdown": report_record.report_markdown,
                "period_type": report_record.period_type,
                "start_date": report_record.start_date,
                "end_date": report_record.end_date,
            })
        finally:
            session.close()
    except Exception as exc:
        logger.exception("Failed to get saved report")
        return JSONResponse(
            status_code=500,
            content={"success": False, "detail": str(exc)},
        )
