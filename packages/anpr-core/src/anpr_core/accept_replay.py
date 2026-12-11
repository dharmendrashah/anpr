"""Replay logged vehicle passes through accept rules and measure what each would have done.

A pass is a list of frame reads and, for the ones a person typed, the plate. For each rule this
reports how many passes it would accept (coverage), how many of those were right, and an exact
upper bound on how often it is wrong. It never picks a rule: with a few hundred passes the
differences between rules are often smaller than the doubt, and a person has to see that.
It does no I/O.
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from anpr_core.accept_policy import TODAY, AcceptRule, FrameVote, accepts, vote
from anpr_core.edge import CaptureOutcome, EdgeDecision, EdgeEvent
from anpr_core.intervals import upper_bound
from anpr_core.records import ImageRecord

BLURRY_BELOW = 0.8  # mean plate sharpness of a pass's frames, from the live distribution
SHARP_FROM = 1.5
BANDS = ("blurry", "middle", "sharp", "unknown")

_LEADING_DIGITS = re.compile(r"[0-9]+")


def typed_digits(text: str | None) -> str | None:
    """The digits a person typed (the reader reads digits only), or None when there are none."""
    match = _LEADING_DIGITS.match(text or "")
    return match.group(0) if match else None


@dataclass(frozen=True)
class ReplayPass:
    id: str
    device: str
    reads: tuple[FrameVote, ...]  # the frames that read something
    truth: str  # the digits a person typed
    frame_sharpness: tuple[float, ...] = ()  # of every logged frame, for the blur band
    logged_digits: str | None = None  # what the gate decided at the time
    logged_accepted: bool = False


def band_of(item: ReplayPass) -> str:
    if not item.frame_sharpness:
        return "unknown"
    mean = sum(item.frame_sharpness) / len(item.frame_sharpness)
    if mean < BLURRY_BELOW:
        return "blurry"
    return "middle" if mean < SHARP_FROM else "sharp"


@dataclass(frozen=True)
class Tally:
    passes: int = 0
    accepted: int = 0
    wrong: int = 0

    @property
    def correct(self) -> int:
        return self.accepted - self.wrong

    @property
    def coverage(self) -> float | None:
        return self.accepted / self.passes if self.passes else None

    @property
    def accuracy(self) -> float | None:
        return self.correct / self.accepted if self.accepted else None

    @property
    def wrong_upper_bound(self) -> float | None:
        """95% upper bound on the share of accepted reads that are wrong."""
        return upper_bound(self.wrong, self.accepted) if self.accepted else None


@dataclass(frozen=True)
class RuleResult:
    name: str
    rule: AcceptRule
    total: Tally
    by_band: Mapping[str, Tally]


def decide(item: ReplayPass, rule: AcceptRule) -> tuple[str | None, bool]:
    """The digits the rule would use and whether it would accept them."""
    result = vote(item.reads, rule)
    if result is None:
        return None, False
    return result.digits, accepts(result, rule)


def replay(passes: Sequence[ReplayPass], rules: Mapping[str, AcceptRule]) -> list[RuleResult]:
    results = []
    for name, rule in rules.items():
        cells = {band: [0, 0, 0] for band in BANDS}
        for item in passes:
            digits, accepted = decide(item, rule)
            cell = cells[band_of(item)]
            cell[0] += 1
            cell[1] += accepted
            cell[2] += accepted and digits != item.truth
        tallies = {band: Tally(*cell) for band, cell in cells.items()}
        total = Tally(*(sum(cell[i] for cell in cells.values()) for i in range(3)))
        results.append(RuleResult(name, rule, total, tallies))
    return results


def reproduction(passes: Sequence[ReplayPass]) -> tuple[int, int]:
    """How many passes today's rule decides on the logged frames as the gate did at the time.

    Fewer than all means the log lost something (it keeps 30 frames) or the gate ran another rule.
    """
    same = 0
    for item in passes:
        digits, accepted = decide(item, TODAY)
        if accepted == item.logged_accepted and (not accepted or digits == item.logged_digits):
            same += 1
    return same, len(passes)


NAMED_RULES: dict[str, AcceptRule] = {
    "today": TODAY,
    "confidence 0.90": AcceptRule(read_confidence=0.90),
    "confidence 0.95": AcceptRule(read_confidence=0.95),
    "2 agreeing frames": AcceptRule(min_agreeing=2),
    "3 agreeing frames": AcceptRule(min_agreeing=3),
    "contested share 0.3": AcceptRule(contested_share=0.3),
    "contested share 0.2": AcceptRule(contested_share=0.2),
    "blurry needs 0.95": AcceptRule(blurry_below=BLURRY_BELOW, blurry_confidence=0.95),
}


def passes_from_events(
    events: Sequence[EdgeEvent], records: Mapping[str, ImageRecord]
) -> list[ReplayPass]:
    """The checked passes that logged their frames and have a plate a person typed.

    A pass a person called not-a-front or unreadable has no truth to compare with, so it is left
    out. The plate comes from the training image when the check made one, else from the check.
    """
    passes = []
    for event in events:
        review = event.review
        if not event.frames or review is None:
            continue
        if review.outcome in (CaptureOutcome.NOT_FRONT, CaptureOutcome.UNREADABLE):
            continue
        record = records.get(review.image_id) if review.image_id else None
        truth = typed_digits(record.plate_text if record else None) or typed_digits(review.plate)
        if truth is None:
            continue
        reads = tuple(
            FrameVote(f.digits, f.confidence, f.sharpness)
            for f in event.frames
            if f.digits is not None and f.confidence is not None
        )
        passes.append(
            ReplayPass(
                id=event.id,
                device=event.device_id,
                reads=reads,
                truth=truth,
                frame_sharpness=tuple(f.sharpness for f in event.frames if f.sharpness is not None),
                logged_digits=event.digits,
                logged_accepted=event.decision is EdgeDecision.READ,
            )
        )
    return passes
