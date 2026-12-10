"""Counting captures by day, week or month. Pure: the same events always give the same numbers."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable
from datetime import date, timedelta
from typing import Literal

from anpr_core.capture_filter import BackendGroup, backend_group
from anpr_core.edge import EdgeDecision, EdgeEvent, parse_time
from anpr_core.oman import oman_date
from pydantic import BaseModel


class VehicleCounts(BaseModel):
    """What happened to the vehicles seen.

    `read` splits into the five backend answers, so confirmed + not_found + rejected + error +
    unasked is always `read`. `seen` is `read` plus the vehicles the device saw but did not read.
    """

    seen: int = 0
    read: int = 0
    confirmed: int = 0  # the backend knew the plate
    not_found: int = 0  # the backend answered and knew no such vehicle
    rejected: int = 0  # the backend refused the request
    error: int = 0  # no usable answer
    unasked: int = 0  # not asked, or no result was reported
    held: int = 0  # a plate was found but the read was not sure enough to use
    no_plate: int = 0  # a vehicle front, no plate on it


_BACKEND_FIELD = {
    BackendGroup.FOUND: "confirmed",
    BackendGroup.NOT_FOUND: "not_found",
    BackendGroup.REJECTED: "rejected",
    BackendGroup.ERROR: "error",
    BackendGroup.SKIPPED: "unasked",
    BackendGroup.NONE: "unasked",
}


def count(events: Iterable[EdgeEvent]) -> VehicleCounts:
    tally: dict[str, int] = defaultdict(int)
    for event in events:
        tally["seen"] += 1
        if event.decision is EdgeDecision.READ:
            tally["read"] += 1
            tally[_BACKEND_FIELD[backend_group(event)]] += 1
        else:
            tally[event.decision.value] += 1
    return VehicleCounts(**tally)


Grain = Literal["day", "week", "month"]
MAX_DAILY_SPAN = 90  # days from the first day to the last, so 91 bars at most
MAX_WEEKLY_SPAN = 730


def grain_for(first: date, last: date) -> Grain:
    """Days up to about three months, then weeks up to two years, then months."""
    span = (last - first).days
    if span <= MAX_DAILY_SPAN:
        return "day"
    return "week" if span <= MAX_WEEKLY_SPAN else "month"


def bucket_start(day: date, grain: Grain) -> date:
    """The first day of the day, the Monday-first week or the month that holds `day`."""
    if grain == "week":
        return day - timedelta(days=day.weekday())
    return day.replace(day=1) if grain == "month" else day


def bucket_end(start: date, grain: Grain) -> date:
    if grain == "week":
        return start + timedelta(days=6)
    if grain == "month":
        return (start.replace(day=28) + timedelta(days=4)).replace(day=1) - timedelta(days=1)
    return start


def by_bucket(events: Iterable[EdgeEvent], grain: Grain) -> dict[date, VehicleCounts]:
    """The counts of each bucket that has any capture, keyed by its first Oman day."""
    found: dict[date, list[EdgeEvent]] = defaultdict(list)
    for event in events:
        found[bucket_start(oman_date(parse_time(event.captured_at)), grain)].append(event)
    return {start: count(group) for start, group in found.items()}


def by_day(events: Iterable[EdgeEvent]) -> dict[date, VehicleCounts]:
    """The counts of each Oman day that has any capture. Days without one are not in the result."""
    return by_bucket(events, "day")


def spans(first: date, last: date, grain: Grain) -> list[tuple[date, date]]:
    """Every bucket from `first` to `last` as (start, end), days included, clipped to the range."""
    out: list[tuple[date, date]] = []
    start = bucket_start(first, grain)
    while start <= last:
        end = bucket_end(start, grain)
        out.append((max(start, first), min(end, last)))
        start = end + timedelta(days=1)
    return out
