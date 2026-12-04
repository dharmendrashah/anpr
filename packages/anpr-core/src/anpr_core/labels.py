"""One labelled object, and the plain-text YOLO label format that stores a list of them."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Literal

from anpr_core.boxes import Box
from pydantic import BaseModel, ConfigDict, Field, ValidationError

Origin = Literal["ai", "human"]


class LabelFormatError(ValueError):
    """A YOLO label file could not be read. The message names the offending line."""


class Annotation(BaseModel):
    """A box with a class. `origin` says who produced it; `confidence` is set for AI boxes."""

    model_config = ConfigDict(frozen=True)

    class_id: int = Field(ge=0)
    box: Box
    confidence: float | None = Field(default=None, ge=0.0, le=1.0)
    origin: Origin = "human"


def format_yolo(annotations: Sequence[Annotation]) -> str:
    """Write annotations as YOLO text: one `class cx cy w h` line each. No objects gives ''."""
    lines = [
        f"{a.class_id} {a.box.cx:.6f} {a.box.cy:.6f} {a.box.w:.6f} {a.box.h:.6f}"
        for a in annotations
    ]
    return "\n".join(lines) + "\n" if lines else ""


def parse_yolo(text: str, *, origin: Origin = "human") -> list[Annotation]:
    """Read YOLO text. Blank lines are ignored; any other bad line raises LabelFormatError."""
    annotations: list[Annotation] = []
    for number, line in enumerate(text.splitlines(), start=1):
        if not line.strip():
            continue
        parts = line.split()
        if len(parts) != 5:
            raise LabelFormatError(f"line {number}: expected 5 values, found {len(parts)}")
        try:
            class_id = int(parts[0])
            cx, cy, w, h = (float(value) for value in parts[1:])
            annotations.append(
                Annotation(class_id=class_id, box=Box(cx=cx, cy=cy, w=w, h=h), origin=origin)
            )
        except (ValueError, ValidationError) as error:
            raise LabelFormatError(f"line {number}: {error}") from error
    return annotations
