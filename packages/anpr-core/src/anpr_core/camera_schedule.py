"""A camera's daily timetable: which settings version should be on the camera from which moment.

Each row names a moment of the day (a clock time, or sunrise or sunset with an offset) and a
version. The row in effect now is the latest one whose moment has passed today, or yesterday's last
row before the first moment. A row is a slot only once a day, so the gate acts when the slot
changes, and a version saved by hand between two moments is not undone by the schedule.
"""

from __future__ import annotations

import re
from datetime import date, datetime, timedelta
from typing import Literal

from anpr_core.site import Site, sun_times
from pydantic import BaseModel, ConfigDict, Field, model_validator

MAX_ROWS = 12
MAX_OFFSET = 180
CLOCK = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")


class ScheduleRow(BaseModel):
    model_config = ConfigDict(extra="forbid")

    at: Literal["clock", "sunrise", "sunset"]
    time: str | None = None  # HH:MM, only for a clock row
    offset_minutes: int = Field(default=0, ge=-MAX_OFFSET, le=MAX_OFFSET)  # sun rows only
    version: int = Field(ge=0)

    @model_validator(mode="after")
    def _shape(self) -> ScheduleRow:
        if self.at == "clock":
            if self.time is None or not CLOCK.match(self.time):
                raise ValueError("a clock row needs a time like 06:30")
            if self.offset_minutes != 0:
                raise ValueError("an offset is only for sunrise and sunset")
        elif self.time is not None:
            raise ValueError("a sunrise or sunset row has no clock time")
        return self


class CameraSchedule(BaseModel):
    model_config = ConfigDict(extra="forbid")

    paused: bool = False
    rows: list[ScheduleRow] = Field(default_factory=list, max_length=MAX_ROWS)


class Slot(BaseModel):
    id: str  # the day and the row, so it changes exactly when a new row takes over
    version: int


def row_time(row: ScheduleRow, site: Site, day: date) -> datetime | None:
    """When a row happens on a local day; None when the sun gives no time or there is no place."""
    zone = site.zone
    if row.at == "clock":
        assert row.time is not None
        hour, minute = int(row.time[:2]), int(row.time[3:])
        return datetime(day.year, day.month, day.day, hour, minute, tzinfo=zone)
    rise, sets = sun_times(site, day)
    base = rise if row.at == "sunrise" else sets
    return None if base is None else base + timedelta(minutes=row.offset_minutes)


def has_place(site: Site | None) -> bool:
    return site is not None and site.latitude is not None and site.longitude is not None


def missing_place(schedule: CameraSchedule, site: Site | None) -> bool:
    """Sun rows cannot be placed without a latitude and longitude."""
    return any(r.at != "clock" for r in schedule.rows) and not has_place(site)


def in_effect(schedule: CameraSchedule, site: Site, now: datetime) -> Slot | None:
    """The row that should be on the camera at `now`, or None when nothing can be worked out."""
    local = now.astimezone(site.zone)
    best: tuple[datetime, str, int] | None = None
    for day in (local.date() - timedelta(days=1), local.date()):
        for index, row in enumerate(schedule.rows):
            when = row_time(row, site, day)
            if when is None or when > local:
                continue
            if best is None or when >= best[0]:
                best = (when, f"{day.isoformat()}#{index}", row.version)
    return None if best is None else Slot(id=best[1], version=best[2])
