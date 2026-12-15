import io

import pytest
from anpr_core.boxes import Box
from anpr_core.edge import PlateKind
from anpr_hub.plate_kind import kind_of_plate, plate_kind
from PIL import Image


def _plate(top: tuple[int, int, int], bottom: tuple[int, int, int]) -> Image.Image:
    plate = Image.new("RGB", (192, 64), bottom)
    plate.paste(Image.new("RGB", (192, 16), top), (0, 0))
    return plate


@pytest.mark.parametrize(
    ("top", "bottom", "kind"),
    [
        ((170, 30, 30), (170, 30, 30), "red"),
        ((30, 140, 60), (30, 140, 60), "green"),
        ((30, 140, 60), (235, 235, 235), "green_strip"),
        ((235, 235, 235), (235, 235, 235), "white"),
        ((60, 60, 60), (60, 60, 60), "other"),
        ((180, 175, 90), (180, 175, 90), "other"),  # a kerb stone is not a plate
    ],
)
def test_a_plate_is_named_by_its_colour_layout(
    top: tuple[int, int, int], bottom: tuple[int, int, int], kind: PlateKind
) -> None:
    assert kind_of_plate(_plate(top, bottom)) == kind


def test_a_red_plate_under_a_yellow_band_is_not_a_green_strip_plate() -> None:
    assert kind_of_plate(_plate((220, 210, 20), (170, 30, 30))) == "red"


def _frame(colour: tuple[int, int, int], plate: tuple[int, int, int]) -> bytes:
    frame = Image.new("RGB", (640, 480), colour)
    frame.paste(Image.new("RGB", (64, 19), plate), (288, 255))
    buffer = io.BytesIO()
    frame.save(buffer, format="JPEG")
    return buffer.getvalue()


BOX = Box(cx=0.5, cy=0.55, w=0.1, h=0.04)


def test_nothing_is_said_about_colour_in_a_picture_with_no_colour() -> None:
    assert plate_kind(_frame((90, 90, 90), (230, 230, 230)), BOX) == "other"


def test_the_same_plate_in_a_colour_picture_is_white() -> None:
    assert plate_kind(_frame((90, 80, 70), (230, 230, 230)), BOX) == "white"


def test_a_picture_that_is_not_a_picture_gives_no_kind() -> None:
    assert plate_kind(b"not a picture", BOX) is None
