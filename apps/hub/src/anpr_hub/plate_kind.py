"""Name the colour layout of a plate from the picture, so rare kinds can be typed first.

It is a rough estimate that only has to be right often enough to put a plate in front of a
person; nobody relies on it for a decision. The numbers were tuned on the plate crops of the
gates and checked by eye (doc 39). Washed-out red plates and anything unclear come out as "other".
"""

from __future__ import annotations

import io
from statistics import median

from anpr_core.boxes import Box
from anpr_core.edge import PlateKind
from anpr_hub.plate_crop import CropError, plate_png
from PIL import Image

SIZE = (96, 32)  # the plate is shrunk first: the colour does not need the detail
GREEN_BODY = 14  # how much greener than red and blue the lower half is for a green plate
GREEN_STRIP = 15  # the same for the strip on top of a white plate
Rgb = tuple[float, float, float]


def _greener(colour: Rgb) -> float:
    return colour[1] - (colour[0] + colour[2]) / 2


def _redder(colour: Rgb) -> float:
    return colour[0] - (colour[1] + colour[2]) / 2


def kind_of_plate(plate: Image.Image) -> PlateKind:
    small = plate.convert("RGB").resize(SIZE)
    width, height = small.size
    bands = [small.getchannel(i).tobytes() for i in range(3)]  # one byte per pixel, by row

    def region(x0: int, x1: int, y0: int, y1: int) -> Rgb:
        at = [y * width + x for y in range(y0, y1) for x in range(x0, x1)]
        r, g, b = [float(median(band[i] for i in at)) for band in bands]
        return (r, g, b)

    body = region(width // 12, width - width // 12, height // 5, height - height // 5)
    top = region(width // 6, width - width // 6, 0, height // 4)
    low = region(width // 6, width - width // 6, height // 2, height)
    if _greener(low) > GREEN_BODY and _greener(low) > _redder(low):
        return "green"
    if (
        _greener(top) > GREEN_STRIP
        and _greener(low) < 8
        and _redder(low) < 12
        and sum(low) / 3 > 100
    ):
        return "green_strip"
    yellowish = (body[0] + body[1]) / 2 - body[2] > 45 and abs(body[0] - body[1]) < 40
    if yellowish and _redder(body) < 60:
        return "other"  # yellow: kerb stones and lights, not an Omani plate
    if _redder(body) > 22 or _redder(low) > 22:
        return "red"
    brightness = sum(body) / 3
    saturation = (max(body) - min(body)) / (max(body) + 1)
    return "white" if brightness > 120 and saturation < 0.2 else "other"


def plate_kind(jpeg: bytes, box: Box) -> PlateKind | None:
    """The kind of the plate in the box, or None when the picture or box cannot give a plate."""
    try:
        plate = Image.open(io.BytesIO(plate_png(jpeg, box)))
    except CropError:
        return None
    return kind_of_plate(plate)
