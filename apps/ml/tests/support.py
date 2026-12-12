"""Shared fakes for the job and CLI tests: services with in-memory storage and a fake model."""

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import ClassVar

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
from anpr_ml.digit_engine import DigitTrainParams
from anpr_ml.handlers import Services
from anpr_ml.ocr_dataset import OcrItem
from anpr_ml.ocr_engine import OcrPrediction, OcrTrainParams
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
    train_options: ClassVar[dict[str, object]] = {}  # what the last training run was asked

    def __init__(self, weights: bytes) -> None:
        self._weights = weights
        self.callbacks: list[tuple[str, Callable[[object], None]]] = []

    def predict(self, source: Image.Image, **options: object) -> list[_NoResult]:
        return [_NoResult()]

    def add_callback(self, event: str, func: Callable[[object], None]) -> None:
        self.callbacks.append((event, func))

    def train(self, **options: object) -> object:
        FakeModel.train_options = dict(options)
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


class FakeOcr:
    """A plate reader that answers from a table: id of the plate picture to the text it "reads"."""

    def __init__(self) -> None:
        self.answers: dict[str, str] = {}
        self.confidence = 0.95
        self.weak_on: list[str] = []
        self.trained_on: list[str] = []
        self.validated_on: list[str] = []
        self.epochs_asked = 0
        self.augmentation_asked = -1.0
        self.pretrain_asked = -1

    def train(
        self,
        root: Path,
        train: Sequence[OcrItem],
        val: Sequence[OcrItem],
        params: OcrTrainParams,
        on_epoch: Callable[[int, int], None] | None = None,
        weak: Sequence[OcrItem] = (),
    ) -> Path:
        self.weak_on = [item.id for item in weak]
        self.trained_on = [item.id for item in train]
        self.validated_on = [item.id for item in val]
        self.epochs_asked = params.epochs
        self.augmentation_asked = params.augmentation
        self.pretrain_asked = params.pretrain_epochs
        for epoch in range(1, params.epochs + 1):
            if on_epoch is not None:
                on_epoch(epoch, params.epochs)
        weights = root / "reader.pt"
        weights.write_bytes(
            f"reader:{params.epochs}:".encode() + ",".join(sorted(self.trained_on)).encode()
        )
        return weights

    def read(self, weights: Path, files: Sequence[Path], device: str) -> list[OcrPrediction]:
        return [
            OcrPrediction(text=self.answers.get(f.stem, "0000"), confidence=self.confidence)
            for f in files
        ]


class FakeDigits:
    """A digit reader that answers from a table: the plate picture's id to the digits it "reads"."""

    def __init__(self) -> None:
        self.answers: dict[str, str] = {}  # what the freshly trained reader reads
        self.chosen_answers: dict[str, str] = {}  # what the reader it started from reads
        self.confidence = 0.95
        self.typed_on: list[str] = []
        self.extra_on: list[str] = []
        self.started_from = b""
        self.asked: DigitTrainParams | None = None

    def train(
        self,
        start: Path,
        root: Path,
        typed: Sequence[OcrItem],
        extra: Sequence[OcrItem],
        params: DigitTrainParams,
        on_epoch: Callable[[int, int], None] | None = None,
    ) -> Path:
        self.started_from = start.read_bytes()
        self.typed_on = [item.id for item in typed]
        self.extra_on = [item.id for item in extra]
        self.asked = params
        for epoch in range(1, params.epochs + 1):
            if on_epoch is not None:
                on_epoch(epoch, params.epochs)
        weights = root / "digits.pt"
        weights.write_bytes(b"digits:" + ",".join(sorted(self.typed_on)).encode())
        return weights

    def read(self, weights: Path, files: Sequence[Path], device: str) -> list[OcrPrediction]:
        table = self.answers if weights.read_bytes().startswith(b"digits:") else self.chosen_answers
        return [
            OcrPrediction(text=table.get(f.stem, "0000"), confidence=self.confidence) for f in files
        ]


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
        ocr=FakeOcr(),
        digits=FakeDigits(),
    )
