"""Replay stored pictures through the gate's own pipeline and compare with the hub's scorer.

The exam scorer runs the front finder on a hub machine. This runs the same pictures through the
pipeline a gate runs (`FramePipeline`, with the gate's confidence floor and image size), so a
difference in preprocessing, thresholds or non-maximum suppression shows up before a release.
It also times each picture, which on a Jetson is the latency check.
"""

from __future__ import annotations

import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import datetime, timezone
from math import ceil

from PIL import Image

from anpr_edge.pipeline import FramePipeline
from anpr_edge.types import Frame

MIN_AGREEMENT = 0.99  # the gate must keep or drop the same pictures as the scorer, this often

_NOW = datetime(2026, 1, 1, tzinfo=timezone.utc)


@dataclass(frozen=True)
class Mismatch:
    image_id: str
    edge_kept: bool
    hub_kept: bool


@dataclass(frozen=True)
class Latency:
    count: int
    median_ms: float
    p95_ms: float
    max_ms: float


@dataclass(frozen=True)
class ReplayReport:
    compared: int
    agreed: int
    mismatches: list[Mismatch] = field(default_factory=list)
    latency: Latency | None = None

    @property
    def agreement(self) -> float:
        return self.agreed / self.compared if self.compared else 0.0

    @property
    def passed(self) -> bool:
        return self.compared > 0 and self.agreement >= MIN_AGREEMENT


def latency_of(times_ms: list[float]) -> Latency | None:
    if not times_ms:
        return None
    ordered = sorted(times_ms)
    return Latency(
        count=len(ordered),
        median_ms=ordered[len(ordered) // 2],
        p95_ms=ordered[min(len(ordered) - 1, ceil(0.95 * len(ordered)) - 1)],
        max_ms=ordered[-1],
    )


def replay(
    pipeline: FramePipeline,
    pictures: Mapping[str, Image.Image],
    hub_kept: Mapping[str, bool],
    clock: Callable[[], float] = time.perf_counter,
) -> ReplayReport:
    """Run each picture through the gate pipeline; compare "a front was kept" with the hub's."""
    mismatches: list[Mismatch] = []
    times: list[float] = []
    for image_id, picture in pictures.items():
        started = clock()
        kept = pipeline.observe(Frame(camera_id="replay", image=picture, captured_at=_NOW))
        times.append((clock() - started) * 1000)
        if (kept is not None) != hub_kept[image_id]:
            mismatches.append(Mismatch(image_id, kept is not None, hub_kept[image_id]))
    return ReplayReport(
        compared=len(pictures),
        agreed=len(pictures) - len(mismatches),
        mismatches=mismatches,
        latency=latency_of(times),
    )
