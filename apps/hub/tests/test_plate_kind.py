import pytest
from anpr_core.edge import PlateKind
from anpr_hub.plate_kind import kind_of_plate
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
