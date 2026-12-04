"""Combine several detectors (for example the plate model and the truck-front model) into one."""

from __future__ import annotations

from collections.abc import Sequence

from anpr_core.labels import Annotation
from anpr_core.ports import Detector


class CompositeDetector:
    """Runs every detector on the image and returns all their boxes together."""

    def __init__(self, detectors: Sequence[Detector]) -> None:
        if not detectors:
            raise ValueError("a composite detector needs at least one detector")
        self._detectors = tuple(detectors)

    def detect(self, image: bytes) -> list[Annotation]:
        return [box for detector in self._detectors for box in detector.detect(image)]
