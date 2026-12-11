import types
from collections.abc import Callable
from pathlib import Path

import pytest
from anpr_core.ports import DetectionError
from anpr_ml.engine import (
    TrainingError,
    TrainParams,
    UltralyticsDetector,
    evaluate_model,
    metrics_from_box,
    result_to_annotations,
    train_model,
)
from PIL import Image


class FakeList:
    def __init__(self, values: list) -> None:  # type: ignore[type-arg]
        self._values = values

    def tolist(self) -> list:  # type: ignore[type-arg]
        return self._values


class FakeBoxes:
    def __init__(self, xyxy: list[list[float]], conf: list[float], cls: list[float]) -> None:
        self.xyxy, self.conf, self.cls = FakeList(xyxy), FakeList(conf), FakeList(cls)


class FakeResult:
    def __init__(self, boxes: FakeBoxes) -> None:
        self.boxes = boxes


class FakePredictModel:
    def __init__(self, result: FakeResult | Exception) -> None:
        self._result, self.calls = result, []  # type: ignore[var-annotated]

    def predict(self, source: Image.Image, **options: object) -> list[FakeResult]:
        self.calls.append((source.size, options))
        if isinstance(self._result, Exception):
            raise self._result
        return [self._result]


def _jpeg_bytes(width: int, height: int) -> bytes:
    import io

    buffer = io.BytesIO()
    Image.new("RGB", (width, height)).save(buffer, format="JPEG")
    return buffer.getvalue()


def test_boxes_become_normalised_annotations_with_hub_class_ids() -> None:
    result = result_to_annotations(
        [[100, 50, 300, 150]], [0.9], [0.0], width=1000, height=500, class_ids={0: 1}
    )
    [annotation] = result
    assert annotation.class_id == 1
    assert annotation.origin == "ai"
    assert annotation.confidence == pytest.approx(0.9)
    assert annotation.box.cx == pytest.approx(0.2)


def test_unknown_classes_and_empty_boxes_are_dropped() -> None:
    result = result_to_annotations(
        [[0, 0, 10, 10], [5, 5, 5, 20], [0, 0, 10, 10]],
        [0.9, 0.9, 0.8],
        [7.0, 0.0, 0.0],  # class 7 is unknown, the second box has no width
        width=100,
        height=100,
        class_ids={0: 0},
    )
    assert [a.confidence for a in result] == [pytest.approx(0.8)]


def test_confidence_is_kept_inside_zero_and_one() -> None:
    [annotation] = result_to_annotations(
        [[0, 0, 10, 10]], [1.0000001], [0.0], width=100, height=100, class_ids={0: 0}
    )
    assert annotation.confidence == 1.0


def test_detector_decodes_the_image_and_passes_the_options() -> None:
    model = FakePredictModel(FakeResult(FakeBoxes([[10, 10, 50, 40]], [0.8], [0.0])))
    detector = UltralyticsDetector(model, {0: 0}, imgsz=960, conf=0.3, device="cpu")
    [annotation] = detector.detect(_jpeg_bytes(200, 100))
    assert annotation.box.cx == pytest.approx(30 / 200)
    ((size, options),) = model.calls
    assert size == (200, 100)
    assert options == {"imgsz": 960, "conf": 0.3, "device": "cpu", "verbose": False}


def test_a_frame_that_is_already_decoded_is_detected_the_same_way() -> None:
    from PIL import Image

    model = FakePredictModel(FakeResult(FakeBoxes([[10, 10, 50, 40]], [0.8], [0.0])))
    detector = UltralyticsDetector(model, {0: 0}, imgsz=960, conf=0.3, device="cpu")
    [from_file] = detector.detect(_jpeg_bytes(200, 100))
    [from_frame] = detector.detect_image(Image.new("RGB", (200, 100)))
    assert from_frame == from_file


def test_detector_reports_unreadable_images_and_model_failures() -> None:
    ok = FakePredictModel(FakeResult(FakeBoxes([], [], [])))
    with pytest.raises(DetectionError, match="readable"):
        UltralyticsDetector(ok, {0: 0}, imgsz=640).detect(b"not an image")
    broken = FakePredictModel(RuntimeError("cuda out of memory"))
    with pytest.raises(DetectionError, match="out of memory"):
        UltralyticsDetector(broken, {0: 0}, imgsz=640).detect(_jpeg_bytes(20, 20))


def test_an_image_with_no_detections_gives_no_annotations() -> None:
    model = FakePredictModel(FakeResult(FakeBoxes([], [], [])))
    assert UltralyticsDetector(model, {0: 0}, imgsz=640).detect(_jpeg_bytes(20, 20)) == []


class FakeBoxMetrics:
    map50 = 0.91
    map = 0.62
    maps = FakeList([0.62])


class FakeValModel:
    def __init__(self) -> None:
        self.options: dict[str, object] = {}

    def val(self, **options: object) -> object:
        self.options = options

        class Result:
            box = FakeBoxMetrics()

        return Result()


def test_metrics_use_the_class_names_and_the_golden_version() -> None:
    metrics = metrics_from_box(FakeBoxMetrics(), {0: "plate"}, golden_version="g1", images=120)
    assert (metrics.map50, metrics.map50_95, metrics.images) == (0.91, 0.62, 120)
    assert metrics.per_class_map50_95 == {"plate": 0.62}
    assert metrics.golden_version == "g1"


def test_a_model_with_fewer_classes_than_the_task_is_scored_on_the_ones_it_has() -> None:
    metrics = metrics_from_box(
        FakeBoxMetrics(), {0: "truck_front", 1: "rear_side"}, golden_version="g1", images=120
    )
    assert metrics.per_class_map50_95 == {"truck_front": 0.62}  # the old single-class champion


def test_the_two_classes_of_the_front_finder_come_out_with_their_hub_ids() -> None:
    from anpr_core.tasks import TRUCK_FRONT

    result = result_to_annotations(
        [[0, 0, 10, 10], [20, 20, 40, 40]],
        [0.9, 0.8],
        [0.0, 1.0],
        width=100,
        height=100,
        class_ids=TRUCK_FRONT.model_classes,
    )
    assert [a.class_id for a in result] == [1, 2]  # truck_front, rear_side


def test_evaluation_validates_on_the_golden_yaml(tmp_path: Path) -> None:
    model = FakeValModel()
    metrics = evaluate_model(
        model,  # type: ignore[arg-type]  # a fake with the same shape
        tmp_path / "golden.yaml",
        {0: "plate"},
        imgsz=640,
        golden_version="g1",
        images=5,
    )
    assert metrics.map50_95 == 0.62
    assert model.options["data"] == str(tmp_path / "golden.yaml")
    assert model.options["split"] == "val"


class FakeTrainModel:
    def __init__(self, write_weights: bool) -> None:
        self.write_weights, self.options = write_weights, {}  # type: ignore[var-annotated]
        self.callbacks: list[tuple[str, Callable[[object], None]]] = []

    def add_callback(self, event: str, func: Callable[[object], None]) -> None:
        self.callbacks.append((event, func))

    def train(self, **options: object) -> object:
        self.options = options
        for event, func in self.callbacks:
            if event == "on_fit_epoch_end":
                func(types.SimpleNamespace(epoch=0, epochs=int(str(options["epochs"]))))
        if self.write_weights:
            best = Path(str(options["project"])) / "run" / "weights" / "best.pt"
            best.parent.mkdir(parents=True)
            best.write_bytes(b"weights")
        return object()


def test_training_returns_the_best_weights(tmp_path: Path) -> None:
    model = FakeTrainModel(write_weights=True)
    params = TrainParams(epochs=3, imgsz=960, device="cpu")
    best = train_model(model, tmp_path / "data.yaml", tmp_path / "out", params)
    assert best.read_bytes() == b"weights"
    assert model.options["epochs"] == 3
    assert model.options["imgsz"] == 960
    assert model.options["lr0"] == 0.002  # a gentle learning rate for fine-tuning


def test_training_reports_each_finished_epoch_counting_from_one(tmp_path: Path) -> None:
    reports: list[tuple[int, int]] = []
    train_model(
        FakeTrainModel(write_weights=True),
        tmp_path / "data.yaml",
        tmp_path / "out",
        TrainParams(epochs=7),
        on_epoch=lambda done, total: reports.append((done, total)),
    )
    assert reports == [(1, 7)]  # Ultralytics epoch 0 is the first finished epoch


def test_training_that_writes_no_weights_is_an_error(tmp_path: Path) -> None:
    with pytest.raises(TrainingError, match=r"best\.pt"):
        train_model(FakeTrainModel(False), tmp_path / "d.yaml", tmp_path / "out", TrainParams())


@pytest.mark.parametrize("field", ["epochs", "batch", "patience"])
def test_training_settings_are_validated(field: str) -> None:
    with pytest.raises(ValueError):  # noqa: PT011
        TrainParams(**{field: 0})
