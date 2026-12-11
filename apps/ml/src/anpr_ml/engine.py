"""The Ultralytics YOLO adapter: detect, train and evaluate behind small interfaces.

The conversion logic is plain functions so it is tested without torch. The three classes below
take an already-loaded model object, so tests inject a fake; `load_yolo` is the only place that
imports Ultralytics.
"""

from __future__ import annotations

import importlib
import io
import logging
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import Protocol

from anpr_core.boxes import Box
from anpr_core.gate import Metrics
from anpr_core.labels import Annotation
from anpr_core.ports import DetectionError
from PIL import Image
from pydantic import BaseModel, ConfigDict, Field

logger = logging.getLogger(__name__)


class TrainingError(RuntimeError):
    """Training did not produce usable weights."""


class _Matrix(Protocol):
    def tolist(self) -> list[list[float]]: ...


class _Vector(Protocol):
    def tolist(self) -> list[float]: ...


class _Boxes(Protocol):
    @property
    def xyxy(self) -> _Matrix: ...

    @property
    def conf(self) -> _Vector: ...

    @property
    def cls(self) -> _Vector: ...


class _Result(Protocol):
    @property
    def boxes(self) -> _Boxes: ...


class PredictModel(Protocol):
    def predict(self, source: Image.Image, **options: object) -> Sequence[_Result]: ...


class _BoxMetrics(Protocol):
    @property
    def map50(self) -> float: ...

    @property
    def map(self) -> float: ...

    @property
    def maps(self) -> _Vector: ...


class _ValResult(Protocol):
    @property
    def box(self) -> _BoxMetrics: ...


class ValModel(Protocol):
    def val(self, **options: object) -> _ValResult: ...


class TrainModel(Protocol):
    def train(self, **options: object) -> object: ...

    def add_callback(self, event: str, func: Callable[[object], None]) -> None: ...


class YoloModel(PredictModel, ValModel, TrainModel, Protocol):
    """A loaded YOLO model: it can predict, be fine-tuned and be measured."""


class TrainParams(BaseModel):
    """Fine-tuning settings. The learning rate is low because we start from a trained model."""

    model_config = ConfigDict(frozen=True)

    epochs: int = Field(default=50, ge=1)
    imgsz: int = Field(default=640, gt=0)
    batch: int = Field(default=16, ge=1)
    lr0: float = Field(default=0.002, gt=0)
    patience: int = Field(default=15, ge=1)
    seed: int = 0
    device: str = "0"
    workers: int = Field(default=4, ge=0)


def result_to_annotations(
    xyxy: Sequence[Sequence[float]],
    confidences: Sequence[float],
    class_indices: Sequence[float],
    *,
    width: int,
    height: int,
    class_ids: Mapping[int, int],
) -> list[Annotation]:
    """Convert detector output to hub annotations.

    `class_ids` maps the model's class index to the hub class id. Classes the hub does not know
    are dropped, and so are boxes that are empty once clipped to the image.
    """
    annotations: list[Annotation] = []
    for corners, confidence, class_index in zip(xyxy, confidences, class_indices, strict=True):
        hub_id = class_ids.get(int(class_index))
        if hub_id is None:
            continue
        x1, y1, x2, y2 = corners
        try:
            box = Box.from_xyxy(x1, y1, x2, y2, width=width, height=height)
        except ValueError:
            logger.debug("dropping an empty box")
            continue
        annotations.append(
            Annotation(
                class_id=hub_id,
                box=box,
                confidence=max(0.0, min(1.0, float(confidence))),
                origin="ai",
            )
        )
    return annotations


def metrics_from_box(
    box: _BoxMetrics,
    class_names: Mapping[int, str],
    *,
    golden_version: str,
    images: int,
) -> Metrics:
    """Build our Metrics from the Ultralytics box metrics of one validation run."""
    per_class = box.maps.tolist()
    return Metrics(
        golden_version=golden_version,
        images=images,
        map50=float(box.map50),
        map50_95=float(box.map),
        # a model with fewer classes than the task (the old single-class champion) has no score for
        # the rest, and the promotion gate then says the two do not cover the same classes
        per_class_map50_95={
            name: float(per_class[index])
            for index, name in class_names.items()
            if index < len(per_class)
        },
    )


class UltralyticsDetector:
    """Implements `anpr_core.ports.Detector` with a loaded YOLO model."""

    def __init__(
        self,
        model: PredictModel,
        class_ids: Mapping[int, int],
        *,
        imgsz: int,
        conf: float = 0.25,
        device: str = "cpu",
    ) -> None:
        self._model = model
        self._class_ids = class_ids
        self._options: dict[str, object] = {
            "imgsz": imgsz,
            "conf": conf,
            "device": device,
            "verbose": False,
        }

    def detect(self, image: bytes) -> list[Annotation]:
        try:
            with Image.open(io.BytesIO(image)) as opened:
                picture = opened.convert("RGB")
        except OSError as error:
            raise DetectionError("not a readable image") from error
        return self.detect_image(picture)

    def detect_image(self, picture: Image.Image) -> list[Annotation]:
        """Detect in a picture that is already decoded (a gate device reads frames, not files)."""
        try:
            [result] = self._model.predict(picture, **self._options)
        except (RuntimeError, ValueError) as error:
            raise DetectionError(f"model failed: {error}") from error
        boxes = result.boxes
        return result_to_annotations(
            boxes.xyxy.tolist(),
            boxes.conf.tolist(),
            boxes.cls.tolist(),
            width=picture.width,
            height=picture.height,
            class_ids=self._class_ids,
        )


def train_model(
    model: TrainModel,
    data_yaml: Path,
    out_dir: Path,
    params: TrainParams,
    on_epoch: Callable[[int, int], None] | None = None,
) -> Path:
    """Fine-tune the loaded model and return the path of the best weights.

    `on_epoch(done, total)` is called after every finished epoch, to report progress.
    """
    if on_epoch is not None:
        report = on_epoch

        def after_epoch(trainer: object) -> None:
            done = int(getattr(trainer, "epoch", 0)) + 1  # Ultralytics counts epochs from zero
            report(done, int(getattr(trainer, "epochs", params.epochs)))

        model.add_callback("on_fit_epoch_end", after_epoch)
    model.train(
        data=str(data_yaml),
        epochs=params.epochs,
        imgsz=params.imgsz,
        batch=params.batch,
        lr0=params.lr0,
        patience=params.patience,
        seed=params.seed,
        device=params.device,
        workers=params.workers,
        project=str(out_dir.resolve()),
        name="run",
        exist_ok=True,
        plots=False,
    )
    best = out_dir / "run" / "weights" / "best.pt"
    if not best.is_file():
        raise TrainingError(f"training finished but {best} was not written")
    return best


def evaluate_model(
    model: ValModel,
    golden_yaml: Path,
    class_names: Mapping[int, str],
    *,
    imgsz: int,
    golden_version: str,
    images: int,
    device: str = "cpu",
) -> Metrics:
    """Measure a model on the golden set. Ultralytics calls this split `val` in the yaml."""
    result = model.val(
        data=str(golden_yaml), imgsz=imgsz, split="val", device=device, plots=False, verbose=False
    )
    return metrics_from_box(result.box, class_names, golden_version=golden_version, images=images)


def load_yolo(weights: Path) -> YoloModel:
    """Load a YOLO model. The only place that imports Ultralytics (a heavy import)."""
    module = importlib.import_module("ultralytics")
    model: YoloModel = module.YOLO(str(weights))
    return model
