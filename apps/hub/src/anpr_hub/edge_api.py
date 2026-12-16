"""What the gate devices call, and what the dashboard asks about them.

Device calls (a per-device token): heartbeat, report one vehicle pass, confirm the picture was sent.
Dashboard calls (the admin token): register a device, list devices, events and statistics.
"""

from __future__ import annotations

import hashlib
import logging
import re
from collections import Counter
from collections.abc import Callable, Iterable, Mapping
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, replace
from datetime import timedelta, timezone
from typing import Literal

from anpr_core.boxes import Box
from anpr_core.capture_filter import EventCounts, Filtered, FilterSpec, apply_filters, read_bounds
from anpr_core.controller import (
    ControllerLink,
    ControllerSave,
    ControllerView,
    ControllerWork,
    HandoverReport,
    view_of,
)
from anpr_core.edge import (
    ID_PATTERN,
    MAX_LABELS,
    CaptureOutcome,
    CaptureReview,
    EdgeDecision,
    EdgeDevice,
    EdgeEvent,
    EventIn,
    HeartbeatIn,
    PlateKind,
    PlateProposal,
    VerificationStatus,
    VideoSource,
    backend_confirms_digits,
    hash_token,
    image_uri_for,
    look_reasons,
    new_device_token,
    parse_time,
)
from anpr_core.errors import TooManyEvents
from anpr_core.exam import NEGATIVE_POOL_FLOOR, negative_pool
from anpr_core.front_rules import centre_inside
from anpr_core.image_trace import trace_event
from anpr_core.jobs import newest_training_job
from anpr_core.jpeg import jpeg_size
from anpr_core.labels import Annotation
from anpr_core.ports import (
    EdgeDeviceRepository,
    EdgeEventRepository,
    JobRepository,
    ObjectStore,
    PictureCaching,
    PlateProposer,
    ProposalError,
    RecordRepository,
    ReleaseRepository,
    UploadSigner,
    UrlSigner,
)
from anpr_core.records import (
    ImageRecord,
    NotFrontKind,
    ReviewStatus,
    group_key,
    image_id_for,
    normalize_plate,
)
from anpr_core.releases import release_for
from anpr_core.review_rules import (
    ExamLocked,
    InvalidReview,
    PictureNotArrived,
    ReviewAnswer,
    apply_answer,
    outcome,
    refuse_if_exam,
    validate_capture_review,
)
from anpr_core.site import Site, SiteToday, site_today
from anpr_core.tasks import HUB_CLASSES
from anpr_hub.analytics_api import EVENT_CAP, build_analytics
from anpr_hub.capture_query import MAX_ANALYTICS_DAYS as MAX_LIST_DAYS
from anpr_hub.capture_query import analytics_spec, list_spec
from anpr_hub.http import HttpError, Request, Response
from anpr_hub.plate_crop import CropError, plate_png
from anpr_hub.plate_kind import plate_kind
from pydantic import BaseModel, ConfigDict, Field, model_validator

logger = logging.getLogger(__name__)

IMAGE_TYPE = "image/jpeg"
# A capture picture never changes, and its link is the same all day, so the browser keeps it.
PICTURE_CACHE_CONTROL = "private, max-age=86400"
MAX_EVENT_PAGE = 50
DEFAULT_HOURS = 24
MAX_HOURS = 24 * 90
FUTURE_TOLERANCE = timedelta(minutes=10)  # more than this ahead means the device clock is wrong
SIGNING_THREADS = 10
PROPOSAL_THREADS = 6
PROPOSAL_BATCH_MAX = 30  # one call must finish well inside the hub's request time limit
PROPOSAL_LOOKBACK = timedelta(days=14)
KIND_BATCH = 150  # captures named in one call, so a call ends well inside the time limit
LOW_CONFIDENCE = 0.8  # a read below this is counted as shaky in the statistics

_Auth = str  # "none", "admin" or "device"
_Route = tuple[str, re.Pattern[str], Callable[..., Response], _Auth]


class DeviceCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str = Field(pattern=ID_PATTERN)
    gate: str = Field(min_length=1, max_length=64)
    name: str = Field(default="", max_length=120)


MAX_BULK = 100


class BoxIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    class_id: int = Field(ge=0, lt=len(HUB_CLASSES.names))
    box: Box


class CaptureReviewBody(BaseModel):
    """A person's decision on one capture: what the picture shows and what the plate says."""

    model_config = ConfigDict(extra="forbid")

    front: bool = True  # false: the rear or side of a vehicle, kept as an example to ignore
    annotations: list[BoxIn] = Field(default_factory=list)
    plate_text: str | None = None
    plate_unreadable: bool = False
    near_enough: bool | None = None  # only for a front: close enough to the gate to read
    not_front_kind: NotFrontKind | None = None  # only for a not-front: rear, side or no vehicle

    @model_validator(mode="after")
    def _tidy_plate(self) -> CaptureReviewBody:
        if self.plate_text is not None:
            self.plate_text = normalize_plate(self.plate_text)
        return self

    def answer(self) -> ReviewAnswer:
        return ReviewAnswer(
            front=self.front,
            boxes=tuple(
                Annotation(class_id=a.class_id, box=a.box, origin="human") for a in self.annotations
            ),
            plate_text=self.plate_text,
            plate_unreadable=self.plate_unreadable,
            near_enough=self.near_enough,
            not_front_kind=self.not_front_kind,
        )


class DeviceUpdate(BaseModel):
    """Rename a gate or its device. At least one field."""

    model_config = ConfigDict(extra="forbid")

    gate: str | None = Field(default=None, min_length=1, max_length=64)
    name: str | None = Field(default=None, max_length=120)
    video: dict[str, VideoSource] | None = None  # the whole map: camera id -> its recordings
    site: Site | None = None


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
    release_version: str | None
    update_status: str | None
    handover_status: str | None
    controller: ControllerView | None  # where the gate hands vehicles; never the token
    up_to_date: bool | None  # None when no release has been published yet
    queue_depth: int | None
    camera_status: dict[str, str]
    video: dict[str, VideoSource]
    site: Site | None
    site_today: SiteToday | None  # lets a person check the zone and place


class DeviceCreated(BaseModel):
    device: DeviceView
    token: str  # shown once; the hub keeps only its hash


class DevicePage(BaseModel):
    items: list[DeviceView]


class Heartbeat(BaseModel):
    ok: bool
    server_time: str
    release: str | None = None  # the model release the device should run, if any


class EventAccepted(BaseModel):
    event: EdgeEvent
    upload_url: str | None  # where to PUT the picture; none once it has been confirmed
    content_type: str = IMAGE_TYPE


class ProposalBatchBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    limit: int = Field(default=PROPOSAL_BATCH_MAX, ge=1, le=PROPOSAL_BATCH_MAX)


class ProposalBatchResult(BaseModel):
    proposed: int  # captures that now have a suggestion
    failed: int  # captures the model could not read this time; they are tried again next time
    left: int  # captures still waiting after this call


class EventView(EdgeEvent):
    image_url: str | None
    reasons: list[str]  # why a person should look; empty when nobody needs to
    twin_of: str | None = None  # the earlier capture of the same truck from the gate's other camera
    image_id: str | None = None  # the training image made from this picture, if it exists
    exam: bool = False  # that image is in the exam: its labels are fixed (a hint; the hub decides)
    golden: bool = False  # that image is in the golden set


class EventDetail(EventView):
    previous_id: str | None  # the capture before this one in the list the person came from
    next_id: str | None
    position: int | None  # 1-based place in that list; none when it is not in the list
    of: int


class BulkReviewBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    ids: list[str] = Field(min_length=1, max_length=MAX_BULK)
    action: str = Field(pattern="^(right|not_front)$")
    not_front_kind: NotFrontKind | None = None  # what the not-fronts show; only with "not_front"

    @model_validator(mode="after")
    def _kind_only_for_not_fronts(self) -> BulkReviewBody:
        if self.not_front_kind is not None and self.action != "not_front":
            raise ValueError("what a not-front shows only matters for the action not_front")
        return self


class Skipped(BaseModel):
    id: str
    reason: str


class BulkReviewResult(BaseModel):
    done: int
    skipped: list[Skipped]


class TrainingTally(BaseModel):
    added_today: int  # checks of gate captures today
    waiting: int  # pictures checked since the last training run started, not golden or exam
    corrected: int = 0  # of the reads the gate accepted and a person checked: wrong or not a front
    checked_read: int = 0  # reads the gate accepted that a person checked since the last run
    front_negatives: int = 0  # "not a front" pictures the front finder could train on
    front_negatives_needed: int = NEGATIVE_POOL_FLOOR
    exam_images: int = 0  # pictures set aside for the exam
    auto_train_min: int | None = None  # waiting pictures that start a run by itself; None: never


class EventPage(BaseModel):
    items: list[EventView]
    total: int  # in the chosen view
    counts: EventCounts


class ReleaseOnDevice(BaseModel):
    device_id: str
    events: int
    checked: int
    right: int


class ReleaseAccuracy(BaseModel):
    release_version: str
    events: int
    checked: int
    right: int  # checked, and the device had it right
    corrected: int = 0  # checked, and the plate or the boxes had to be fixed
    not_front: int = 0  # checked, and the picture was not a front
    unreadable: int = 0  # checked, and nobody could read the plate
    by_device: list[ReleaseOnDevice] = Field(default_factory=list)


class VersionStats(BaseModel):
    camera_id: str
    settings_version: int | None  # None: no version was known (not read yet, or changed by hand)
    events: int
    mean_ocr_confidence: float | None
    median_plate_width_px: int | None
    checked: int
    right: int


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
    needs_look: int
    checked: int
    right: int  # checked, and the device had it right
    last_event_at: str | None
    mean_vehicle_ms: float | None  # the means below only count events where the step ran
    mean_plate_ms: float | None
    mean_ocr_ms: float | None
    mean_backend_ms: float | None
    mean_total_ms: float | None
    slowest_total_ms: int | None
    verified: int  # backend found a vehicle for the plate
    not_found: int  # backend answered but knows no such vehicle
    backend_problems: int  # backend refused the request or gave no usable answer
    unsent_pictures: int
    median_plate_width_px: int | None
    by_version: list[VersionStats]


class EdgeStats(BaseModel):
    hours: int
    events: int
    by_decision: dict[str, int]
    devices: list[DeviceStats]
    releases: list[ReleaseAccuracy]


_TRUCK_FRONT = HUB_CLASSES.id_of("truck_front")


def check_review(event: EdgeEvent | None, record: ImageRecord | None, answer: ReviewAnswer) -> None:
    """`validate_capture_review` with its refusals as HTTP answers: 422 or 409."""
    try:
        validate_capture_review(event, record, answer)
    except InvalidReview as error:
        raise HttpError(422, str(error)) from error
    except (PictureNotArrived, ExamLocked) as error:
        raise HttpError(409, str(error)) from error


def guard_exam(record: ImageRecord | None) -> None:
    """Refuse (409) to change an exam picture; bulk reports the picture as skipped."""
    try:
        refuse_if_exam(record)
    except ExamLocked as error:
        raise HttpError(409, str(error)) from error


_PLATE = HUB_CLASSES.id_of("plate")
ISO_SECONDS = "%Y-%m-%dT%H:%M:%SZ"
TALLY_DAYS = 30

SORTS = frozenset({"newest", "oldest", "least-sure", "random"})


def _bulk_decision(
    event: EdgeEvent, action: str, kind: NotFrontKind | None = None
) -> ReviewAnswer | str:
    """The decision "right" or "not a front" stands for on this capture, or why it cannot."""
    if action == "not_front":
        return ReviewAnswer(front=False, not_front_kind=kind)
    fronts = [d for d in event.detections if d.class_id == _TRUCK_FRONT]
    if len(fronts) != 1:
        return "needs exactly one vehicle front to confirm"
    if not event.digits:
        return "the device read no digits"
    boxes = tuple(
        Annotation(class_id=d.class_id, box=d.box, origin="human") for d in event.detections
    )
    return ReviewAnswer(front=True, boxes=boxes, plate_text=event.digits)


def _shuffle_key(seed: str, event_id: str) -> str:
    return hashlib.sha256(f"{seed}:{event_id}".encode()).hexdigest()


def _sorted(events: list[EdgeEvent], sort: str, seed: str = "") -> list[EdgeEvent]:
    """Order captures. "random" is a repeatable shuffle: the same seed gives the same order."""
    if sort not in SORTS:
        raise HttpError(422, f"sort must be one of {sorted(SORTS)}")
    if sort == "oldest":
        return sorted(events, key=lambda e: (e.captured_at, e.id))
    if sort == "random":
        return sorted(events, key=lambda e: _shuffle_key(seed, e.id))
    if sort == "least-sure":
        # a capture with no read at all is the least sure of all, so it comes first
        return sorted(events, key=lambda e: (e.ocr_confidence is not None, e.ocr_confidence or 0.0))
    return events  # already newest first


def _right(events: Iterable[EdgeEvent]) -> int:
    return sum(e.review is not None and e.review.outcome is CaptureOutcome.RIGHT for e in events)


def _count(events: Iterable[EdgeEvent], outcome: CaptureOutcome) -> int:
    return sum(e.review is not None and e.review.outcome is outcome for e in events)


def _on_devices(events: Iterable[EdgeEvent]) -> list[ReleaseOnDevice]:
    grouped: dict[str, list[EdgeEvent]] = {}
    for event in events:
        grouped.setdefault(event.device_id, []).append(event)
    return [
        ReleaseOnDevice(
            device_id=device_id,
            events=len(mine),
            checked=sum(e.review is not None for e in mine),
            right=_right(mine),
        )
        for device_id, mine in sorted(grouped.items())
    ]


def _by_release(events: Iterable[EdgeEvent]) -> list[ReleaseAccuracy]:
    grouped: dict[str, list[EdgeEvent]] = {}
    for event in events:
        grouped.setdefault(event.release_version or "", []).append(event)
    return [
        ReleaseAccuracy(
            release_version=version,
            events=len(mine),
            checked=sum(e.review is not None for e in mine),
            right=_right(mine),
            corrected=_count(mine, CaptureOutcome.CORRECTED),
            not_front=_count(mine, CaptureOutcome.NOT_FRONT),
            unreadable=_count(mine, CaptureOutcome.UNREADABLE),
            by_device=_on_devices(mine),
        )
        for version, mine in sorted(grouped.items(), reverse=True)
    ]


def _median(values: Iterable[int | None]) -> int | None:
    found = sorted(v for v in values if v is not None)
    return found[len(found) // 2] if found else None


def _by_version(events: list[EdgeEvent]) -> list[VersionStats]:
    grouped: dict[tuple[str, int | None], list[EdgeEvent]] = {}
    for event in events:
        grouped.setdefault((event.camera_id, event.settings_version), []).append(event)
    rows = []
    for (camera, version), mine in grouped.items():
        confidences = [e.ocr_confidence for e in mine if e.ocr_confidence is not None]
        rows.append(
            VersionStats(
                camera_id=camera,
                settings_version=version,
                events=len(mine),
                mean_ocr_confidence=sum(confidences) / len(confidences) if confidences else None,
                median_plate_width_px=_median(e.plate_width_px for e in mine),
                checked=sum(e.review is not None for e in mine),
                right=_right(mine),
            )
        )
    return sorted(
        rows, key=lambda r: (r.camera_id, -1 if r.settings_version is None else r.settings_version)
    )


def _mean(values: Iterable[int | None]) -> float | None:
    found = [v for v in values if v is not None]
    return sum(found) / len(found) if found else None


@dataclass(frozen=True)
class EdgeService:
    devices: EdgeDeviceRepository
    events: EdgeEventRepository
    store: ObjectStore
    upload_signer: UploadSigner
    url_signer: UrlSigner
    bucket: str
    clock: Callable[[], str]
    releases: ReleaseRepository | None = None
    jobs: JobRepository | None = None  # when training last started
    records: RecordRepository | None = None  # where reviewed captures become training images
    proposer: PlateProposer | None = None  # a vision model that suggests what a plate says
    auto_train_min: int | None = None  # shown to the dashboard; the hub does the starting
    pictures: PictureCaching | None = None  # lets the browser keep the pictures it downloads

    # --- routes -------------------------------------------------------------------------

    def routes(self) -> list[_Route]:
        device_id = r"(?P<device_id>[A-Za-z0-9_-]{1,64})"
        event_id = r"(?P<event_id>[A-Za-z0-9_-]{1,64})"
        return [
            ("POST", re.compile(r"/api/edge/heartbeat"), self._heartbeat, "device"),
            ("GET", re.compile(r"/api/edge/controller"), self._controller_work, "device"),
            ("POST", re.compile(r"/api/edge/events"), self._post_event, "device"),
            ("POST", re.compile(rf"/api/edge/events/{event_id}/confirm"), self._confirm, "device"),
            (
                "POST",
                re.compile(rf"/api/edge/events/{event_id}/handover"),
                self._handover,
                "device",
            ),
            ("GET", re.compile(r"/api/edge/events"), self._list_events, "admin"),
            ("GET", re.compile(rf"/api/edge/events/{event_id}"), self._get_event, "admin"),
            (
                "PUT",
                re.compile(rf"/api/edge/events/{event_id}/review"),
                self._review_capture,
                "admin",
            ),
            (
                "DELETE",
                re.compile(rf"/api/edge/events/{event_id}/review"),
                self._undo_review,
                "admin",
            ),
            ("POST", re.compile(r"/api/edge/review-bulk"), self._bulk_review, "admin"),
            (
                "POST",
                re.compile(rf"/api/edge/events/{event_id}/proposal"),
                self._propose,
                "admin",
            ),
            ("POST", re.compile(r"/api/edge/proposals"), self._propose_batch, "admin"),
            ("POST", re.compile(r"/api/edge/backend-reads"), self._keep_backend_reads, "admin"),
            ("POST", re.compile(r"/api/edge/plate-kinds"), self._name_plate_kinds, "admin"),
            ("GET", re.compile(r"/api/edge/training-tally"), self._training_tally, "admin"),
            ("GET", re.compile(r"/api/edge/stats"), self._stats, "admin"),
            ("GET", re.compile(r"/api/edge/analytics"), self._analytics, "admin"),
            ("GET", re.compile(r"/api/edge/devices"), self._list_devices, "admin"),
            ("POST", re.compile(r"/api/edge/devices"), self._create_device, "admin"),
            ("PUT", re.compile(rf"/api/edge/devices/{device_id}"), self._update_device, "admin"),
            ("PUT", re.compile(rf"/api/edge/devices/{device_id}/enabled"), self._enable, "admin"),
            (
                "PUT",
                re.compile(rf"/api/edge/devices/{device_id}/controller"),
                self._save_controller,
                "admin",
            ),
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
                    "release_version": body.release_version or None,
                    "update_status": body.update_status or None,
                    "handover_status": body.handover_status or None,
                    "queue_depth": body.queue_depth,
                    "camera_status": body.camera_status,
                }
            )
        )
        current = self._version_for(device)
        beat = Heartbeat(ok=True, server_time=now, release=current)
        return Response(200, beat.model_dump(mode="json"))

    def _controller_work(self, request: Request, device: EdgeDevice) -> Response:
        link = device.controller if device.controller and device.controller.enabled else None
        return Response(200, ControllerWork(controller=link).model_dump(mode="json"))

    def _version_for(self, device: EdgeDevice) -> str | None:
        """The release this gate should run: its pilot if it has one, else the fleet release."""
        if self.releases is None:
            return None
        current = release_for(self.releases.list(), device.id)
        return current.version if current else None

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
            event = event.model_copy(update={"plate_kind": self._kind_of(event)})
            self.events.save(event)
            self._keep_backend_read(event)
            if self.pictures is not None and event.image_uri is not None:
                self.pictures.set_cache_control(event.image_uri, PICTURE_CACHE_CONTROL)
        return Response(200, self._accepted(event).model_dump(mode="json"))

    def _kind_of(self, event: EdgeEvent) -> PlateKind | None:
        """The colour layout of the plate in the capture's picture, None when it cannot be told."""
        box = self._plate_box(event)
        if box is None or event.image_uri is None:
            return None
        try:
            return plate_kind(self.store.read_bytes(event.image_uri), box)
        except FileNotFoundError:
            return None

    def _handover(self, request: Request, device: EdgeDevice, event_id: str) -> Response:
        report = HandoverReport.model_validate(request.body)
        event = self.events.get(event_id)
        if event is None or event.device_id != device.id:
            raise HttpError(404, f"unknown event {event_id!r}")
        self.events.save(event.model_copy(update={"handover": report}))
        return Response(200, {"ok": True})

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
            release_version=device.release_version,
            update_status=device.update_status,
            handover_status=device.handover_status,
            controller=view_of(device.controller),
            up_to_date=self._up_to_date(device),
            queue_depth=device.queue_depth,
            camera_status=device.camera_status,
            video=device.video,
            site=device.site,
            site_today=None
            if device.site is None
            else site_today(device.site, parse_time(self.clock())),
        )

    def _up_to_date(self, device: EdgeDevice) -> bool | None:
        current = self._version_for(device)
        return None if current is None else device.release_version == current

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

    def _save_controller(self, request: Request, device_id: str) -> Response:
        body = ControllerSave.model_validate(request.body)
        device = self._device_or_404(device_id)
        token = body.token or (device.controller.token if device.controller else None)
        if token is None:
            raise HttpError(422, "give the controller token")
        link = ControllerLink(enabled=body.enabled, url=body.url, token=token, side=body.side)
        saved = device.model_copy(update={"controller": link})
        self.devices.save(saved)
        return Response(200, self._view(saved).model_dump(mode="json"))

    def _update_device(self, request: Request, device_id: str) -> Response:
        body = DeviceUpdate.model_validate(request.body)
        changes = {
            name: getattr(body, name)
            for name in body.model_fields_set
            if getattr(body, name) is not None
        }
        if not changes:
            raise HttpError(422, "give a gate, a name, a video folder or a site to change")
        if len(changes.get("video", {})) > MAX_LABELS:
            raise HttpError(422, f"at most {MAX_LABELS} cameras")
        device = self._device_or_404(device_id).model_copy(update=changes)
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
        return hours, since.astimezone(timezone.utc).strftime(ISO_SECONDS)

    def _get_event(self, request: Request, event_id: str) -> Response:
        """One capture, with the ones before and after it in the list the person came from."""
        event = self.events.get(event_id)
        if event is None:
            raise HttpError(404, f"unknown capture {event_id!r}")
        if request.query.get("neighbours") == "0":  # a light read: no list is built
            alone = EventDetail(
                **self.event_view(event).model_dump(),
                previous_id=None,
                next_id=None,
                position=None,
                of=0,
            )
            return Response(200, alone.model_dump(mode="json"))
        selected, _, twins = self.select_events(request.query)
        ids = [e.id for e in selected]
        position = ids.index(event_id) if event_id in ids else None
        detail = EventDetail(
            **self.event_view(event, twins).model_dump(),
            previous_id=ids[position - 1] if position else None,
            next_id=ids[position + 1] if position is not None and position + 1 < len(ids) else None,
            position=None if position is None else position + 1,
            of=len(ids),
        )
        return Response(200, detail.model_dump(mode="json"))

    # --- checking a capture: the person's decision becomes a training image ------------------

    def _plate_box(self, event: EdgeEvent) -> Box | None:
        plates = [d for d in event.detections if d.class_id == _PLATE]
        return max(plates, key=lambda d: d.box.w * d.box.h).box if plates else None

    def _read_plate(self, event: EdgeEvent) -> EdgeEvent:
        """Ask the vision model what the plate says and keep the answer on the capture."""
        if self.proposer is None:
            raise HttpError(501, "this hub has no vision model set up")
        box = self._plate_box(event)
        if box is None:
            raise HttpError(409, "this capture has no plate box to read")
        if not event.image_uploaded or event.image_uri is None:
            raise HttpError(409, "the picture has not arrived yet")
        try:
            picture = plate_png(self.store.read_bytes(event.image_uri), box)
        except FileNotFoundError as error:
            raise HttpError(409, "the picture is missing from storage") from error
        except CropError as error:
            raise HttpError(409, str(error)) from error
        try:
            read = self.proposer.propose(picture)
        except ProposalError as error:
            logger.warning("vision model failed for capture %s: %s", event.id, error)
            raise HttpError(502, str(error)) from error
        proposal = PlateProposal(
            **read.model_dump(), model=self.proposer.model, proposed_at=self.clock()
        )
        # Read again: a person may have checked the capture while the model was thinking.
        fresh = self.events.get(event.id) or event
        saved = fresh.model_copy(update={"proposal": proposal})
        self.events.save(saved)
        return saved

    def _front_box(self, event: EdgeEvent, plate: Box) -> Box | None:
        """The vehicle front the plate sits on: the largest front box around the plate's centre."""
        fronts = [
            d.box
            for d in event.detections
            if d.class_id == _TRUCK_FRONT and centre_inside(plate, d.box)
        ]
        return max(fronts, key=lambda b: b.w * b.h) if fronts else None

    def _keep_backend_read(self, event: EdgeEvent) -> bool:
        """Remember digits the backend confirmed, with the plate and front boxes, as a training
        example. A picture kept before the front box was stored gets it now.

        Skipped when the picture or plate box is missing, or a person already typed the plate.
        """
        box = self._plate_box(event)
        if (
            self.records is None
            or box is None
            or not event.image_uploaded
            or not backend_confirms_digits(event)
        ):
            return False
        try:
            record = self._image_for(event, self.records)
        except HttpError:
            return False
        if record.plate_text is not None:
            return False
        front = self._front_box(event, box)
        changed = False
        if record.backend_digits is None:
            record.backend_digits = event.digits
            record.backend_plate = box
            changed = True
        if record.backend_front is None and front is not None:
            record.backend_front = front
            changed = True
        if changed:
            self.records.save(record)
        return changed

    def _keep_backend_reads(self, request: Request) -> Response:
        """Do the same for captures that arrived before this existed."""
        since = parse_time(self.clock()) - PROPOSAL_LOOKBACK
        events = self.events.list_since(since.astimezone(timezone.utc).strftime(ISO_SECONDS))
        kept = sum(self._keep_backend_read(e) for e in events if e.review is None)
        return Response(200, {"kept": kept})

    def _name_plate_kinds(self, request: Request) -> Response:
        """Name the plate colour of captures that arrived before the hub did it on arrival.

        A call does at most KIND_BATCH captures, newest first; call again until `left` is 0.
        """
        since = parse_time(self.clock()) - PROPOSAL_LOOKBACK
        events = self.events.list_since(since.astimezone(timezone.utc).strftime(ISO_SECONDS))
        waiting = [
            e
            for e in events
            if e.plate_kind is None and e.image_uploaded and self._plate_box(e) is not None
        ]
        waiting.sort(key=lambda e: e.captured_at, reverse=True)
        chosen = waiting[:KIND_BATCH]

        def one(event: EdgeEvent) -> bool:
            kind = self._kind_of(event)
            fresh = self.events.get(event.id) or event
            # "other" when the picture gives no plate, so the same capture is not tried again
            self.events.save(fresh.model_copy(update={"plate_kind": kind or "other"}))
            return kind is not None

        with ThreadPoolExecutor(max_workers=PROPOSAL_THREADS) as pool:
            named = sum(pool.map(one, chosen))
        return Response(200, {"named": named, "left": len(waiting) - len(chosen)})

    def _propose(self, request: Request, event_id: str) -> Response:
        event = self.events.get(event_id)
        if event is None:
            raise HttpError(404, f"unknown capture {event_id!r}")
        return Response(200, self.event_view(self._read_plate(event)).model_dump(mode="json"))

    def _propose_batch(self, request: Request) -> Response:
        """Read the newest captures that have a plate box, a picture and no suggestion yet."""
        body = ProposalBatchBody.model_validate(request.body or {})
        since = parse_time(self.clock()) - PROPOSAL_LOOKBACK
        waiting = [
            e
            for e in self.events.list_since(since.astimezone(timezone.utc).strftime(ISO_SECONDS))
            if e.proposal is None
            and e.review is None
            and e.image_uploaded
            and self._plate_box(e) is not None
        ]
        waiting.sort(key=lambda e: e.captured_at, reverse=True)
        chosen = waiting[: body.limit]

        def one(event: EdgeEvent) -> bool:
            try:
                self._read_plate(event)
            except HttpError:
                return False
            return True

        with ThreadPoolExecutor(max_workers=PROPOSAL_THREADS) as pool:
            done = list(pool.map(one, chosen))
        result = ProposalBatchResult(
            proposed=sum(done), failed=len(done) - sum(done), left=len(waiting) - len(chosen)
        )
        return Response(200, result.model_dump())

    def _capture_for_review(self, event_id: str) -> tuple[EdgeEvent, RecordRepository]:
        if self.records is None:
            raise HttpError(501, "this hub is not set up to keep reviewed captures")
        event = self.events.get(event_id)
        if event is None:
            raise HttpError(404, f"unknown capture {event_id!r}")
        return event, self.records

    def _review_capture(self, request: Request, event_id: str) -> Response:
        body = CaptureReviewBody.model_validate(request.body)
        event, records = self._capture_for_review(event_id)
        saved = self._apply_review(event, body.answer(), records, "gate")
        return Response(200, self.event_view(saved).model_dump(mode="json"))

    def _apply_review(
        self,
        event: EdgeEvent,
        answer: ReviewAnswer,
        records: RecordRepository,
        via: Literal["gate", "bulk"],
    ) -> EdgeEvent:
        """The gate door: the image may not exist yet, so it is written first, then the capture."""
        stored = records.get(image_id_for(event.image_uri)) if event.image_uri else None
        check_review(event, stored, answer)
        record = stored or self._image_for(event, records)
        now = self.clock()
        trace_event(record, event)
        apply_answer(record, answer, now)
        records.save(record)
        return self.write_capture_review(event, record, answer, now, via)

    def write_capture_review(
        self,
        event: EdgeEvent,
        record: ImageRecord,
        answer: ReviewAnswer,
        now: str,
        via: Literal["gate", "pictures", "bulk"],
    ) -> EdgeEvent:
        """Keep a person's decision on the capture, judged against what the device saw."""
        review = CaptureReview(
            outcome=outcome(event, answer),
            checked_at=now,
            plate=None if not answer.front or answer.plate_unreadable else answer.plate_text,
            near_enough=answer.near_enough,
            not_front_kind=answer.not_front_kind,
            image_id=record.id,
            via=via,
        )
        saved = event.model_copy(update={"review": review})
        self.events.save(saved)
        return saved

    def clear_capture_review(self, event: EdgeEvent) -> EdgeEvent:
        """The capture goes back to the queue, as if nobody had checked it."""
        saved = event.model_copy(update={"review": None})
        self.events.save(saved)
        return saved

    def _bulk_review(self, request: Request) -> Response:
        """Say "the read is right" or "not a front" for many captures; unfit ones are skipped."""
        body = BulkReviewBody.model_validate(request.body)
        if self.records is None:
            raise HttpError(501, "this hub is not set up to keep reviewed captures")
        records = self.records
        done, skipped = 0, []
        for event_id in dict.fromkeys(body.ids):
            event = self.events.get(event_id)
            if event is None:
                skipped.append(Skipped(id=event_id, reason="unknown capture"))
                continue
            decision = _bulk_decision(event, body.action, body.not_front_kind)
            if isinstance(decision, str):
                skipped.append(Skipped(id=event_id, reason=decision))
                continue
            try:
                self._apply_review(event, decision, records, "bulk")
            except HttpError as error:
                skipped.append(Skipped(id=event_id, reason=error.message))
                continue
            done += 1
        return Response(200, BulkReviewResult(done=done, skipped=skipped).model_dump(mode="json"))

    def _training_tally(self, request: Request) -> Response:
        since = parse_time(self.clock()) - timedelta(days=TALLY_DAYS)
        events = self.events.list_since(since.astimezone(timezone.utc).strftime(ISO_SECONDS))
        checks = [e.review.checked_at for e in events if e.review is not None]
        last = newest_training_job(self.jobs.list() if self.jobs else [])
        last_run = (last.started_at or last.created_at) if last else ""
        today = self.clock()[:10]
        everything = self.records.list() if self.records else []
        checked_reads = [
            e.review.outcome
            for e in events
            if e.review is not None
            and e.decision is EdgeDecision.READ
            and e.review.checked_at > last_run
            and e.review.outcome is not CaptureOutcome.UNREADABLE
        ]
        tally = TrainingTally(
            added_today=sum(c[:10] == today for c in checks),
            waiting=sum(
                r.status is ReviewStatus.REVIEWED
                and not (r.golden or r.exam)
                and (r.reviewed_at or "") > last_run
                for r in everything
            ),
            corrected=sum(
                o in (CaptureOutcome.CORRECTED, CaptureOutcome.NOT_FRONT) for o in checked_reads
            ),
            checked_read=len(checked_reads),
            front_negatives=negative_pool(everything),
            exam_images=sum(r.exam for r in everything),
            auto_train_min=self.auto_train_min,
        )
        return Response(200, tally.model_dump(mode="json"))

    def _undo_review(self, request: Request, event_id: str) -> Response:
        """Take a decision back: the capture returns to the queue and its image leaves training."""
        event, records = self._capture_for_review(event_id)
        if event.review is not None and event.review.image_id is not None:
            record = records.get(event.review.image_id)
            guard_exam(record)
            if record is not None:
                record.status = ReviewStatus.PROPOSED if record.proposals else ReviewStatus.NEW
                record.annotations = []
                record.plate_text, record.plate_unreadable = None, False
                record.background = False
                record.golden = False
                record.exam = False
                record.near_enough, record.not_front_kind = None, None
                record.reviewed_at = self.clock()
                records.save(record)
        event = self.clear_capture_review(event)
        return Response(200, self.event_view(event).model_dump(mode="json"))

    def _image_for(self, event: EdgeEvent, records: RecordRepository) -> ImageRecord:
        """The hub image for a capture's picture: the one the import already made, or a new one."""
        assert event.image_uri is not None
        image_id = image_id_for(event.image_uri)
        existing = records.get(image_id)
        if existing is not None:
            return existing
        try:
            width, height = jpeg_size(self.store.read_bytes(event.image_uri))
        except FileNotFoundError as error:
            raise HttpError(409, "the picture is missing from storage") from error
        except ValueError as error:
            raise HttpError(409, f"the picture cannot be read: {error}") from error
        name = event.image_uri.rsplit("/", 1)[-1]
        return ImageRecord(
            id=image_id,
            uri=event.image_uri,
            width=width,
            height=height,
            device=event.device_id,
            group=group_key(event.device_id, name),
        )

    def select_events(
        self, query: Mapping[str, str]
    ) -> tuple[list[EdgeEvent], EventCounts, dict[str, str]]:
        """The captures a list shows, in order, and how many each view holds."""
        spec = list_spec(query, parse_time(self.clock()), MAX_LIST_DAYS)
        if "exam" in query and query["exam"] != "1":
            raise HttpError(422, "exam must be 1")
        if query.get("exam") == "1":
            exam = (
                frozenset(r.id for r in self.records.list() if r.exam)
                if self.records
                else frozenset()
            )
            spec = replace(spec, only_images=exam)
        found = self._filtered(spec)
        ordered = _sorted(found.events, query.get("sort", "newest"), query.get("seed", ""))
        return ordered, found.counts, found.twins

    def window_events(self, query: Mapping[str, str]) -> list[EdgeEvent]:
        """Every capture the window and the filters in `query` keep, in no particular order."""
        spec = list_spec(query, parse_time(self.clock()), MAX_LIST_DAYS)
        return self._filtered(spec).events

    def _filtered(self, spec: FilterSpec) -> Filtered:
        start, end = read_bounds(spec)
        try:
            read = self.events.list_between(start, end, EVENT_CAP)
        except TooManyEvents as error:
            raise HttpError(422, str(error)) from error
        return apply_filters(read, spec)

    def _list_events(self, request: Request) -> Response:
        events, counts, twins = self.select_events(request.query)
        try:
            limit = int(request.query.get("limit", str(MAX_EVENT_PAGE)))
            offset = int(request.query.get("offset", "0"))
        except ValueError as error:
            raise HttpError(422, "limit and offset must be whole numbers") from error
        if not 1 <= limit <= MAX_EVENT_PAGE or offset < 0:
            raise HttpError(422, f"limit must be 1 to {MAX_EVENT_PAGE} and offset not negative")
        known = {r.id: r for r in self.records.list()} if self.records else {}
        with ThreadPoolExecutor(max_workers=SIGNING_THREADS) as pool:
            items = list(
                pool.map(
                    lambda e: self.event_view(e, twins, known), events[offset : offset + limit]
                )
            )
        page = EventPage(items=items, total=len(events), counts=counts)
        return Response(200, page.model_dump(mode="json"))

    def event_view(
        self,
        event: EdgeEvent,
        twins: Mapping[str, str] | None = None,
        known: Mapping[str, ImageRecord] | None = None,
    ) -> EventView:
        link = None
        image: ImageRecord | None = None
        if event.image_uploaded and event.image_uri is not None:
            link = self.url_signer.sign(event.image_uri)
            image_id = image_id_for(event.image_uri)
            if known is not None:
                image = known.get(image_id)
            elif self.records is not None:
                image = self.records.get(image_id)
        return EventView(
            **event.model_dump(),
            image_url=link,
            reasons=look_reasons(event),
            twin_of=(twins or {}).get(event.id),
            image_id=image.id if image else None,
            exam=bool(image and image.exam),
            golden=bool(image and image.golden),
        )

    def _analytics(self, request: Request) -> Response:
        now = parse_time(self.clock())
        try:
            result = build_analytics(
                analytics_spec(request.query, now), now, self.events, self.devices
            )
        except TooManyEvents as error:
            raise HttpError(422, str(error)) from error
        return Response(200, result.model_dump(mode="json"))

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
            timed = [e.timings for e in mine if e.timings is not None]
            outcomes = Counter(e.verification.status for e in mine if e.verification is not None)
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
                    needs_look=sum(bool(look_reasons(e)) for e in mine),
                    checked=sum(e.review is not None for e in mine),
                    right=_right(mine),
                    last_event_at=mine[0].captured_at if mine else None,
                    mean_vehicle_ms=_mean(t.vehicle_ms for t in timed),
                    mean_plate_ms=_mean(t.plate_ms for t in timed),
                    mean_ocr_ms=_mean(t.ocr_ms for t in timed),
                    mean_backend_ms=_mean(t.backend_ms for t in timed),
                    mean_total_ms=_mean(t.total_ms for t in timed),
                    slowest_total_ms=max(
                        (t.total_ms for t in timed if t.total_ms is not None),
                        default=None,
                    ),
                    verified=outcomes[VerificationStatus.VERIFIED],
                    not_found=outcomes[VerificationStatus.NOT_FOUND],
                    backend_problems=(
                        outcomes[VerificationStatus.ERROR] + outcomes[VerificationStatus.REJECTED]
                    ),
                    unsent_pictures=sum(not e.image_uploaded for e in mine),
                    median_plate_width_px=_median(e.plate_width_px for e in mine),
                    by_version=_by_version(mine),
                )
            )
        totals = Counter(e.decision.value for e in events)
        stats = EdgeStats(
            hours=hours,
            events=len(events),
            by_decision=dict(totals),
            devices=rows,
            releases=_by_release(events),
        )
        return Response(200, stats.model_dump(mode="json"))
