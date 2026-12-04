import pytest
from anpr_core.boxes import Box
from anpr_core.labels import Annotation
from anpr_core.ports import DetectionError
from anpr_ml.composite import CompositeDetector


def _ann(class_id: int) -> Annotation:
    return Annotation(class_id=class_id, box=Box(cx=0.5, cy=0.5, w=0.2, h=0.2), confidence=0.9)


class Fixed:
    def __init__(self, boxes: list[Annotation]) -> None:
        self._boxes = boxes

    def detect(self, image: bytes) -> list[Annotation]:
        return list(self._boxes)


class Failing:
    def detect(self, image: bytes) -> list[Annotation]:
        raise DetectionError("model failed")


def test_boxes_from_every_detector_are_returned_in_order() -> None:
    composite = CompositeDetector([Fixed([_ann(0)]), Fixed([_ann(1), _ann(1)])])
    assert [a.class_id for a in composite.detect(b"x")] == [0, 1, 1]


def test_a_failure_in_one_detector_is_not_hidden() -> None:
    with pytest.raises(DetectionError):
        CompositeDetector([Fixed([_ann(0)]), Failing()]).detect(b"x")


def test_at_least_one_detector_is_required() -> None:
    with pytest.raises(ValueError, match="at least one"):
        CompositeDetector([])
