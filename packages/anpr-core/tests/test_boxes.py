import pytest
from anpr_core.boxes import Box
from pydantic import ValidationError


def test_from_xyxy_converts_pixels_to_fractions() -> None:
    box = Box.from_xyxy(100, 50, 300, 150, width=1000, height=500)
    assert (box.cx, box.cy, box.w, box.h) == pytest.approx((0.2, 0.2, 0.2, 0.2))


def test_from_xyxy_accepts_corners_in_any_order() -> None:
    a = Box.from_xyxy(100, 50, 300, 150, width=1000, height=500)
    b = Box.from_xyxy(300, 150, 100, 50, width=1000, height=500)
    assert a == b


def test_from_xyxy_clips_to_the_image() -> None:
    box = Box.from_xyxy(-50, -50, 100, 100, width=200, height=200)
    assert (box.cx, box.w) == pytest.approx((0.25, 0.5))


@pytest.mark.parametrize(
    ("corners", "size"),
    [
        ((10, 10, 10, 50), (100, 100)),  # zero width
        ((120, 10, 150, 50), (100, 100)),  # entirely outside after clipping
        ((0, 0, 10, 10), (0, 100)),  # invalid image
    ],
)
def test_from_xyxy_rejects_empty_or_invalid(
    corners: tuple[float, float, float, float], size: tuple[int, int]
) -> None:
    with pytest.raises(ValueError, match=r"empty|positive"):
        Box.from_xyxy(*corners, width=size[0], height=size[1])


@pytest.mark.parametrize(
    "values",
    [
        {"cx": 0.5, "cy": 0.5, "w": 0.0, "h": 0.2},
        {"cx": 0.5, "cy": 0.5, "w": 0.2, "h": -0.1},
        {"cx": 0.95, "cy": 0.5, "w": 0.2, "h": 0.2},  # sticks out on the right
        {"cx": 0.05, "cy": 0.5, "w": 0.2, "h": 0.2},  # sticks out on the left
    ],
)
def test_invalid_boxes_are_rejected(values: dict[str, float]) -> None:
    with pytest.raises(ValidationError):
        Box(**values)


def test_round_trip_through_pixels() -> None:
    box = Box(cx=0.4, cy=0.6, w=0.2, h=0.1)
    x1, y1, x2, y2 = box.to_xyxy(width=640, height=480)
    back = Box.from_xyxy(x1, y1, x2, y2, width=640, height=480)
    assert (back.cx, back.cy, back.w, back.h) == pytest.approx((0.4, 0.6, 0.2, 0.1))


def test_iou_identical_disjoint_and_half_overlap() -> None:
    a = Box(cx=0.25, cy=0.5, w=0.5, h=1.0)
    assert a.iou(a) == pytest.approx(1.0)
    assert a.iou(Box(cx=0.9, cy=0.5, w=0.2, h=1.0)) == 0.0
    shifted = Box(cx=0.5, cy=0.5, w=0.5, h=1.0)  # overlaps half of a
    assert a.iou(shifted) == pytest.approx(1 / 3)
