"""The promotion gate: may a candidate model replace the champion?"""

from __future__ import annotations

from anpr_core.front_exam import FrontExamResult
from pydantic import BaseModel, ConfigDict, Field


class Metrics(BaseModel):
    """Detection quality of one model on one golden test set."""

    model_config = ConfigDict(frozen=True)

    golden_version: str
    images: int = Field(ge=0)
    map50: float = Field(ge=0.0, le=1.0)
    map50_95: float = Field(ge=0.0, le=1.0)
    per_class_map50_95: dict[str, float]


class GateConfig(BaseModel):
    model_config = ConfigDict(frozen=True)

    min_images: int = 100  # a smaller test set cannot separate two models
    min_gain: float = 0.005  # the candidate must beat the champion by at least this much mAP50-95
    max_class_regression: float = 0.02  # no single class may get worse by more than this


class Decision(BaseModel):
    model_config = ConfigDict(frozen=True)

    promote: bool
    reasons: tuple[str, ...]


# What a run must clear to be chosen without a person: twice the usual gain on a larger golden set.
AUTO_PROMOTE_GATE = GateConfig(min_images=150, min_gain=2 * GateConfig().min_gain)


def decide(candidate: Metrics, champion: Metrics, config: GateConfig | None = None) -> Decision:
    """Promote only when every rule passes. All failed rules are reported, not just the first."""
    rules = config or GateConfig()
    problems: list[str] = []

    if candidate.golden_version != champion.golden_version:
        problems.append("the two models were scored on different golden sets")
    if candidate.images < rules.min_images:
        problems.append(
            f"the golden set has {candidate.images} pictures, "
            f"the rule needs at least {rules.min_images}"
        )
    if candidate.per_class_map50_95.keys() != champion.per_class_map50_95.keys():
        problems.append("the two models do not learn the same kinds of object")

    gain = candidate.map50_95 - champion.map50_95
    if gain < rules.min_gain:
        problems.append(f"finder score gain {gain:+.4f} is below the {rules.min_gain:+.4f} needed")

    for name in sorted(candidate.per_class_map50_95.keys() & champion.per_class_map50_95.keys()):
        drop = champion.per_class_map50_95[name] - candidate.per_class_map50_95[name]
        if drop > rules.max_class_regression:
            problems.append(f"class {name!r} got worse by {drop:.4f}")

    return Decision(promote=not problems, reasons=tuple(problems))


FRONT_CLASS = "truck_front"


def decide_front(
    candidate: Metrics,
    champion: Metrics,
    champion_id: str,
    exam: FrontExamResult | None,
    exam_ref: str | None,
    config: GateConfig | None = None,
) -> Decision:
    """The front finder is judged by the front exam, not by a gain in finder score.

    The golden set only holds the kinds the chosen finder already knew, so the golden check is
    "not worse" on the kinds both models find, and the front must be one of them. The exam says
    whether the new finder ignores more rears and sides without losing real fronts; it must have
    been run against the model that is chosen now.
    """
    rules = config or GateConfig()
    problems: list[str] = []

    if candidate.golden_version != champion.golden_version:
        problems.append("the two models were scored on different golden sets")
    if candidate.images < rules.min_images:
        problems.append(
            f"the golden set has {candidate.images} pictures, "
            f"the rule needs at least {rules.min_images}"
        )
    shared = sorted(candidate.per_class_map50_95.keys() & champion.per_class_map50_95.keys())
    if FRONT_CLASS not in shared:
        problems.append("the two models do not both find the front, so they cannot be compared")
    for name in shared:
        drop = champion.per_class_map50_95[name] - candidate.per_class_map50_95[name]
        if drop > rules.max_class_regression:
            problems.append(f"class {name!r} got worse by {drop:.4f}")

    if exam is None:
        problems.append("the front exam has not been run on this model")
    elif exam_ref is None or champion_id not in exam_ref:
        problems.append("the front exam was run against a different chosen model")
    elif not exam.passed:
        problems.extend(f"front exam: {reason}" for reason in exam.reasons)

    return Decision(promote=not problems, reasons=tuple(problems))
