"""Cut the plate out of a capture's picture for a vision model to read."""

from __future__ import annotations

import io

from anpr_core.boxes import Box
from PIL import Image, UnidentifiedImageError

MARGIN = 0.08  # a little of the surroundings, as the gate leaves, so the plate edge is not cut
OUT_WIDTH, OUT_HEIGHT = 768, 256  # the gate's 192 x 64 plate shape, large enough for a model
MIN_SIDE = 4  # pixels; a smaller box is not a plate


class CropError(ValueError):
    """The picture or the box cannot give a plate."""


def plate_png(jpeg: bytes, box: Box) -> bytes:
    try:
        frame = Image.open(io.BytesIO(jpeg)).convert("RGB")
    except (UnidentifiedImageError, OSError) as error:
        raise CropError("the picture cannot be read") from error
    width, height = frame.size
    half_w, half_h = box.w * (1 + MARGIN) / 2, box.h * (1 + MARGIN) / 2
    area = (
        max(0, int((box.cx - half_w) * width)),
        max(0, int((box.cy - half_h) * height)),
        min(width, int((box.cx + half_w) * width)),
        min(height, int((box.cy + half_h) * height)),
    )
    if area[2] - area[0] < MIN_SIDE or area[3] - area[1] < MIN_SIDE:
        raise CropError("the plate box is too small to cut out")
    plate = frame.crop(area).resize((OUT_WIDTH, OUT_HEIGHT), Image.Resampling.LANCZOS)
    out = io.BytesIO()
    plate.save(out, format="PNG")
    return out.getvalue()
