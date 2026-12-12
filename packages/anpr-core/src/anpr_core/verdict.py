"""Does one model beat another? The answer in plain words, with the numbers side by side.

The decision is `check_promotion`, the one rule the Promote button uses. This module adds the
sentence and the table a person reads, and never decides anything itself.
"""

from __future__ import annotations

from typing import Literal

from anpr_core.model_types import model_type
from anpr_core.models import ModelRecord
from anpr_core.registry import check_promotion
from pydantic import BaseModel, ConfigDict


class Measure(BaseModel):
    model_config = ConfigDict(frozen=True)

    label: str
    unit: Literal["score", "percent"]  # a finder score is 0 to 1; a reader share is a percent
    base: float | None  # the chosen model; None when it has no such number
    other: float | None
    worse: bool  # the other model is lower on this measure


class Verdict(BaseModel):
    model_config = ConfigDict(frozen=True)

    passes: bool
    headline: str  # one sentence
    reasons: list[str]  # why not, in plain words; empty when it passes
    measures: list[Measure]
    images: int | None  # size of the golden set the other model was scored on


def compare(other: ModelRecord, base: ModelRecord | None) -> Verdict:
    """Is `other` better than `base`, the model chosen now? Changes nothing."""
    if base is not None and other.task != base.task:
        raise ValueError("only two models of one type can be compared")
    decision = check_promotion(other, base)
    measures = _measures(other, base)
    images = other.metrics.images if other.metrics else other.ocr.images if other.ocr else None
    reasons = [] if decision.promote else list(decision.reasons)
    return Verdict(
        passes=decision.promote,
        headline=_headline(other, base, decision.promote, reasons),
        reasons=reasons,
        measures=measures,
        images=images,
    )


def _headline(
    other: ModelRecord, base: ModelRecord | None, passes: bool, reasons: list[str]
) -> str:
    if other.metrics is None and other.ocr is None:
        return "No golden-set score. Cannot be compared."
    if model_type(other.task).kind == "finder":
        if passes and other.task == "truck_front":
            return "Passed the front exam. The kinds both models find did not get worse."
        if passes and other.metrics and base and base.metrics:
            gain = other.metrics.map50_95 - base.metrics.map50_95
            return f"Better by {gain:.3f} finder score. No class got worse."
    elif other.ocr is not None:
        if passes and base is None:
            return f"Can be the first chosen reader: {other.ocr.exact:.1%} read exactly."
        if passes and base is not None and base.ocr is not None:
            return f"Better: {other.ocr.exact:.1%} against {base.ocr.exact:.1%}."
    return "Not better: " + "; ".join(reasons) + "." if reasons else "Not better."


def _measures(other: ModelRecord, base: ModelRecord | None) -> list[Measure]:
    rows: list[Measure] = []
    if other.metrics is not None:
        old = base.metrics if base else None
        new = other.metrics
        rows.append(_row("Score", "score", old.map50_95 if old else None, new.map50_95))
        rows.append(_row("Loose score", "score", old.map50 if old else None, new.map50))
        old_classes = old.per_class_map50_95 if old else {}
        for name in sorted(set(new.per_class_map50_95) | set(old_classes)):
            rows.append(
                _row(
                    f"Class {name}",
                    "score",
                    old_classes.get(name),
                    new.per_class_map50_95.get(name),
                )
            )
    if other.ocr is not None:
        reader = base.ocr if base else None
        got = other.ocr
        exact = reader.exact if reader else None
        if other.task == "plate_digits":
            rows.append(_row("Digits read exactly", "percent", exact, got.exact))
        else:
            rows.append(_row("Whole plates exact", "percent", exact, got.exact))
            rows.append(
                _row(
                    "Digits exact",
                    "percent",
                    reader.digits_exact if reader else None,
                    got.digits_exact,
                )
            )
            rows.append(
                _row(
                    "Letters exact",
                    "percent",
                    reader.letters_exact if reader else None,
                    got.letters_exact,
                )
            )
    return rows


def _row(
    label: str, unit: Literal["score", "percent"], base: float | None, other: float | None
) -> Measure:
    worse = base is not None and other is not None and other < base
    return Measure(label=label, unit=unit, base=base, other=other, worse=worse)
