"""What flows through the device: frames in, observations per frame, one judgement per pass."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import datetime

from anpr_core.edge import EdgeDecision, FrameRead
from anpr_core.labels import Annotation
from PIL import Image


@dataclass(frozen=True)
class Frame:
    camera_id: str
    image: Image.Image
    captured_at: datetime  # timezone aware


@dataclass(frozen=True)
class PlateRead:
    digits: str
    confidence: float
    letters: str | None = None  # the letter reader is not on the device yet


@dataclass(frozen=True)
class StageTimes:
    """Milliseconds each step took for one frame. None: the step did not run."""

    vehicle_ms: int | None = None
    plate_ms: int | None = None
    ocr_ms: int | None = None


@dataclass(frozen=True)
class Observation:
    """What one frame showed: the nearest vehicle front, its plate and what was read from it."""

    camera_id: str
    captured_at: datetime
    frame: Image.Image
    detections: tuple[Annotation, ...]  # the nearest vehicle front and the plate on it
    vehicle_area: float
    other_vehicles: int
    plate_seen: bool
    read: PlateRead | None
    plate_sharpness: float | None
    processing_ms: int
    stages: StageTimes = field(default_factory=StageTimes)
    models: Mapping[str, str] = field(default_factory=dict)  # task -> model id that judged it
    release_version: str = ""

    @property
    def score(self) -> float:
        """How good this frame is to keep: a confident read of a sharp plate, else a big vehicle."""
        if self.read is not None:
            return self.read.confidence * (self.plate_sharpness or 0.1) + 1.0
        return self.vehicle_area


@dataclass(frozen=True)
class Judgement:
    """The edge's verdict on one vehicle pass, with the picture it is based on."""

    camera_id: str
    captured_at: datetime
    decision: EdgeDecision
    detections: tuple[Annotation, ...]
    vehicle_area: float
    digits: str | None
    letters: str | None
    ocr_confidence: float | None
    plate_sharpness: float | None
    frames_seen: int
    agreeing_frames: int
    other_vehicles: int
    latency_ms: int
    image: Image.Image
    stages: StageTimes = field(default_factory=StageTimes)
    models: Mapping[str, str] = field(default_factory=dict)
    release_version: str = ""
    frames: tuple[FrameRead, ...] = ()  # what the reader said about each frame of the pass
