"""Which moments of a gate's video to take still pictures of, and what to call them.

The detector only ever sees pictures the gate chose to save. To learn what it wrongly calls a
front (a rear, a side), people need pictures nobody chose. This module picks the moments and
names the files; it does no I/O.
"""

from __future__ import annotations

import random
from collections.abc import Sequence
from datetime import datetime, timedelta, timezone

# The edge names its pictures in UTC under this folder, and the exam rules read the same
# convention, so a raw frame near an exam picture is kept out of training like any other.
RAW_FOLDER = "images/edge/raw"


def sample_moments(start: datetime, end: datetime, count: int, seed: str) -> list[datetime]:
    """`count` distinct whole-second moments in [start, end), in time order, the same for a seed."""
    seconds = int((end - start).total_seconds())
    if count < 0 or seconds <= 0:
        raise ValueError("give a window with some length and a count that is not negative")
    if count > seconds:
        raise ValueError("the window has fewer seconds than the pictures asked for")
    chosen = sorted(random.Random(seed).sample(range(seconds), count))
    return [start + timedelta(seconds=s) for s in chosen]


def moments_near(
    times: Sequence[datetime], seed: str, *, before: int = 30, after: int = 180
) -> list[datetime]:
    """One moment for each time, between `before` seconds earlier and `after` seconds later.

    A vehicle is in view around the time the gate judged it, and a rear or a side shows up as it
    drives off; random moments of a whole day are mostly an empty gate. Sorted, distinct and
    repeatable.
    """
    if before < 0 or after < 0:
        raise ValueError("before and after cannot be negative")
    rng = random.Random(seed)
    return sorted({t + timedelta(seconds=rng.randint(-before, after)) for t in times})


def raw_frame_uri(bucket_uri: str, device: str, moment: datetime) -> str:
    """Where a raw frame goes. The name ends in `_vehicle.jpg` so the usual import takes it.

    The fourth part of the name is where the import looks for a plate. Giving it the time keeps
    every frame in a group of its own, so two frames never share a side of a split by accident.
    """
    utc = moment.astimezone(timezone.utc)
    stamp = f"{utc:%Y%m%d}_{utc:%H%M%S}"
    name = f"{stamp}_000000_raw{utc:%H%M%S}_vehicle.jpg"
    return f"{bucket_uri.rstrip('/')}/{RAW_FOLDER}/{device}/{utc:%Y-%m-%d}/{name}"
