"""One frame in, what it shows out: vehicle front, plate, plate read. No I/O, easy to test."""

from __future__ import annotations

import logging
import time
from collections.abc import Callable, Mapping
from typing import Protocol

from anpr_core.front_rules import (
    MIN_READABLE_FRONT_AREA,
    PLATE,
    TRUCK_FRONT,
    accept_front,
    plates_on_trucks,
)
from anpr_core.labels import Annotation
from anpr_ml.dataset import DatasetError
from anpr_ml.ocr_dataset import cut_plate_from_image, edge_strength
from PIL import Image

from anpr_edge.types import Frame, Observation, PlateRead, StageTimes

logger = logging.getLogger(__name__)


class ImageDetector(Protocol):
    """Finds objects in a decoded frame. Boxes use the hub's class ids."""

    def detect_image(self, picture: Image.Image) -> list[Annotation]: ...


class PlateReader(Protocol):
    """Reads one plate picture (192 x 64). None when nothing could be read."""

    def read(self, plate: Image.Image) -> PlateRead | None: ...


class FramePipeline:
    def __init__(
        self,
        vehicles: ImageDetector,
        plates: ImageDetector,
        reader: PlateReader,
        *,
        timer: Callable[[], float] = time.perf_counter,
        models: Mapping[str, str] | None = None,
        release_version: str = "",
        min_front_area: float = MIN_READABLE_FRONT_AREA,
    ) -> None:
        self._min_front_area = min_front_area
        self._vehicles = vehicles
        self._plates = plates
        self._reader = reader
        self._timer = timer
        self.models: Mapping[str, str] = dict(models or {})  # what this pipeline is made of
        self.release_version = release_version

    def warm_up(self) -> None:
        """Run every model once on a blank picture. The first real run is much slower (kernels
        are built, memory is allocated), which would make the first vehicle after a restart look
        slow in the hub's timings."""
        blank = Image.new("RGB", (640, 480))
        self._vehicles.detect_image(blank)
        self._plates.detect_image(blank)
        self._reader.read(Image.new("RGB", (192, 64)))

    def observe(self, frame: Frame) -> Observation | None:
        """None when no vehicle front is in view (or it is too far away to count)."""
        started = self._timer()
        vehicles = self._vehicles.detect_image(frame.image)
        after_vehicles = self._timer()
        trucks = sum(box.class_id == TRUCK_FRONT for box in vehicles)
        # the same rules the hub applies when it labels: the nearest vehicle only, its plate only
        front = accept_front(
            vehicles, threshold=0.0, min_area=self._min_front_area
        )  # the detector applied its own floor
        if front is None:
            return None  # no front kept: the plate finder, the reader and the backend never run
        nearest = [front]
        plates = self._plates.detect_image(frame.image)
        after_plates = self._timer()
        kept = plates_on_trucks([*nearest, *plates], best_plate_only=True)
        truck = next(box for box in kept if box.class_id == TRUCK_FRONT)
        plate = next((box for box in kept if box.class_id == PLATE), None)
        read: PlateRead | None = None
        sharpness: float | None = None
        ocr_ms: int | None = None
        if plate is not None:
            try:
                crop = cut_plate_from_image(frame.image, plate.box)
            except DatasetError as error:
                logger.info("plate too small to read: %s", error)
            else:
                sharpness = edge_strength(crop)
                reading_from = self._timer()
                read = self._reader.read(crop)
                ocr_ms = _ms(reading_from, self._timer())
        return Observation(
            camera_id=frame.camera_id,
            captured_at=frame.captured_at,
            frame=frame.image,
            detections=tuple(kept),
            vehicle_area=truck.box.w * truck.box.h,
            other_vehicles=max(0, trucks - 1),
            plate_seen=plate is not None,
            read=read,
            plate_sharpness=sharpness,
            models=self.models,
            release_version=self.release_version,
            processing_ms=_ms(started, self._timer()),
            stages=StageTimes(
                vehicle_ms=_ms(started, after_vehicles),
                plate_ms=_ms(after_vehicles, after_plates),
                ocr_ms=ocr_ms,
            ),
        )


def _ms(start: float, end: float) -> int:
    return round((end - start) * 1000)
