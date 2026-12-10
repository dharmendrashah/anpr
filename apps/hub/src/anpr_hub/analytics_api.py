"""The numbers behind the analytics page: how many vehicles were seen, read and confirmed."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import replace
from datetime import datetime, timedelta, timezone

from anpr_core.analytics import (
    VehicleCounts,
    bucket_end,
    bucket_start,
    by_bucket,
    by_day,
    count,
    grain_for,
    spans,
)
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
    start: str  # the first Oman day of the day, week (Monday first) or month, inside the range
    end: str  # the last Oman day of it, inside the range
    partial: bool  # not over yet, or cut short by the start or end of the range


class AnalyticsGroup(VehicleCounts):
    key: str
    label: str
    filter: dict[str, str]  # the capture list filters that show exactly this group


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
    grain: str  # "day", "week" or "month"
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


def _split_key(
    split: str, names: dict[str, str]
) -> Callable[[EdgeEvent], tuple[str, str, dict[str, str]]]:
    """Which group an event is in: its key, its label and the list filters that show the group."""

    def gate_of(event: EdgeEvent) -> str:
        return names.get(event.device_id, event.device_id)

    def by_gate(event: EdgeEvent) -> tuple[str, str, dict[str, str]]:
        return event.device_id, gate_of(event), {"gate": event.device_id}

    def by_camera(event: EdgeEvent) -> tuple[str, str, dict[str, str]]:
        where = {"gate": event.device_id, "camera": event.camera_id}
        return (
            f"{event.device_id}/{event.camera_id}",
            f"{gate_of(event)} / {event.camera_id}",
            where,
        )

    def by_version(event: EdgeEvent) -> tuple[str, str, dict[str, str]]:
        if event.settings_version is None:
            return "none", "Unknown", {"version": "none"}
        where = {
            "gate": event.device_id,
            "camera": event.camera_id,
            "version": str(event.settings_version),
        }
        key = f"{event.device_id}/{event.camera_id}/v{event.settings_version}"
        return key, f"{gate_of(event)} / {event.camera_id} v{event.settings_version}", where

    def by_release(event: EdgeEvent) -> tuple[str, str, dict[str, str]]:
        if not event.release_version:
            return "none", "Unknown", {"release": "none"}
        return event.release_version, event.release_version, {"release": event.release_version}

    return {
        "gate": by_gate,
        "camera": by_camera,
        "version": by_version,
        "release": by_release,
    }[split]


def _groups(
    events: list[EdgeEvent], split: str, devices: EdgeDeviceRepository
) -> list[AnalyticsGroup]:
    if split == "none":
        return []
    names = {d.id: d.name or d.gate for d in devices.list()}
    key_of = _split_key(split, names)
    members: dict[str, tuple[str, dict[str, str], list[EdgeEvent]]] = {}
    for event in events:
        key, label, where = key_of(event)
        members.setdefault(key, (label, where, []))[2].append(event)
    groups = [
        AnalyticsGroup(key=key, label=label, filter=where, **count(found).model_dump())
        for key, (label, where, found) in members.items()
    ]
    return sorted(groups, key=lambda g: (-g.read, -g.seen, g.label))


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
    today = oman_date(now)
    first = request.first or min(
        (oman_date(parse_time(e.captured_at)) for e in found.events), default=today
    )
    grain = grain_for(first, request.last)
    counted = by_bucket(found.events, grain)
    buckets = []
    for start, end in spans(first, request.last, grain):
        whole = bucket_start(start, grain)
        buckets.append(
            AnalyticsBucket(
                start=start.isoformat(),
                end=end.isoformat(),
                partial=start != whole or end != bucket_end(whole, grain) or start <= today <= end,
                **counted.get(whole, VehicleCounts()).model_dump(),
            )
        )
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
        grain=grain,
        first_day=first.isoformat(),
        last_day=request.last.isoformat(),
        totals=count(found.events),
        buckets=buckets,
        groups=_groups(found.events, request.split, devices),
        today=strip,
        cameras=cameras,
        strip_unavailable=unavailable,
    )
