"""Centralised filesystem path constants.

All services should import from this module rather than computing paths
relative to ``__file__`` — this avoids breakage when the working directory
changes (e.g. running tests, cron jobs, or ``python -m``).
"""

from __future__ import annotations

from pathlib import Path

# Project root is the parent of src/
PROJECT_ROOT: Path = Path(__file__).resolve().parent.parent

# Data directories
DATA_DIR: Path = PROJECT_ROOT / "data"
DAILY_NOTES_DIR: Path = DATA_DIR / "daily_notes"
DAILY_REPORTS_DIR: Path = DATA_DIR / "daily_reports"
WEEKLY_REPORTS_DIR: Path = DATA_DIR / "weekly_reports"
MONTHLY_REPORTS_DIR: Path = DATA_DIR / "monthly_reports"

# Ensure all dirs exist
for _d in (DATA_DIR, DAILY_NOTES_DIR, DAILY_REPORTS_DIR, WEEKLY_REPORTS_DIR, MONTHLY_REPORTS_DIR):
    _d.mkdir(parents=True, exist_ok=True)
