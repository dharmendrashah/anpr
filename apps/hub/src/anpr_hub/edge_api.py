"""What the gate devices call, and what the dashboard asks about them.

Device calls (a per-device token): heartbeat, report one vehicle pass, confirm the picture was sent.
Dashboard calls (the admin token): register a device, list devices, events and statistics.
"""

from __future__ import annotations

import logging
import re
from collections import Counter
from collections.abc import Callable, Mapping
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import timedelta, timezone

from anpr_core.edge import (
    ID_PATTERN,
    EdgeDecision,
    EdgeDevice,
    EdgeEvent,
    hash_token,
    image_uri_for,
    new_device_token,
    parse_time,
)
from anpr_core.labels import Annotation
from anpr_core.ports import (
    EdgeDeviceRepository,
    EdgeEventRepository,
    ObjectStore,
    UploadSigner,
    UrlSigner,
)
from anpr_hub.http import HttpError, Request, Response
from pydantic import BaseModel, ConfigDict, Field, field_validator

logger = logging.getLogger(__name__)

IMAGE_TYPE = "image/jpeg"
MAX_EVENT_PAGE = 50
DEFAULT_HOURS = 24
MAX_HOURS = 24 * 14
FUTURE_TOLERANCE = timedelta(minutes=10)  # more than this ahead means the device clock is wrong
SIGNING_THREADS = 10
MAX_LABELS = 12  # short maps the device sends (models, camera status)
LOW_CONFIDENCE = 0.8  # a read below this is counted as shaky in the statistics

_Auth = str  # "none", "admin" or "device"
_Route = tuple[str, re.Pattern[str], Callable[..., Response], _Auth]


def _short_map(value: dict[str, str]) -> dict[str, str]:
    if len(value) > MAX_LABELS or any(len(k) > 64 or len(v) > 120 for k, v in value.items()):
        raise ValueError("too many or too long entries")
    return value


class DeviceCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str = Field(pattern=ID_PATTERN)
    gate: str = Field(min_length=1, max_length=64)
    name: str = Field(default="", max_length=120)


class DeviceEnable(BaseModel):
    model_config = ConfigDict(extra="forbid")

    enabled: bool


class DeviceView(BaseModel):
    """A device as the dashboard sees it. The token hash is never shown."""

    id: str
    gate: str
    name: str
    enabled: bool
    online: bool
    created_at: str
    last_seen_at: str | None
    software_version: str | None
    models: dict[str, str]
    queue_depth: int | None
    camera_status: dict[str, str]


class DeviceCreated(BaseModel):
    device: DeviceView
    token: str  # shown once; the hub keeps only its hash


class DevicePage(BaseModel):
    items: list[DeviceView]


class HeartbeatIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    software_version: str = Field(default="", max_length=64)
    models: dict[str, str] = Field(default_factory=dict)
    queue_depth: int | None = Field(default=None, ge=0)
    camera_status: dict[str, str] = Field(default_factory=dict)

    _short_models = field_validator("models")(_short_map)
    _short_cameras = field_validator("camera_status")(_short_map)


class Heartbeat(BaseModel):
    ok: bool
    server_time: str


class EventIn(BaseModel):
    """One vehicle pass as the device reports it. Device and gate come from its login."""

    model_config = ConfigDict(extra="forbid")

    id: str = Field(pattern=ID_PATTERN)
    camera_id: str = Field(min_length=1, max_length=64)
    captured_at: str
    decision: EdgeDecision
    detections: list[Annotation] = Field(default_factory=list, max_length=12)
    vehicle_area: float | None = Field(default=None, ge=0.0, le=1.0)
    digits: str | None = Field(default=None, pattern=r"^[0-9]{1,6}$")
    letters: str | None = Field(default=None, pattern=r"^[A-Z]{1,3}$")
    ocr_confidence: float | None = Field(default=None, ge=0.0, le=1.0)
    plate_sharpness: float | None = Field(default=None, ge=0.0, le=50.0)
    frames_seen: int = Field(default=1, ge=1, le=10_000)
    agreeing_frames: int = Field(default=1, ge=0, le=10_000)
    other_vehicles: int = Field(default=0, ge=0, le=100)
    latency_ms: int | None = Field(default=None, ge=0, le=600_000)
    models: dict[str, str] = Field(default_factory=dict)
    software_version: str = Field(default="", max_length=64)

    _short_models = field_validator("models")(_short_map)

    @field_validator("captured_at")
    @classmethod
    def _is_a_time(cls, value: str) -> str:
        parse_time(value)
        return value


class EventAccepted(BaseModel):
    event: EdgeEvent
    upload_url: str | None  # where to PUT the picture; none once it has been confirmed
    content_type: str = IMAGE_TYPE


class EventView(EdgeEvent):
    image_url: str | None


class EventPage(BaseModel):
    items: list[EventView]
    total: int


class DeviceStats(BaseModel):
    device_id: str
    gate: str
    online: bool
    last_seen_at: str | None
    events: int
    read: int
    held: int
    no_plate: int
    mean_ocr_confidence: float | None
    shaky_reads: int  # reads under LOW_CONFIDENCE
    mean_latency_ms: float | None
    unsent_pictures: int


class EdgeStats(BaseModel):
    hours: int
    events: int
    by_decision: dict[str, int]
    devices: list[DeviceStats]


@dataclass(frozen=True)
class EdgeService:
    devices: EdgeDeviceRepository
    events: EdgeEventRepository
    store: ObjectStore
    upload_signer: UploadSigner
    url_signer: UrlSigner
    bucket: str
    clock: Callable[[], str]

    # --- routes -------------------------------------------------------------------------

    def routes(self) -> list[_Route]:
        device_id = r"(?P<device_id>[A-Za-z0-9_-]{1,64})"
        event_id = r"(?P<event_id>[A-Za-z0-9_-]{1,64})"
        return [
            ("POST", re.compile(r"/api/edge/heartbeat"), self._heartbeat, "device"),
            ("POST", re.compile(r"/api/edge/events"), self._post_event, "device"),
            ("POST", re.compile(rf"/api/edge/events/{event_id}/confirm"), self._confirm, "device"),
            ("GET", re.compile(r"/api/edge/events"), self._list_events, "admin"),
            ("GET", re.compile(r"/api/edge/stats"), self._stats, "admin"),
            ("GET", re.compile(r"/api/edge/devices"), self._list_devices, "admin"),
            ("POST", re.compile(r"/api/edge/devices"), self._create_device, "admin"),
            ("PUT", re.compile(rf"/api/edge/devices/{device_id}/enabled"), self._enable, "admin"),
            ("POST", re.compile(rf"/api/edge/devices/{device_id}/token"), self._rotate, "admin"),
        ]

    # --- who is calling -----------------------------------------------------------------

    def authenticate(self, headers: Mapping[str, str]) -> EdgeDevice:
        token = headers.get("authorization", "").removeprefix("Bearer ").strip()
        device = self.devices.get_by_token_hash(hash_token(token)) if token else None
        if device is None:
            raise HttpError(401, "unknown device token")
        if not device.enabled:
            raise HttpError(403, "this device has been disabled")
        return device

    # --- device calls -------------------------------------------------------------------

    def _heartbeat(self, request: Request, device: EdgeDevice) -> Response:
        body = HeartbeatIn.model_validate(request.body)
        now = self.clock()
        self.devices.save(
            device.model_copy(
                update={
                    "last_seen_at": now,
                    "software_version": body.software_version or None,
                    "models": body.models,
                    "queue_depth": body.queue_depth,
                    "camera_status": body.camera_status,
                }
            )
        )
        return Response(200, Heartbeat(ok=True, server_time=now).model_dump(mode="json"))

    def _post_event(self, request: Request, device: EdgeDevice) -> Response:
        body = EventIn.model_validate(request.body)
        now = self.clock()
        if parse_time(body.captured_at) > parse_time(now) + FUTURE_TOLERANCE:
            raise HttpError(422, "captured_at is in the future: check the device clock")
        existing = self.events.get(body.id)
        if existing is not None:
            if existing.device_id != device.id:
                raise HttpError(409, "this event id belongs to another device")
            return Response(200, self._accepted(existing).model_dump(mode="json"))
        event = EdgeEvent(
            **body.model_dump(),
            device_id=device.id,
            gate=device.gate,
            received_at=now,
        )
        event.image_uri = image_uri_for(self.bucket, event)
        self.events.save(event)
        self.devices.save(device.model_copy(update={"last_seen_at": now}))
        return Response(201, self._accepted(event).model_dump(mode="json"))

    def _accepted(self, event: EdgeEvent) -> EventAccepted:
        link = None
        if not event.image_uploaded and event.image_uri is not None:
            link = self.upload_signer.sign_upload(event.image_uri, IMAGE_TYPE)
        return EventAccepted(event=event, upload_url=link)

    def _confirm(self, request: Request, device: EdgeDevice, event_id: str) -> Response:
        event = self.events.get(event_id)
        if event is None or event.device_id != device.id:
            raise HttpError(404, f"unknown event {event_id!r}")
        if not event.image_uploaded:
            if event.image_uri is None or self.store.list_uris(event.image_uri) != [
                event.image_uri
            ]:
                raise HttpError(409, "the picture has not arrived yet")
            event = event.model_copy(update={"image_uploaded": True})
            self.events.save(event)
        return Response(200, self._accepted(event).model_dump(mode="json"))

    # --- dashboard calls ----------------------------------------------------------------

    def _view(self, device: EdgeDevice) -> DeviceView:
        return DeviceView(
            id=device.id,
            gate=device.gate,
            name=device.name,
            enabled=device.enabled,
            online=device.is_online(self.clock()),
            created_at=device.created_at,
            last_seen_at=device.last_seen_at,
            software_version=device.software_version,
            models=device.models,
            queue_depth=device.queue_depth,
            camera_status=device.camera_status,
        )

    def _list_devices(self, request: Request) -> Response:
        page = DevicePage(items=[self._view(d) for d in self.devices.list()])
        return Response(200, page.model_dump(mode="json"))

    def _create_device(self, request: Request) -> Response:
        body = DeviceCreate.model_validate(request.body)
        if self.devices.get(body.id) is not None:
            raise HttpError(409, f"device {body.id!r} already exists")
        token = new_device_token()
        device = EdgeDevice(
            id=body.id,
            gate=body.gate,
            name=body.name,
            created_at=self.clock(),
            token_hash=hash_token(token),
        )
        self.devices.save(device)
        created = DeviceCreated(device=self._view(device), token=token)
        return Response(201, created.model_dump(mode="json"))

    def _rotate(self, request: Request, device_id: str) -> Response:
        device = self._device_or_404(device_id)
        token = new_device_token()
        updated = device.model_copy(update={"token_hash": hash_token(token)})
        self.devices.save(updated)
        return Response(
            200, DeviceCreated(device=self._view(updated), token=token).model_dump(mode="json")
        )

    def _enable(self, request: Request, device_id: str) -> Response:
        body = DeviceEnable.model_validate(request.body)
        device = self._device_or_404(device_id).model_copy(update={"enabled": body.enabled})
        self.devices.save(device)
        return Response(200, self._view(device).model_dump(mode="json"))

    def _device_or_404(self, device_id: str) -> EdgeDevice:
        device = self.devices.get(device_id)
        if device is None:
            raise HttpError(404, f"unknown device {device_id!r}")
        return device

    def _since(self, query: Mapping[str, str]) -> tuple[int, str]:
        raw = query.get("hours")
        try:
            hours = int(raw) if raw is not None else DEFAULT_HOURS
        except ValueError as error:
            raise HttpError(422, "hours must be a whole number") from error
        if not 1 <= hours <= MAX_HOURS:
            raise HttpError(422, f"hours must be between 1 and {MAX_HOURS}")
        since = parse_time(self.clock()) - timedelta(hours=hours)
        return hours, since.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    def _list_events(self, request: Request) -> Response:
        _, since = self._since(request.query)
        events = self.events.list_since(since)
        if (device := request.query.get("device")) is not None:
            events = [e for e in events if e.device_id == device]
        if (decision := request.query.get("decision")) is not None:
            try:
                wanted = EdgeDecision(decision)
            except ValueError as error:
                raise HttpError(422, f"unknown decision {decision!r}") from error
            events = [e for e in events if e.decision is wanted]
        try:
            limit = int(request.query.get("limit", str(MAX_EVENT_PAGE)))
            offset = int(request.query.get("offset", "0"))
        except ValueError as error:
            raise HttpError(422, "limit and offset must be whole numbers") from error
        if not 1 <= limit <= MAX_EVENT_PAGE or offset < 0:
            raise HttpError(422, f"limit must be 1 to {MAX_EVENT_PAGE} and offset not negative")
        with ThreadPoolExecutor(max_workers=SIGNING_THREADS) as pool:
            items = list(pool.map(self._event_view, events[offset : offset + limit]))
        return Response(200, EventPage(items=items, total=len(events)).model_dump(mode="json"))

    def _event_view(self, event: EdgeEvent) -> EventView:
        link = None
        if event.image_uploaded and event.image_uri is not None:
            link = self.url_signer.sign(event.image_uri)
        return EventView(**event.model_dump(), image_url=link)

    def _stats(self, request: Request) -> Response:
        hours, since = self._since(request.query)
        events = self.events.list_since(since)
        now = self.clock()
        by_device: dict[str, list[EdgeEvent]] = {}
        for event in events:
            by_device.setdefault(event.device_id, []).append(event)
        rows = []
        for device in self.devices.list():
            mine = by_device.get(device.id, [])
            reads = [e for e in mine if e.ocr_confidence is not None]
            latencies = [e.latency_ms for e in mine if e.latency_ms is not None]
            counts = Counter(e.decision for e in mine)
            rows.append(
                DeviceStats(
                    device_id=device.id,
                    gate=device.gate,
                    online=device.is_online(now),
                    last_seen_at=device.last_seen_at,
                    events=len(mine),
                    read=counts[EdgeDecision.READ],
                    held=counts[EdgeDecision.HELD],
                    no_plate=counts[EdgeDecision.NO_PLATE],
                    mean_ocr_confidence=(
                        sum(e.ocr_confidence or 0.0 for e in reads) / len(reads) if reads else None
                    ),
                    shaky_reads=sum((e.ocr_confidence or 1.0) < LOW_CONFIDENCE for e in reads),
                    mean_latency_ms=sum(latencies) / len(latencies) if latencies else None,
                    unsent_pictures=sum(not e.image_uploaded for e in mine),
                )
            )
        totals = Counter(e.decision.value for e in events)
        stats = EdgeStats(hours=hours, events=len(events), by_decision=dict(totals), devices=rows)
        return Response(200, stats.model_dump(mode="json"))
