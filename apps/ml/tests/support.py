"""Shared fakes for the job and CLI tests: services with in-memory storage and a fake model."""

from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from anpr_core.boxes import Box
from anpr_core.fakes import (
    MemoryJobRepository,
    MemoryModelRepository,
    MemoryObjectStore,
    MemoryRecordRepository,
)
from anpr_core.front_rules import TRUCK_FRONT
from anpr_core.labels import Annotation
from anpr_core.models import ModelStatus
from anpr_core.ports import Detector
from anpr_core.registry import register_model
from anpr_core.tasks import HUB_CLASSES, TASKS, Task
from anpr_ml.handlers import Services
from PIL import Image

NOW = "2026-12-04T20:00:00Z"
PLATE_ID = HUB_CLASSES.id_of("plate")


# The quality the fake model reports, by the weights it was loaded from.
QUALITY = {b"champion": 0.60, b"trained": 0.70}


class _Vector:
    def __init__(self, values: list[float]) -> None:
        self._values = values

    def tolist(self) -> list[float]:
        return self._values


class _Matrix:
    def __init__(self, values: list[list[float]]) -> None:
        self._values = values

    def tolist(self) -> list[list[float]]:
        return self._values


class _BoxMetrics:
    def __init__(self, quality: float) -> None:
        self.map50 = min(1.0, quality + 0.2)
        self.map = quality
        self.maps = _Vector([quality])


class _ValResult:
    def __init__(self, quality: float) -> None:
        self.box = _BoxMetrics(quality)


class _NoBoxes:
    xyxy = _Matrix([])
    conf = _Vector([])
    cls = _Vector([])


class _NoResult:
    boxes = _NoBoxes()


@dataclass
class _FakeTrainer:
    epoch: int  # counted from zero, as in Ultralytics
    epochs: int


class FakeModel:
    def __init__(self, weights: bytes) -> None:
        self._weights = weights
        self.callbacks: list[tuple[str, Callable[[object], None]]] = []

    def predict(self, source: Image.Image, **options: object) -> list[_NoResult]:
        return [_NoResult()]

    def add_callback(self, event: str, func: Callable[[object], None]) -> None:
        self.callbacks.append((event, func))

    def train(self, **options: object) -> object:
        epochs = int(str(options["epochs"]))
        for epoch in range(epochs):  # Ultralytics reports each finished epoch to its callbacks
            for event, func in self.callbacks:
                if event == "on_fit_epoch_end":
                    func(_FakeTrainer(epoch=epoch, epochs=epochs))
        best = Path(str(options["project"])) / "run" / "weights" / "best.pt"
        best.parent.mkdir(parents=True, exist_ok=True)
        best.write_bytes(b"trained")
        return object()

    def val(self, **options: object) -> _ValResult:
        return _ValResult(QUALITY[self._weights])


class StubDetector:
    def __init__(self, class_id: int) -> None:
        self._class_id = class_id

    def detect(self, image: bytes) -> list[Annotation]:
        # a truck front fills a good part of the frame; the plate sits in the middle of it
        box = (
            Box(cx=0.5, cy=0.4, w=0.6, h=0.5)
            if self._class_id == TRUCK_FRONT
            else Box(cx=0.5, cy=0.5, w=0.2, h=0.1)
        )
        return [Annotation(class_id=self._class_id, box=box, confidence=0.7, origin="ai")]


def build_services(tmp_path: Path, *, champions: bool = True) -> Services:
    store = MemoryObjectStore()
    models = MemoryModelRepository()
    if champions:
        for task in TASKS.values():
            register_model(
                models,
                store,
                task=task,
                weights=b"champion",
                models_prefix="gs://hub/models",
                created_at=NOW,
                status=ModelStatus.CHAMPION,
            )

    def make_detector(task: Task, weights: Path, imgsz: int, device: str) -> Detector:
        return StubDetector(HUB_CLASSES.id_of(task.class_name))

    def load_model(path: Path) -> FakeModel:
        return FakeModel(path.read_bytes())

    return Services(
        store=store,
        records=MemoryRecordRepository(),
        models=models,
        jobs=MemoryJobRepository(),
        clock=lambda: NOW,
        work_dir=tmp_path / "work",
        models_prefix="gs://hub/models",
        make_detector=make_detector,
        load_model=load_model,
    )
