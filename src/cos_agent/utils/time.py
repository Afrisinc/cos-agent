"""Time helpers, always timezone-aware."""

from __future__ import annotations

from datetime import UTC, date, datetime
from zoneinfo import ZoneInfo


def utcnow() -> datetime:
    return datetime.now(UTC)


def local_now(tz: str) -> datetime:
    return datetime.now(ZoneInfo(tz))


def local_today(tz: str) -> date:
    return local_now(tz).date()


def human_datetime(tz: str) -> str:
    """e.g. 'Thursday 10 December 2026, 07:00 (Africa/Kigali)'."""
    now = local_now(tz)
    return f"{now:%A %d %B %Y, %H:%M} ({tz})"
