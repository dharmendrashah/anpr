"""Fakes for the edge tests: detectors, a reader, frames and a clock."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime, timedelta, timezone

from anpr_core.boxes import Box
from anpr_core.front_rules import PLATE, TRUCK_FRONT
from anpr_core.labels import Annotation
from anpr_edge.types import Frame, PlateRead
from PIL import Image, ImageDraw

T0 = datetime(2026, 12, 9, 10, 0, 0, tzinfo=timezone.utc)


def at(seconds: float) -> datetime:
    return T0 + timedelta(seconds=seconds)


def box(class_id: int, cx: float, cy: float, w: float, h: float, conf: float = 0.9) -> Annotation:
    return Annotation(
        class_id=class_id, box=Box(cx=cx, cy=cy, w=w, h=h), confidence=conf, origin="ai"
    )


# A truck front near the camera with its plate on it: the usual good frame.
NEAR_TRUCK = box(TRUCK_FRONT, 0.55, 0.45, 0.5, 0.5, 0.95)  # a quarter of the frame
ITS_PLATE = box(PLATE, 0.55, 0.60, 0.12, 0.05, 0.9)
FAR_TRUCK = box(TRUCK_FRONT, 0.15, 0.40, 0.08, 0.12, 0.9)  # under 3% of the frame
KERB_MARK = box(PLATE, 0.92, 0.80, 0.06, 0.04, 0.8)


def picture(width: int = 640, height: int = 480) -> Image.Image:
    image = Image.new("RGB", (width, height), (90, 95, 100))
    draw = ImageDraw.Draw(image)
    for x in range(310, 420, 14):  # bold strokes where the plate is, so its sharpness is real
        draw.rectangle((x, 280, x + 6, 310), fill=(240, 240, 240))
    return image


def frame(seconds: float = 0.0, camera: str = "cam-1") -> Frame:
    return Frame(camera_id=camera, image=picture(), captured_at=at(seconds))


class FakeDetector:
    """Returns the boxes it was given; `script` lets each call answer differently."""

    def __init__(
        self, *boxes: Annotation, script: Sequence[Sequence[Annotation]] | None = None
    ) -> None:
        self._boxes = list(boxes)
        self._script = [list(s) for s in script] if script is not None else None
        self.calls = 0

    def detect_image(self, picture: Image.Image) -> list[Annotation]:
        self.calls += 1
        if self._script is not None:
            return list(self._script[min(self.calls - 1, len(self._script) - 1)])
        return list(self._boxes)


class FakeReader:
    def __init__(self, *reads: PlateRead | None) -> None:
        self._reads = list(reads)
        self.calls = 0

    def read(self, plate: Image.Image) -> PlateRead | None:
        self.calls += 1
        return self._reads[min(self.calls - 1, len(self._reads) - 1)] if self._reads else None


class FakeTimer:
    """Each call advances 25 ms, so a frame always measures 25 ms."""

    def __init__(self) -> None:
        self._now = 0.0

    def __call__(self) -> float:
        self._now += 0.025
        return self._now
