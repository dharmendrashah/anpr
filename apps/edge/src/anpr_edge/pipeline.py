"""One frame in, what it shows out: vehicle front, plate, plate read. No I/O, easy to test."""

from __future__ import annotations

import logging
import time
from collections.abc import Callable
from typing import Protocol

from anpr_core.front_rules import (
    PLATE,
    TRUCK_FRONT,
    has_truck_front,
    keep_nearest_vehicle,
    plates_on_trucks,
)
from anpr_core.labels import Annotation
from anpr_ml.dataset import DatasetError
from anpr_ml.ocr_dataset import cut_plate_from_image, edge_strength
from PIL import Image

from anpr_edge.types import Frame, Observation, PlateRead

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
    ) -> None:
        self._vehicles = vehicles
        self._plates = plates
        self._reader = reader
        self._timer = timer

    def observe(self, frame: Frame) -> Observation | None:
        """None when no vehicle front is in view (or it is too far away to count)."""
        started = self._timer()
        found = [*self._vehicles.detect_image(frame.image), *self._plates.detect_image(frame.image)]
        trucks = sum(box.class_id == TRUCK_FRONT for box in found)
        # the same rules the hub applies when it labels: the nearest vehicle only, its plate only
        kept = plates_on_trucks(keep_nearest_vehicle(found), best_plate_only=True)
        if not has_truck_front(kept):
            return None
        truck = next(box for box in kept if box.class_id == TRUCK_FRONT)
        plate = next((box for box in kept if box.class_id == PLATE), None)
        read: PlateRead | None = None
        sharpness: float | None = None
        if plate is not None:
            try:
                crop = cut_plate_from_image(frame.image, plate.box)
            except DatasetError as error:
                logger.info("plate too small to read: %s", error)
            else:
                sharpness = edge_strength(crop)
                read = self._reader.read(crop)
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
            processing_ms=int((self._timer() - started) * 1000),
        )
