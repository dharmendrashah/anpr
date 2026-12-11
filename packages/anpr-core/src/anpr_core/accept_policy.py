"""When the gate trusts a read: the vote over the frames of one pass, and the rule that accepts it.

One implementation for the gate and for the replay tool, so what is measured offline is what the
gate does. The defaults are today's rule. It does no I/O.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

CONTESTED_CAP = 0.5  # the confidence a contested pass is limited to: it is held


@dataclass(frozen=True)
class FrameVote:
    """What one frame read: digits, how sure the reader was, how sharp the plate was."""

    digits: str
    confidence: float
    sharpness: float | None = None


@dataclass(frozen=True)
class AcceptRule:
    """Four knobs. The defaults are the rule the gates run today."""

    read_confidence: float = 0.85  # the winner's mean confidence must reach this
    contested_share: float = 0.5  # a rival with this share of the winner's weight holds the pass
    min_agreeing: int = 1  # frames that must have read the winning digits
    # A blurry plate (mean sharpness of the winning frames below `blurry_below`) needs a higher
    # confidence. Off when `blurry_below` is None.
    blurry_below: float | None = None
    blurry_confidence: float = 0.95

    def __post_init__(self) -> None:
        if not 0.0 < self.read_confidence <= 1.0 or not 0.0 < self.blurry_confidence <= 1.0:
            raise ValueError("confidences must be above 0 and at most 1")
        if not 0.0 < self.contested_share <= 1.0:
            raise ValueError("contested_share must be above 0 and at most 1")
        if self.min_agreeing < 1:
            raise ValueError("min_agreeing must be at least 1")


TODAY = AcceptRule()


@dataclass(frozen=True)
class Vote:
    digits: str
    confidence: float  # mean of the winning frames, capped when contested
    agreeing: int
    sharpness: float | None  # mean sharpness of the winning frames that have one


def vote(frames: Sequence[FrameVote], rule: AcceptRule = TODAY) -> Vote | None:
    """The digits the frames agree on, or None when no frame read anything.

    Frames vote with their confidence. The confidence reported is the mean of the winning frames,
    so one blurred outlier does not spoil a pass the others agree on. When a rival reading carries
    at least `contested_share` of the winner's weight the pass is contested and its confidence is
    capped, so it is held.
    """
    if not frames:
        return None
    weight: dict[str, float] = {}
    for frame in frames:
        weight[frame.digits] = weight.get(frame.digits, 0.0) + frame.confidence
    ranked = sorted(weight, key=lambda d: (weight[d], d), reverse=True)
    winner = ranked[0]
    won = [f for f in frames if f.digits == winner]
    confidence = sum(f.confidence for f in won) / len(won)
    if len(ranked) > 1 and weight[ranked[1]] >= rule.contested_share * weight[winner]:
        confidence = min(confidence, CONTESTED_CAP)
    sharp = [f.sharpness for f in won if f.sharpness is not None]
    return Vote(winner, confidence, len(won), sum(sharp) / len(sharp) if sharp else None)


def accepts(result: Vote, rule: AcceptRule = TODAY) -> bool:
    """True when the gate would use this read instead of holding the pass."""
    needed = rule.read_confidence
    if (
        rule.blurry_below is not None
        and result.sharpness is not None
        and result.sharpness < rule.blurry_below
    ):
        needed = max(needed, rule.blurry_confidence)
    return result.confidence >= needed and result.agreeing >= rule.min_agreeing
