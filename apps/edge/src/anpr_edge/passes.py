"""Turn the many frames of one vehicle pass into one judgement.

A vehicle is in view for seconds and many frames. Reporting each frame would flood the hub and
give a different answer every time, so frames are gathered until the vehicle leaves, the reads
are voted on, and one event is reported with the best picture.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import datetime

from anpr_core.accept_policy import TODAY, AcceptRule, FrameVote, vote
from anpr_core.edge import MAX_FRAMES, EdgeDecision, FrameRead

from anpr_edge.types import Judgement, Observation

logger = logging.getLogger(__name__)

MAX_PICTURES = 5  # frames kept in memory per pass: a 4 MP frame is about 12 MB uncompressed


@dataclass(frozen=True)
class PassSettings:
    gap_seconds: float = 2.0  # no vehicle for this long means the vehicle has left
    max_seconds: float = 10.0  # a vehicle that stays longer is reported once, then ignored
    rule: AcceptRule = TODAY  # only how a split vote is capped: every read is sent to the backend
    # A pass seen in fewer frames is a rear or a side driving by (a median of 2 frames, against
    # 18 for a front that stops): it gets no event, no plate read sent and no backend call.
    min_frames: int = 1


@dataclass(frozen=True)
class Leading:
    """What the frames of a pass still open agree on so far."""

    started: datetime  # identifies the pass
    camera_id: str
    captured_at: datetime
    digits: str
    letters: str | None
    confidence: float
    agreeing: int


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
        self._reads: list[FrameVote] = []
        self._frames: list[FrameRead] = []
        self._pictures: dict[str | None, Observation] = {}  # the best frame per digit string

    @property
    def active(self) -> bool:
        return self._active

    def leading(self) -> Leading | None:
        """The read the frames agree on so far, for asking the backend before the vehicle leaves.

        None once the pass has been reported, and while too few frames were seen to count.
        """
        if not self._active or self._reported or self._seen < self._settings.min_frames:
            return None
        winner = vote(self._reads, self._settings.rule)
        if winner is None or self._first is None or not self._pictures:
            return None
        best = self._pictures.get(winner.digits) or max(
            self._pictures.values(), key=lambda o: o.score
        )
        return Leading(
            started=self._first,
            camera_id=best.camera_id,
            captured_at=best.captured_at,
            digits=winner.digits,
            letters=best.read.letters if best.read is not None else None,
            confidence=winner.confidence,
            agreeing=winner.agreeing,
        )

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
            self._reads.append(
                FrameVote(
                    observation.read.digits,
                    observation.read.confidence,
                    observation.plate_sharpness,
                )
            )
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

    def _judge(self) -> Judgement | None:
        if self._seen < self._settings.min_frames:
            logger.info(
                "ignored a pass seen in %d frames (needs %d)", self._seen, self._settings.min_frames
            )
            return None
        winner = vote(self._reads, self._settings.rule)
        if winner is None:
            decision = EdgeDecision.HELD if self._plates else EdgeDecision.NO_PLATE
            digits, confidence, agreeing = None, None, 0
        else:
            digits, confidence, agreeing = winner.digits, winner.confidence, winner.agreeing
            decision = EdgeDecision.READ  # the backend judges it, so an unsure read is asked too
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
