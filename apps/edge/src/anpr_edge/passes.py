"""Turn the many frames of one vehicle pass into one judgement.

A vehicle is in view for seconds and many frames. Reporting each frame would flood the hub and
give a different answer every time, so frames are gathered until the vehicle leaves, the reads
are voted on, and one event is reported with the best picture.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from anpr_core.edge import MAX_FRAMES, EdgeDecision, FrameRead

from anpr_edge.types import Judgement, Observation

CONTESTED_SHARE = 0.5  # a rival reading this strong (against the winner) makes the pass contested
CONTESTED_CAP = 0.5  # the confidence a contested pass is limited to: it is held
MAX_PICTURES = 5  # frames kept in memory per pass: a 4 MP frame is about 12 MB uncompressed


@dataclass(frozen=True)
class PassSettings:
    gap_seconds: float = 2.0  # no vehicle for this long means the vehicle has left
    max_seconds: float = 10.0  # a vehicle that stays longer is reported once, then ignored
    read_confidence: float = 0.85  # below this a read is held, not used


class PassTracker:
    """One camera's pass state. Not thread safe: the caller holds a lock."""

    def __init__(self, settings: PassSettings) -> None:
        self._settings = settings
        self._reset()

    def _reset(self) -> None:
        self._active = False
        self._reported = False
        self._first: datetime | None = None
        self._last: datetime | None = None
        self._seen = 0
        self._plates = 0
        self._others = 0
        self._reads: list[tuple[str, float]] = []
        self._frames: list[FrameRead] = []
        self._pictures: dict[str | None, Observation] = {}  # the best frame per digit string

    @property
    def active(self) -> bool:
        return self._active

    def add(self, observation: Observation) -> Judgement | None:
        """Take one frame that showed a vehicle.

        Returns the judgement of the previous vehicle when this frame comes after a gap (no empty
        frame is needed to tell), or of this one when its pass runs too long.
        """
        finished = self.tick(observation.captured_at)
        if not self._active:
            self._active = True
            self._first = observation.captured_at
        self._last = observation.captured_at
        if self._reported:
            return finished  # the vehicle is still here: it was already reported
        self._seen += 1
        self._plates += observation.plate_seen
        self._others = max(self._others, observation.other_vehicles)
        self._log_frame(observation)
        key = observation.read.digits if observation.read else None
        if observation.read is not None:
            self._reads.append((observation.read.digits, observation.read.confidence))
        held = self._pictures.get(key)
        if held is None or observation.score > held.score:
            self._pictures[key] = observation
        self._trim_pictures()
        assert self._first is not None
        if (observation.captured_at - self._first).total_seconds() >= self._settings.max_seconds:
            self._reported = True
            return self._judge()
        return finished

    def tick(self, now: datetime) -> Judgement | None:
        """Call with the time of a frame that showed no vehicle (or the wall clock)."""
        if not self._active or self._last is None:
            return None
        if (now - self._last).total_seconds() < self._settings.gap_seconds:
            return None
        judgement = None if self._reported else self._judge()
        self._reset()
        return judgement

    def finish(self) -> Judgement | None:
        """The stream ended: report what is pending."""
        judgement = self._judge() if self._active and not self._reported else None
        self._reset()
        return judgement

    def _log_frame(self, observation: Observation) -> None:
        if len(self._frames) >= MAX_FRAMES:
            return
        assert self._first is not None
        read = observation.read
        sharpness = observation.plate_sharpness
        self._frames.append(
            FrameRead(
                t_ms=round((observation.captured_at - self._first).total_seconds() * 1000),
                digits=read.digits if read else None,
                confidence=min(1.0, max(0.0, read.confidence)) if read else None,
                sharpness=None if sharpness is None else min(50.0, max(0.0, sharpness)),
                front_area=min(1.0, max(0.0, observation.vehicle_area)),
            )
        )

    def _trim_pictures(self) -> None:
        while len(self._pictures) > MAX_PICTURES:
            worst = min(self._pictures, key=lambda k: self._pictures[k].score)
            del self._pictures[worst]

    def _judge(self) -> Judgement:
        winner = self._winner()
        if winner is None:
            decision = EdgeDecision.HELD if self._plates else EdgeDecision.NO_PLATE
            digits, confidence, agreeing = None, None, 0
        else:
            digits, confidence, agreeing = winner
            decision = (
                EdgeDecision.READ
                if confidence >= self._settings.read_confidence
                else EdgeDecision.HELD
            )
        best = self._pictures.get(digits) or max(self._pictures.values(), key=lambda o: o.score)
        return Judgement(
            camera_id=best.camera_id,
            captured_at=best.captured_at,
            decision=decision,
            detections=best.detections,
            vehicle_area=best.vehicle_area,
            digits=digits,
            letters=best.read.letters if best.read and digits else None,
            ocr_confidence=confidence,
            plate_sharpness=best.plate_sharpness,
            frames_seen=self._seen,
            agreeing_frames=agreeing,
            other_vehicles=self._others,
            latency_ms=best.processing_ms,
            image=best.frame,
            stages=best.stages,
            models=best.models,
            release_version=best.release_version,
            frames=tuple(self._frames),
        )

    def _winner(self) -> tuple[str, float, int] | None:
        """The digits the frames agree on, with a confidence and the number of agreeing frames.

        Frames vote with their confidence. The confidence reported is the mean of the winning
        frames, so one blurred outlier frame does not spoil a pass the other frames agree on. But
        when a rival reading carries at least half the winner's weight the pass is *contested*
        and its confidence is capped, so it is held instead of used.
        """
        if not self._reads:
            return None
        weight: dict[str, float] = {}
        for digits, confidence in self._reads:
            weight[digits] = weight.get(digits, 0.0) + confidence
        ranked = sorted(weight, key=lambda d: (weight[d], d), reverse=True)
        winner = ranked[0]
        confidences = [c for d, c in self._reads if d == winner]
        confidence = sum(confidences) / len(confidences)
        if len(ranked) > 1 and weight[ranked[1]] >= CONTESTED_SHARE * weight[winner]:
            confidence = min(confidence, CONTESTED_CAP)
        return winner, confidence, len(confidences)
