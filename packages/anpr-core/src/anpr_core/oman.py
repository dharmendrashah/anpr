"""Oman calendar days. Every gate counts its days in Oman time, UTC+4, all year."""

from __future__ import annotations

from datetime import date, datetime, time, timedelta, timezone

OMAN = timezone(timedelta(hours=4))
ZONE_NAME = "Asia/Muscat"


def oman_date(moment: datetime) -> date:
    """The Oman calendar day a moment falls on."""
    return moment.astimezone(OMAN).date()


def oman_midnight(day: date) -> datetime:
    """The start of an Oman day, as a moment in UTC."""
    return datetime.combine(day, time(), tzinfo=OMAN).astimezone(timezone.utc)
