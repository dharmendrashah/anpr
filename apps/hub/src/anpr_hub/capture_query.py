"""Turns the query string of a captures request into the filter `anpr_core` applies."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone

from anpr_core.capture_filter import BackendGroup, FilterSpec, View
from anpr_core.edge import EdgeDecision
from anpr_core.oman import oman_date, oman_midnight
from anpr_hub.http import HttpError

DEFAULT_HOURS = 24
NOT_READ = "not_read"  # held plus no plate: the capture was seen but no plate was read
BACKEND_VALUES = (*(g.value for g in BackendGroup), "problem", "unasked")
BACKEND_SETS: dict[str, frozenset[BackendGroup]] = {
    **{g.value: frozenset({g}) for g in BackendGroup},
    "problem": frozenset({BackendGroup.REJECTED, BackendGroup.ERROR}),
    "unasked": frozenset({BackendGroup.SKIPPED, BackendGroup.NONE}),
}


def _decision(raw: str) -> frozenset[EdgeDecision]:
    if raw == NOT_READ:
        return frozenset({EdgeDecision.HELD, EdgeDecision.NO_PLATE})
    try:
        return frozenset({EdgeDecision(raw)})
    except ValueError as error:
        raise HttpError(422, f"unknown decision {raw!r}") from error


def _backend(raw: str) -> frozenset[BackendGroup]:
    if raw not in BACKEND_SETS:
        raise HttpError(422, f"backend must be one of {sorted(BACKEND_VALUES)}")
    return BACKEND_SETS[raw]


def _version(raw: str) -> frozenset[int | None]:
    if raw == "none":
        return frozenset({None})
    try:
        return frozenset({int(raw)})
    except ValueError as error:
        raise HttpError(422, "version must be a whole number or none") from error


def _release(raw: str) -> frozenset[str]:
    return frozenset({"" if raw == "none" else raw})


def _day(raw: str, name: str) -> date:
    try:
        return date.fromisoformat(raw)
    except ValueError as error:
        raise HttpError(422, f"{name} must be a date like 2026-12-10") from error


def _view(raw: str) -> View:
    try:
        return View(raw)
    except ValueError as error:
        raise HttpError(422, f"view must be one of {sorted(v.value for v in View)}") from error


def window(
    query: Mapping[str, str], now: datetime, max_days: int
) -> tuple[datetime, datetime | None]:
    """`[start, end)` in UTC. `from` and `to` are Oman dates, both inclusive, and beat `hours`."""
    if "from" in query or "to" in query:
        if "from" not in query:
            raise HttpError(422, "to needs a from date")
        first = _day(query["from"], "from")
        last = _day(query["to"], "to") if "to" in query else oman_date(now)
        if last < first:
            raise HttpError(422, "from must not be after to")
        if (last - first).days + 1 > max_days:
            raise HttpError(422, f"the dates must span at most {max_days} days")
        return oman_midnight(first), oman_midnight(last + timedelta(days=1))
    raw = query.get("hours")
    try:
        hours = int(raw) if raw is not None else DEFAULT_HOURS
    except ValueError as error:
        raise HttpError(422, "hours must be a whole number") from error
    if not 1 <= hours <= max_days * 24:
        raise HttpError(422, f"hours must be between 1 and {max_days * 24}")
    return (now - timedelta(hours=hours)).astimezone(timezone.utc), None


def list_spec(query: Mapping[str, str], now: datetime, max_days: int) -> FilterSpec:
    start, end = window(query, now, max_days)
    return FilterSpec(
        start=start,
        end=end,
        device=query.get("device"),
        camera=query.get("camera"),
        decision=_decision(query["decision"]) if "decision" in query else None,
        backend=_backend(query["backend"]) if "backend" in query else None,
        version=_version(query["version"]) if "version" in query else None,
        release=_release(query["release"]) if "release" in query else None,
        view=_view(query.get("view", "all")),
        q=query.get("q", ""),
        hide_twins=query.get("dedupe") == "1",
    )


RANGE_DAYS = {"7d": 7, "30d": 30, "90d": 90}
SPLITS = ("none", "gate", "camera", "version", "release")
ANALYTICS_BACKENDS = ("found", "not_found", "rejected", "error", "unasked")
MAX_ANALYTICS_DAYS = 3653  # ten years, so a mistyped date is refused, not read
DAILY_LIMIT_DAYS: int | None = 90  # until weeks and months exist, a longer range has no chart


@dataclass(frozen=True)
class AnalyticsRequest:
    spec: FilterSpec
    first: date | None  # the first Oman day asked for; None for "all", which starts at the data
    last: date  # the last Oman day asked for
    split: str


def _span(query: Mapping[str, str], today: date) -> tuple[date | None, date]:
    """The first and last Oman day. `range` wins over `from` and `to`; no first day means all."""
    first, last = _asked_span(query, today)
    if DAILY_LIMIT_DAYS is not None and (first is None or (last - first).days > DAILY_LIMIT_DAYS):
        raise HttpError(422, f"choose at most {DAILY_LIMIT_DAYS} days")
    return first, last


def _asked_span(query: Mapping[str, str], today: date) -> tuple[date | None, date]:
    if (name := query.get("range")) is not None:
        if name == "all":
            return None, today
        if name not in RANGE_DAYS:
            raise HttpError(422, f"range must be one of {[*RANGE_DAYS, 'all']}")
        return today - timedelta(days=RANGE_DAYS[name]), today
    if "from" not in query and "to" not in query:
        return today - timedelta(days=RANGE_DAYS["7d"]), today
    if "from" not in query:
        raise HttpError(422, "to needs a from date")
    first = _day(query["from"], "from")
    last = _day(query["to"], "to") if "to" in query else today
    if last < first:
        raise HttpError(422, "from must not be after to")
    if (last - first).days + 1 > MAX_ANALYTICS_DAYS:
        raise HttpError(422, "the dates must span at most ten years")
    return first, last


def analytics_spec(query: Mapping[str, str], now: datetime) -> AnalyticsRequest:
    """What the analytics page asks for. Always the vehicles seen, with twins hidden by default."""
    first, last = _span(query, oman_date(now))
    backend = query.get("backend")
    if backend is not None and backend not in ANALYTICS_BACKENDS:
        raise HttpError(422, f"backend must be one of {sorted(ANALYTICS_BACKENDS)}")
    twins = query.get("twins", "hide")
    if twins not in ("show", "hide"):
        raise HttpError(422, "twins must be show or hide")
    split = query.get("split", "none")
    if split not in SPLITS:
        raise HttpError(422, f"split must be one of {list(SPLITS)}")
    spec = FilterSpec(
        start=None if first is None else oman_midnight(first),
        end=oman_midnight(last + timedelta(days=1)),
        device=query.get("gate"),
        camera=query.get("camera"),
        decision=frozenset({EdgeDecision.READ}) if backend is not None else None,
        backend=_backend(backend) if backend is not None else None,
        version=_version(query["version"]) if "version" in query else None,
        release=_release(query["release"]) if "release" in query else None,
        hide_twins=twins == "hide",
    )
    return AnalyticsRequest(spec, first, last, split)
