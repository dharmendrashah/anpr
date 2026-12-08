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

from anpr_core.labels import Annotation
from pydantic import BaseModel, ConfigDict, Field

# Anchored: a pydantic `pattern` matches anywhere in the text, so without ^ and $ "../x" would pass.
ID_PATTERN = r"^[A-Za-z0-9_-]{1,64}$"
ONLINE_WITHIN = timedelta(minutes=3)  # a device that has not been heard from for longer is stale


class EdgeDecision(str, Enum):
    READ = "read"  # a vehicle front and a plate were found and the plate was read with confidence
    HELD = "held"  # a plate was found but the read was not confident enough to be used
    NO_PLATE = "no_plate"  # a vehicle front was found but no plate on it


def new_device_token() -> str:
    """A secret the device presents on every call. Shown once; only its hash is stored."""
    return secrets.token_urlsafe(32)


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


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
    queue_depth: int | None = None  # events waiting on the device to be sent
    camera_status: dict[str, str] = Field(default_factory=dict)  # camera id -> "ok" or a problem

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
    frames_seen: int = Field(default=1, ge=1)  # frames of this pass the device looked at
    agreeing_frames: int = Field(default=1, ge=0)  # of those, how many read the same digits
    other_vehicles: int = Field(default=0, ge=0)  # vehicles in view that were not the nearest
    latency_ms: int | None = Field(default=None, ge=0)  # from the best frame to the judgement
    models: dict[str, str] = Field(default_factory=dict)  # task -> model id used for this event
    software_version: str = Field(default="", max_length=64)
    image_uri: str | None = None  # the vehicle frame in the hub bucket
    image_uploaded: bool = False  # the device confirmed it sent the picture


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
