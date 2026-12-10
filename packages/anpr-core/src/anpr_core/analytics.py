"""Counting captures by day. Pure: the same events always give the same numbers."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable
from datetime import date, timedelta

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


def by_day(events: Iterable[EdgeEvent]) -> dict[date, VehicleCounts]:
    """The counts of each Oman day that has any capture. Days without one are not in the result."""
    days: dict[date, list[EdgeEvent]] = defaultdict(list)
    for event in events:
        days[oman_date(parse_time(event.captured_at))].append(event)
    return {day: count(found) for day, found in days.items()}


def each_day(first: date, last: date) -> list[date]:
    return [first + timedelta(days=n) for n in range((last - first).days + 1)]
