"""The numbers behind the analytics page: how many vehicles were seen, read and confirmed."""

from __future__ import annotations

from dataclasses import replace
from datetime import datetime, timedelta, timezone

from anpr_core.analytics import VehicleCounts, by_day, count, each_day
from anpr_core.capture_filter import STORED, FilterSpec, apply_filters, read_bounds
from anpr_core.edge import EdgeDevice, EdgeEvent, parse_time
from anpr_core.errors import TooManyEvents
from anpr_core.oman import ZONE_NAME, oman_date, oman_midnight
from anpr_core.ports import EdgeDeviceRepository, EdgeEventRepository
from anpr_hub.capture_query import AnalyticsRequest
from pydantic import BaseModel

EVENT_CAP = 200_000  # captures one read may hold
STRIP_DAYS = 7  # how far back the camera list looks for a last capture


class AnalyticsBucket(VehicleCounts):
    start: str  # the Oman day
    partial: bool  # today, which is not over yet
    group: str  # empty unless the numbers are split


class AnalyticsGroup(VehicleCounts):
    key: str
    label: str


class AnalyticsStrip(BaseModel):
    today: VehicleCounts
    yesterday: VehicleCounts
    now: str  # UTC


class AnalyticsCamera(BaseModel):
    device_id: str
    camera_id: str
    gate: str
    online: bool
    last_capture_at: str | None  # UTC, within the last week


class AnalyticsView(BaseModel):
    zone: str
    grain: str  # "day"
    first_day: str  # Oman dates
    last_day: str
    totals: VehicleCounts
    buckets: list[AnalyticsBucket]
    groups: list[AnalyticsGroup]
    today: AnalyticsStrip
    cameras: list[AnalyticsCamera]
    strip_unavailable: bool  # the last week held too many captures to count


def _utc(moment: datetime) -> str:
    return moment.astimezone(timezone.utc).strftime(STORED)


def _cameras_of(device: EdgeDevice, events: list[EdgeEvent]) -> list[str]:
    seen = {e.camera_id for e in events if e.device_id == device.id}
    return sorted({*device.camera_status, *device.video, *seen})


def _strip(
    request: AnalyticsRequest,
    now: datetime,
    events: EdgeEventRepository,
    devices: EdgeDeviceRepository,
) -> tuple[AnalyticsStrip, list[AnalyticsCamera]]:
    spec = request.spec
    today = oman_date(now)
    week = replace(
        spec,
        start=oman_midnight(today - timedelta(days=STRIP_DAYS)),
        end=oman_midnight(today + timedelta(days=1)),
    )
    low, high = read_bounds(week)
    found = events.list_between(low, high, EVENT_CAP)
    counted = apply_filters(found, week).events
    in_day = by_day(counted)
    strip = AnalyticsStrip(
        today=in_day.get(today, VehicleCounts()),
        yesterday=in_day.get(today - timedelta(days=1), VehicleCounts()),
        now=_utc(now),
    )
    # a quiet camera is judged on every capture, so only the gate and camera narrow this list
    every = apply_filters(found, FilterSpec(start=week.start, end=week.end, camera=spec.camera))
    rows = []
    for device in devices.list():
        if spec.device is not None and device.id != spec.device:
            continue
        for camera in _cameras_of(device, every.events):
            if spec.camera is not None and camera != spec.camera:
                continue
            times = [
                parse_time(e.captured_at)
                for e in every.events
                if (e.device_id, e.camera_id) == (device.id, camera)
            ]
            rows.append(
                AnalyticsCamera(
                    device_id=device.id,
                    camera_id=camera,
                    gate=device.name or device.gate,
                    online=device.is_online(_utc(now)),
                    last_capture_at=_utc(max(times)) if times else None,
                )
            )
    return strip, rows


def build_analytics(
    request: AnalyticsRequest,
    now: datetime,
    events: EdgeEventRepository,
    devices: EdgeDeviceRepository,
) -> AnalyticsView:
    """Raises `TooManyEvents` when the range holds more captures than `EVENT_CAP`."""
    low, high = read_bounds(request.spec)
    found = apply_filters(events.list_between(low, high, EVENT_CAP), request.spec)
    daily = by_day(found.events)
    today = oman_date(now)
    first = request.first or min(daily, default=today)
    buckets = [
        AnalyticsBucket(
            start=day.isoformat(),
            partial=day == today,
            group="",
            **daily.get(day, VehicleCounts()).model_dump(),
        )
        for day in each_day(first, request.last)
    ]
    try:
        strip, cameras = _strip(request, now, events, devices)
        unavailable = False
    except TooManyEvents:
        strip, cameras, unavailable = (
            AnalyticsStrip(today=VehicleCounts(), yesterday=VehicleCounts(), now=_utc(now)),
            [],
            True,
        )
    return AnalyticsView(
        zone=ZONE_NAME,
        grain="day",
        first_day=first.isoformat(),
        last_day=request.last.isoformat(),
        totals=count(found.events),
        buckets=buckets,
        groups=[],
        today=strip,
        cameras=cameras,
        strip_unavailable=unavailable,
    )
