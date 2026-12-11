"""Score a candidate front detector against the champion on the exam.

Pure arithmetic over decisions that were already made: for each exam image, did the champion keep
a front, and did the candidate. Running the detectors is somebody else's job; this only decides
whether the candidate fixed enough false fronts without losing real ones. One rule, written here.
"""

from __future__ import annotations

from math import comb
from typing import Literal

from anpr_core.intervals import upper_bound
from pydantic import BaseModel, ConfigDict

MIN_FALSE_FRONTS = 21  # fewer false fronts and the exam cannot tell a fix from luck
FIX_SHARE = 1 / 3  # a pass fixes at least this share of the champion's false fronts
ALPHA = 0.05
MAX_LOSS_BOUND = 0.03  # upper bound on the share of the champion's near fronts a candidate loses
MIN_NEAR_FRONTS = 160
MIN_REJECTED_SET = 30  # confirmed non-fronts the champion already rejected
MAX_NEWLY_ACCEPTED = 1  # of those, how many the candidate may start accepting
MIN_REPRODUCTION = 0.99  # the champion must keep what it kept at the gate, on the stored frames
FLEET_MIN_FALSE_FRONTS = 60
FLEET_MAX_STILL_ACCEPTED = 0.25  # upper bound on the share of false fronts still accepted

Truth = Literal["non_front", "near_front"]
Source = Literal["exam", "rejected"]


class ExamItem(BaseModel):
    """One exam image and what each detector decided. `truth` is what a person said it shows."""

    model_config = ConfigDict(frozen=True)

    id: str
    truth: Truth
    champion_accepts: bool
    candidate_accepts: bool
    source: Source = "exam"


class FrontExamResult(BaseModel):
    model_config = ConfigDict(frozen=True)

    false_fronts: int  # non-fronts the champion accepts
    fixed: int  # of those, the candidate rejects
    still_accepted: int
    newly_accepted: int  # non-fronts the champion rejects and the candidate accepts, in the exam
    p_value: float | None  # exact two-sided sign test on fixed against newly accepted
    near_fronts: int  # near fronts the champion accepts
    lost: int  # of those, the candidate rejects
    loss_upper_bound: float | None
    champion_reproduces: float | None  # share of exam images the champion still accepts
    rejected_set: int
    rejected_set_newly_accepted: int
    decidable: bool
    passed: bool
    fleet_ready: bool
    still_accepted_upper_bound: float | None
    reasons: list[str]  # why it did not pass, in plain words


def sign_test_p(fixed: int, broken: int) -> float:
    """Two-sided exact p-value that `fixed` against `broken` is an even split (a paired test)."""
    if fixed < 0 or broken < 0:
        raise ValueError("counts must not be negative")
    n = fixed + broken
    if n == 0:
        return 1.0
    tail = sum(comb(n, i) for i in range(min(fixed, broken) + 1)) / (1 << n)
    return min(1.0, 2 * tail)


def score_front_exam(items: list[ExamItem]) -> FrontExamResult:
    exam = [i for i in items if i.source == "exam"]
    non_fronts = [i for i in exam if i.truth == "non_front"]
    near = [i for i in exam if i.truth == "near_front" and i.champion_accepts]
    rejected = [i for i in items if i.source == "rejected" and i.truth == "non_front"]

    false_fronts = [i for i in non_fronts if i.champion_accepts]
    fixed = sum(not i.candidate_accepts for i in false_fronts)
    newly = sum(i.candidate_accepts for i in non_fronts if not i.champion_accepts)
    lost = sum(not i.candidate_accepts for i in near)
    rejected_newly = sum(i.candidate_accepts for i in rejected)
    still = len(false_fronts) - fixed

    p_value = sign_test_p(fixed, newly) if false_fronts else None
    loss_bound = upper_bound(lost, len(near)) if near else None
    still_bound = upper_bound(still, len(false_fronts)) if false_fronts else None
    reproduces = sum(i.champion_accepts for i in exam) / len(exam) if exam else None
    decidable = len(false_fronts) >= MIN_FALSE_FRONTS

    reasons: list[str] = []
    if not decidable:
        reasons.append(f"only {len(false_fronts)} false fronts; at least {MIN_FALSE_FRONTS} needed")
    elif p_value is not None and p_value >= ALPHA:
        reasons.append(f"the fixes could be luck (p = {p_value:.3f})")
    if decidable and fixed < -(-len(false_fronts) // 3):  # a third, rounded up
        reasons.append(f"fixed {fixed} of {len(false_fronts)}; at least a third needed")
    if len(near) < MIN_NEAR_FRONTS:
        reasons.append(f"only {len(near)} near fronts; at least {MIN_NEAR_FRONTS} needed")
    elif loss_bound is not None and loss_bound > MAX_LOSS_BOUND:
        reasons.append(f"{lost} near fronts lost; the loss could be {loss_bound:.1%}")
    if reproduces is not None and reproduces < MIN_REPRODUCTION:
        reasons.append(
            f"the champion keeps only {reproduces:.1%} of what it kept at the gate;"
            f" at least {MIN_REPRODUCTION:.0%} needed, so the scorer does not match the gate"
        )
    if len(rejected) < MIN_REJECTED_SET:
        reasons.append(f"rejected set has {len(rejected)}; at least {MIN_REJECTED_SET} needed")
    elif rejected_newly > MAX_NEWLY_ACCEPTED:
        reasons.append(f"{rejected_newly} rejected non-fronts newly accepted")

    passed = not reasons
    fleet = (
        passed
        and len(false_fronts) >= FLEET_MIN_FALSE_FRONTS
        and still_bound is not None
        and still_bound <= FLEET_MAX_STILL_ACCEPTED
    )
    return FrontExamResult(
        false_fronts=len(false_fronts),
        fixed=fixed,
        still_accepted=still,
        newly_accepted=newly,
        p_value=p_value,
        near_fronts=len(near),
        lost=lost,
        loss_upper_bound=loss_bound,
        champion_reproduces=reproduces,
        rejected_set=len(rejected),
        rejected_set_newly_accepted=rejected_newly,
        decidable=decidable,
        passed=passed,
        fleet_ready=fleet,
        still_accepted_upper_bound=still_bound,
        reasons=reasons,
    )
