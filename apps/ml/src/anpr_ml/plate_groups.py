"""Which kind of plate a picture shows, and how rare each kind is in a set of plates.

The digit reader reads white, green and washed-out plates worse than red ones and the training
data has few of them (doc 37). Naming the kind lets training give rare kinds more turns and lets
the release rules check each kind on its own. The colour is an estimate from the picture: no one
types it.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Hashable, Sequence

import numpy as np
from PIL import Image

WHITE = "white"  # includes red plates washed out by light, which look pale in the picture
RED = "red"
GREEN = "green"
YELLOW = "yellow"
OTHER = "other"
GROUPS = (RED, WHITE, GREEN, YELLOW, OTHER)

PALE = 0.18  # a plate body with less colour than this counts as white
SIZE = (160, 48)  # the picture is shrunk first: the colour does not need the detail


def plate_group(plate: Image.Image) -> str:
    """The plate's body colour: the median colour of its brighter part, named."""
    hsv = np.asarray(plate.convert("RGB").resize(SIZE).convert("HSV"), dtype=np.float64) / 255
    hue, saturation, value = hsv[..., 0] * 360, hsv[..., 1], hsv[..., 2]
    body = value >= np.percentile(value, 60) * 0.9
    if float(np.median(saturation[body])) < PALE:
        return WHITE
    angle = float(np.median(hue[body]))
    if angle < 25 or angle >= 320:
        return RED
    if angle < 70:
        return YELLOW
    if angle < 210:
        return GREEN
    return OTHER


def rarity_weights(kinds: Sequence[Hashable], power: float, floor: int = 10) -> list[float]:
    """A turn weight for each plate: rarer kinds get more, `power` 0 gives every plate the same.

    A kind with fewer than `floor` plates is weighed as if it had `floor`, so one odd plate is not
    shown over and over.
    """
    counts = Counter(kinds)
    return [max(counts[kind], floor) ** -power for kind in kinds]
