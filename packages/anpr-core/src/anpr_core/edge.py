"""The edge devices at the gates and what they report to the hub.

An edge device watches a camera, finds the vehicle front, reads its plate and sends the judgement
here, with its own identity, so we can see how the models behave on the real gates and train them.
"""

from __future__ import annotations

import hashlib
import re
import secrets
from datetime import datetime, timedelta, timezone
from enum import Enum
from typing import Literal

from anpr_core.controller import ControllerLink, HandoverReport
from anpr_core.labels import Annotation
from anpr_core.records import DIGITS_PATTERN, NotFrontKind
from anpr_core.site import Site
from pydantic import BaseModel, ConfigDict, Field, field_validator

# Anchored: a pydantic `pattern` matches anywhere in the text, so without ^ and $ "../x" would pass.
ID_PATTERN = r"^[A-Za-z0-9_-]{1,64}$"
ONLINE_WITHIN = timedelta(minutes=3)  # a device that has not been heard from for longer is stale
MAX_FRAMES = (
    30  # frame reads one pass reports: a vehicle in view for ten seconds at 3 frames a second
)
MAX_LABELS = 12  # short maps a device sends (models in use, camera status)

# The colour layout of a plate, estimated by the hub from the picture. Red is the usual Omani
# plate. Green (public transport), green with a white body (a strip on top) and white (UAE style)
# are rare, and the digit reader has too few typed examples of them (doc 37).
PlateKind = Literal["red", "green", "green_strip", "white", "other"]
RARE_PLATE_KINDS: tuple[PlateKind, ...] = ("green", "green_strip", "white")


class EdgeDecision(str, Enum):
    READ = "read"  # a vehicle front and a plate were found and the plate was read with confidence
    HELD = "held"  # a plate was found but the read was not confident enough to be used
    NO_PLATE = "no_plate"  # a vehicle front was found but no plate on it


class VerificationStatus(str, Enum):
    VERIFIED = "verified"  # the backend found a vehicle for the plate (see `match_type`)
    NOT_FOUND = "not_found"  # the backend answered, but knows no such vehicle
    REJECTED = "rejected"  # the backend refused the request itself (for example no digits)
    ERROR = "error"  # no usable answer: timeout, network, server fault, bad login
    SKIPPED = "skipped"  # not asked: nothing was read, the read was held, or it is switched off


class CaptureOutcome(str, Enum):
    """What a person decided about a capture."""

    RIGHT = "right"  # the vehicle front, the plate box and the read were all correct
    CORRECTED = "corrected"  # the boxes or the plate text were fixed
    NOT_FRONT = "not_front"  # the rear or side of a vehicle: a lesson in what to ignore
    UNREADABLE = "unreadable"  # a front, but the plate cannot be read


class ProposedRead(BaseModel):
    """What a vision model says a plate reads. A suggestion for a person, never a label."""

    model_config = ConfigDict(extra="forbid")

    digits: str | None = Field(default=None, pattern=DIGITS_PATTERN)
    letters: str | None = Field(default=None, pattern=r"^[A-Z]{1,3}$")
    readable: bool
    confidence: float = Field(ge=0.0, le=1.0)


class PlateProposal(ProposedRead):
    model: str  # the vision model that read it
    proposed_at: str


class CaptureReview(BaseModel):
    """A person's decision on one capture, and the training image it became."""

    model_config = ConfigDict(extra="forbid")

    outcome: CaptureOutcome
    checked_at: str
    plate: str | None = None  # what the person typed (a correction or a confirmation)
    # Whether the vehicle was close enough to the gate to read. None: not asked (a bulk check or an
    # older check). Lets the "far away" size limit be tested against what people say.
    near_enough: bool | None = None
    # What a not-front shows. None: not asked (a bulk check, an older check, or a front).
    not_front_kind: NotFrontKind | None = None
    image_id: str | None = None  # the hub image the capture was adopted as
    # Where the person checked it. None (older checks) counts as the gate list.
    via: Literal["gate", "pictures", "bulk"] | None = None


# A capture needs a person when any of these is true. One rule, used by every list and count.
SMALL_VEHICLE_AREA = 0.08  # a front under this share of the frame is usually a truck far away
FRAMES_AGREE_SHARE = 0.6  # fewer agreeing frames than this share of those seen: the read wobbles
MIN_FRAMES_TO_JUDGE = 3

LOOK_REASONS = (
    "held",
    "no_plate",
    "backend_not_found",
    "backend_partial",
    "backend_failed",
    "small_vehicle",
    "frames_disagree",
    "rare_plate",
)


def look_reasons(event: EdgeEvent) -> list[str]:
    """Why a person should look at this capture. Empty when it needs nobody.

    A capture the backend confirmed needs nobody: its plate is verified and it trains as it is.
    One the backend only matched in part went to the controller, but it does not train until a
    person has looked at it.
    """
    if event.review is not None or backend_confirms_digits(event):
        return []
    reasons: list[str] = []
    if event.decision is EdgeDecision.HELD:
        reasons.append("held")
    if event.decision is EdgeDecision.NO_PLATE:
        reasons.append("no_plate")
    if event.verification is not None and event.verification.status is VerificationStatus.NOT_FOUND:
        reasons.append("backend_not_found")
    if event.verification is not None and event.verification.status is VerificationStatus.VERIFIED:
        reasons.append("backend_partial")  # found, but not an exact match (an exact one returned)
    if event.verification is not None and event.verification.status in (
        VerificationStatus.REJECTED,
        VerificationStatus.ERROR,
    ):
        reasons.append("backend_failed")
    if event.vehicle_area is not None and event.vehicle_area < SMALL_VEHICLE_AREA:
        reasons.append("small_vehicle")
    if not backend_confirms_digits(event) and _frames_disagree(event):
        reasons.append("frames_disagree")
    if event.plate_kind in RARE_PLATE_KINDS:
        reasons.append("rare_plate")  # a person types it: the reader has few like it to learn from
    return reasons


def confirms_digits(check: Verification | None, digits: str | None) -> bool:
    """The backend found a vehicle for exactly these digits, so the read is right to act on."""
    return (
        check is not None
        and check.status is VerificationStatus.VERIFIED
        and check.match_type == "ALL_DIGITS"
        and digits is not None
        and check.matched_value == digits
    )


def backend_confirms_digits(event: EdgeEvent) -> bool:
    return confirms_digits(event.verification, event.digits)


def _frames_disagree(event: EdgeEvent) -> bool:
    """A far, smeared first half of the pass reads wrongly even when the sharp half is certain,
    so with per-frame sharpness only the sharpest half is judged; without it, all frames."""
    sharp = sorted(
        (f for f in event.frames if f.sharpness is not None),
        key=lambda f: f.sharpness or 0.0,
        reverse=True,
    )
    if len(sharp) >= MIN_FRAMES_TO_JUDGE:
        best = sharp[: max(MIN_FRAMES_TO_JUDGE, len(sharp) // 2)]
        agreeing = sum(1 for f in best if f.digits == event.digits)
        return agreeing < len(best) * FRAMES_AGREE_SHARE
    return (
        event.frames_seen >= MIN_FRAMES_TO_JUDGE
        and event.agreeing_frames < event.frames_seen * FRAMES_AGREE_SHARE
    )


class FrameRead(BaseModel):
    """What the reader said about one frame of a pass. The pass keeps them so a rule for when to
    accept a plate can be tested later on the frames the device really saw."""

    model_config = ConfigDict(extra="forbid")

    t_ms: int = Field(ge=0, le=600_000)  # milliseconds since the first frame of the pass
    digits: str | None = Field(default=None, pattern=DIGITS_PATTERN)  # None: no read
    confidence: float | None = Field(default=None, ge=0.0, le=1.0)
    sharpness: float | None = Field(default=None, ge=0.0, le=50.0)  # edge strength of the plate
    # Share of the frame the kept front covered. Logged to study which fronts are far or false.
    front_area: float | None = Field(default=None, ge=0.0, le=1.0)


class Timings(BaseModel):
    """Where the time went for one vehicle, in milliseconds. None means that step did not run.

    `total_ms` is the vehicle-detection, plate-detection and reading time of the best frame plus
    the backend call. It does not include the seconds spent waiting for the vehicle to leave.
    """

    model_config = ConfigDict(extra="forbid")

    vehicle_ms: int | None = Field(default=None, ge=0, le=600_000)
    plate_ms: int | None = Field(default=None, ge=0, le=600_000)
    ocr_ms: int | None = Field(default=None, ge=0, le=600_000)
    backend_ms: int | None = Field(default=None, ge=0, le=600_000)
    total_ms: int | None = Field(default=None, ge=0, le=1_200_000)


class Verification(BaseModel):
    """What the backend said about the plate the device read. A weak hint, never a label."""

    model_config = ConfigDict(extra="forbid")

    status: VerificationStatus
    queried: str | None = Field(default=None, max_length=16)  # the plate text that was sent
    match_type: str | None = Field(default=None, max_length=40)  # e.g. FULL_VEHICLE_NUMBER
    matched_value: str | None = Field(default=None, max_length=40)
    next_action: str | None = Field(default=None, max_length=80)
    http_status: int | None = Field(default=None, ge=100, le=599)
    message: str | None = Field(default=None, max_length=200)  # why it failed or was skipped


def new_device_token() -> str:
    """A secret the device presents on every call. Shown once; only its hash is stored."""
    return secrets.token_urlsafe(32)


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


VIDEO_FOLDER = r"^[A-Za-z0-9_-][A-Za-z0-9._-]*(/[A-Za-z0-9_-][A-Za-z0-9._-]*){0,3}$"


class VideoSource(BaseModel):
    """Where one camera's recordings are kept, and how far its recorder clock is off ours."""

    model_config = ConfigDict(extra="forbid")

    folder: str = Field(pattern=VIDEO_FOLDER, max_length=120)  # for example "wb02/172.19.22.16"
    nudge_seconds: int = Field(default=0, ge=-3600, le=3600)  # added to a capture's time


class EdgeDevice(BaseModel):
    """One gate's device. `id` is what the device calls itself, `gate` is where it stands."""

    model_config = ConfigDict(validate_assignment=True)

    id: str = Field(pattern=ID_PATTERN)
    gate: str = Field(min_length=1, max_length=64)
    name: str = Field(default="", max_length=120)
    created_at: str
    token_hash: str
    enabled: bool = True
    last_seen_at: str | None = None
    software_version: str | None = None
    models: dict[str, str] = Field(default_factory=dict)  # task -> model id in use on the device
    release_version: str | None = None  # the model release the device runs
    update_status: str | None = None  # how the last attempt to update the models went
    handover_status: str | None = None  # how the last hand-over to the hardware controller went
    controller: ControllerLink | None = None  # the hardware controller this gate hands vehicles to
    queue_depth: int | None = None  # events waiting on the device to be sent
    camera_status: dict[str, str] = Field(default_factory=dict)  # camera id -> "ok" or a problem
    video: dict[str, VideoSource] = Field(default_factory=dict)  # camera id -> its recordings
    site: Site | None = None  # the gate's time zone and place

    def is_online(self, now: str) -> bool:
        if self.last_seen_at is None:
            return False
        return parse_time(now) - parse_time(self.last_seen_at) <= ONLINE_WITHIN


class EdgeEvent(BaseModel):
    """One vehicle pass, as judged by the device."""

    model_config = ConfigDict(validate_assignment=True)

    id: str = Field(pattern=ID_PATTERN)  # made by the device: the same id is never stored twice
    device_id: str
    gate: str
    camera_id: str = Field(min_length=1, max_length=64)
    captured_at: str  # ISO 8601, the device's clock
    received_at: str | None = None
    decision: EdgeDecision
    detections: list[Annotation] = Field(default_factory=list)  # the vehicle front and plate boxes
    vehicle_area: float | None = Field(default=None, ge=0.0, le=1.0)  # share of the frame
    digits: str | None = None
    letters: str | None = None
    ocr_confidence: float | None = Field(default=None, ge=0.0, le=1.0)
    plate_sharpness: float | None = None  # edge strength of the plate crop; low means blurred
    plate_width_px: int | None = Field(default=None, ge=0, le=20_000)  # the plate box in pixels
    settings_version: int | None = Field(default=None, ge=0)  # the camera settings version in force
    frames_seen: int = Field(default=1, ge=1)  # frames of this pass the device looked at
    agreeing_frames: int = Field(default=1, ge=0)  # of those, how many read the same digits
    other_vehicles: int = Field(default=0, ge=0)  # vehicles in view that were not the nearest
    latency_ms: int | None = Field(default=None, ge=0)  # from the best frame to the judgement
    timings: Timings | None = None
    verification: Verification | None = None
    handover: HandoverReport | None = None  # what the hardware controller did; none while pending
    frames: list[FrameRead] = Field(default_factory=list, max_length=MAX_FRAMES)  # per frame reads
    models: dict[str, str] = Field(default_factory=dict)  # task -> model id used for this event
    software_version: str = Field(default="", max_length=64)
    release_version: str = Field(default="", max_length=16)  # the model release in use
    image_uri: str | None = None  # the vehicle frame in the hub bucket
    image_uploaded: bool = False  # the device confirmed it sent the picture
    plate_kind: PlateKind | None = None  # set by the hub from the picture; None: not looked at
    review: CaptureReview | None = None  # set when a person has checked it
    proposal: PlateProposal | None = None  # a vision model's read, shown to the person who types


def parse_time(value: str) -> datetime:
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)


def image_uri_for(bucket: str, event: EdgeEvent) -> str:
    """Where the event's picture is stored, named like the device images the rest of the hub reads.

    The folder is `images/edge/<device>/<date>/` and the name is `YYYYMMDD_HHMMSS_micro_<read>_
    vehicle.jpg`, so the usual import finds it and the review screen offers the device's read as
    the starting point.
    """
    when = parse_time(event.captured_at).astimezone(timezone.utc)
    read = (
        f"{event.digits or ''}{event.letters or ''}"
        or "x" + re.sub(r"[^A-Za-z0-9]", "", event.id)[:8]
    )
    name = f"{when:%Y%m%d_%H%M%S}_{when.microsecond:06d}_{read}_vehicle.jpg"
    return f"gs://{bucket}/images/edge/{event.device_id}/{when:%Y-%m-%d}/{name}"


# --- what a device sends: defined once here so the device and the hub cannot drift apart ----


def _short_map(value: dict[str, str]) -> dict[str, str]:
    if len(value) > MAX_LABELS or any(len(k) > 64 or len(v) > 120 for k, v in value.items()):
        raise ValueError("too many or too long entries")
    return value


class HeartbeatIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    software_version: str = Field(default="", max_length=64)
    models: dict[str, str] = Field(default_factory=dict)
    release_version: str = Field(default="", max_length=16)
    update_status: str = Field(default="", max_length=200)
    handover_status: str = Field(default="", max_length=200)
    queue_depth: int | None = Field(default=None, ge=0)
    camera_status: dict[str, str] = Field(default_factory=dict)

    _short_models = field_validator("models")(_short_map)
    _short_cameras = field_validator("camera_status")(_short_map)


class EventIn(BaseModel):
    """One vehicle pass as the device reports it. Device and gate come from its login."""

    model_config = ConfigDict(extra="forbid")

    id: str = Field(pattern=ID_PATTERN)
    camera_id: str = Field(min_length=1, max_length=64)
    captured_at: str
    decision: EdgeDecision
    detections: list[Annotation] = Field(default_factory=list, max_length=12)
    vehicle_area: float | None = Field(default=None, ge=0.0, le=1.0)
    digits: str | None = Field(default=None, pattern=DIGITS_PATTERN)
    letters: str | None = Field(default=None, pattern=r"^[A-Z]{1,3}$")
    ocr_confidence: float | None = Field(default=None, ge=0.0, le=1.0)
    plate_sharpness: float | None = Field(default=None, ge=0.0, le=50.0)
    plate_width_px: int | None = Field(default=None, ge=0, le=20_000)
    settings_version: int | None = Field(default=None, ge=0)
    frames_seen: int = Field(default=1, ge=1, le=10_000)
    agreeing_frames: int = Field(default=1, ge=0, le=10_000)
    other_vehicles: int = Field(default=0, ge=0, le=100)
    latency_ms: int | None = Field(default=None, ge=0, le=600_000)
    timings: Timings | None = None
    verification: Verification | None = None
    handover: HandoverReport | None = None  # known at once only when it was not sent
    frames: list[FrameRead] = Field(default_factory=list, max_length=MAX_FRAMES)
    models: dict[str, str] = Field(default_factory=dict)
    software_version: str = Field(default="", max_length=64)
    release_version: str = Field(default="", max_length=16)

    _short_models = field_validator("models")(_short_map)

    @field_validator("captured_at")
    @classmethod
    def _is_a_time(cls, value: str) -> str:
        parse_time(value)
        return value
