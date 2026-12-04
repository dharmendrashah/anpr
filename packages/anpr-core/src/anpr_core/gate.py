"""The promotion gate: may a candidate model replace the champion?"""

from __future__ import annotations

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


def decide(candidate: Metrics, champion: Metrics, config: GateConfig | None = None) -> Decision:
    """Promote only when every rule passes. All failed rules are reported, not just the first."""
    rules = config or GateConfig()
    problems: list[str] = []

    if candidate.golden_version != champion.golden_version:
        problems.append("candidate and champion were not measured on the same golden set")
    if candidate.images < rules.min_images:
        problems.append(
            f"golden set has {candidate.images} images, need at least {rules.min_images}"
        )
    if candidate.per_class_map50_95.keys() != champion.per_class_map50_95.keys():
        problems.append("candidate and champion do not cover the same classes")

    gain = candidate.map50_95 - champion.map50_95
    if gain < rules.min_gain:
        problems.append(f"mAP50-95 gain {gain:+.4f} is below the required {rules.min_gain:+.4f}")

    for name in sorted(candidate.per_class_map50_95.keys() & champion.per_class_map50_95.keys()):
        drop = champion.per_class_map50_95[name] - candidate.per_class_map50_95[name]
        if drop > rules.max_class_regression:
            problems.append(f"class {name!r} got worse by {drop:.4f}")

    return Decision(promote=not problems, reasons=tuple(problems))
