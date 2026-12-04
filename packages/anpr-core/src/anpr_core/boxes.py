"""A bounding box in the normalised form YOLO uses: centre, width and height, all in 0..1."""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, model_validator

_TOLERANCE = 1e-5


class Box(BaseModel):
    """A box inside an image. Coordinates are fractions of the image width and height."""

    model_config = ConfigDict(frozen=True)

    cx: float
    cy: float
    w: float
    h: float

    @model_validator(mode="after")
    def _inside_image(self) -> Box:
        if self.w <= 0 or self.h <= 0:
            raise ValueError("box width and height must be positive")
        left, right = self.cx - self.w / 2, self.cx + self.w / 2
        top, bottom = self.cy - self.h / 2, self.cy + self.h / 2
        if min(left, top) < -_TOLERANCE or max(right, bottom) > 1 + _TOLERANCE:
            raise ValueError("box must lie inside the image")
        return self

    @classmethod
    def from_xyxy(
        cls, x1: float, y1: float, x2: float, y2: float, *, width: int, height: int
    ) -> Box:
        """Build a box from pixel corners. The corners are clipped to the image first."""
        if width <= 0 or height <= 0:
            raise ValueError("image width and height must be positive")
        left, right = sorted((max(0.0, min(x1, width)), max(0.0, min(x2, width))))
        top, bottom = sorted((max(0.0, min(y1, height)), max(0.0, min(y2, height))))
        if right - left <= 0 or bottom - top <= 0:
            raise ValueError("box is empty after clipping to the image")
        return cls(
            cx=(left + right) / 2 / width,
            cy=(top + bottom) / 2 / height,
            w=(right - left) / width,
            h=(bottom - top) / height,
        )

    def to_xyxy(self, *, width: int, height: int) -> tuple[float, float, float, float]:
        """Return pixel corners (left, top, right, bottom) for an image of this size."""
        return (
            (self.cx - self.w / 2) * width,
            (self.cy - self.h / 2) * height,
            (self.cx + self.w / 2) * width,
            (self.cy + self.h / 2) * height,
        )

    def iou(self, other: Box) -> float:
        """Intersection over union, 0 when the boxes do not overlap."""
        ax1, ay1, ax2, ay2 = self.to_xyxy(width=1, height=1)
        bx1, by1, bx2, by2 = other.to_xyxy(width=1, height=1)
        inter_w = max(0.0, min(ax2, bx2) - max(ax1, bx1))
        inter_h = max(0.0, min(ay2, by2) - max(ay1, by1))
        inter = inter_w * inter_h
        union = self.w * self.h + other.w * other.h - inter
        return inter / union if union > 0 else 0.0
