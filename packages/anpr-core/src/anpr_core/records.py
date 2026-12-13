"""The image record the hub stores, the class list, and how images are grouped."""

from __future__ import annotations

import hashlib
import re
from enum import Enum

from anpr_core.boxes import Box
from anpr_core.labels import Annotation
from pydantic import BaseModel, ConfigDict, Field, field_validator


class ReviewStatus(str, Enum):
    NEW = "new"  # nothing has looked at it yet
    PROPOSED = "proposed"  # an AI model suggested boxes, a human has not reviewed them
    REVIEWED = "reviewed"  # a human confirmed or corrected the boxes
    AUTO_ACCEPTED = "auto_accepted"  # the AI boxes were accepted by the auto-accept rule
    UNUSABLE = "unusable"  # rejected: no vehicle front was found, or a human said so


class ClassMap(BaseModel):
    """The ordered class names. The position in the list is the class id."""

    model_config = ConfigDict(frozen=True)

    names: tuple[str, ...]

    @field_validator("names")
    @classmethod
    def _unique_and_not_empty(cls, names: tuple[str, ...]) -> tuple[str, ...]:
        if not names or any(not name.strip() for name in names):
            raise ValueError("class names must not be empty")
        if len(set(names)) != len(names):
            raise ValueError("class names must be unique")
        return names

    def id_of(self, name: str) -> int:
        try:
            return self.names.index(name)
        except ValueError as error:
            raise KeyError(f"unknown class {name!r}") from error

    def name_of(self, class_id: int) -> str:
        if not 0 <= class_id < len(self.names):
            raise KeyError(f"unknown class id {class_id}")
        return self.names[class_id]


class NotFrontKind(str, Enum):
    """What a capture that is not a front shows. A rear or side must never reach the plate steps."""

    REAR = "rear"
    SIDE = "side"
    NO_VEHICLE = "no_vehicle"


MAX_PLATE_DIGITS = 7  # Omani plates run 3 to 7 digits
MIN_BACKEND_DIGITS = 3  # a shorter number is a partial match and never counts
DIGITS_PATTERN = rf"^[0-9]{{1,{MAX_PLATE_DIGITS}}}$"


class ImageRecord(BaseModel):
    """An image in the hub with its AI proposals and its accepted annotations."""

    model_config = ConfigDict(validate_assignment=True)

    id: str
    uri: str
    width: int = Field(gt=0)
    height: int = Field(gt=0)
    device: str
    group: str
    status: ReviewStatus = ReviewStatus.NEW
    proposals: list[Annotation] = Field(default_factory=list)
    annotations: list[Annotation] = Field(default_factory=list)
    # Set on a random share of auto-accepted images so a person can double-check the AI.
    audit_pending: bool = False
    # Part of the frozen test set. Only human-reviewed images may be golden (see assign_splits).
    golden: bool = False
    # When a person last decided on this image (accepted, edited, rejected or sent back).
    reviewed_at: str | None = None
    # What a person reads on the plate: the training text for the plate reader. Never taken from
    # the backend. `plate_unreadable` means too blurred or dirty to read; then there is no text.
    plate_text: str | None = None
    plate_unreadable: bool = False
    # A person said this is not the front of a vehicle (a rear or a side). Kept for training as an
    # example of what to ignore: reviewed, with no boxes, and never golden.
    background: bool = False
    # Where the image came from and what the person who checked it said, so a later job can tell
    # which capture it was, how big the front was, and which camera settings took it. None on
    # images that are not from a gate capture or were checked before these were kept.
    event_id: str | None = None
    captured_at: str | None = None
    near_enough: bool | None = None
    not_front_kind: NotFrontKind | None = None
    front_area: float | None = Field(default=None, ge=0.0, le=1.0)
    settings_version: int | None = Field(default=None, ge=0)
    # Part of the exam: kept out of every training and validation set (see splits).
    exam: bool = False
    # The digits the backend confirmed for this capture (a full-digit match), and where the plate
    # is. Kept apart from `plate_text`: a person's typed text always wins and decides the test set.
    backend_digits: str | None = Field(
        default=None, pattern=rf"^[0-9]{{{MIN_BACKEND_DIGITS},{MAX_PLATE_DIGITS}}}$"
    )
    backend_plate: Box | None = None
    # The vehicle front the gate found around that plate, when the backend confirmed the digits.
    backend_front: Box | None = None
    # The person-drawn plate box is much bigger than the plate. The plate finder leaves the
    # picture out; the front finder and the digit reader still use it. A review save clears it.
    plate_box_loose: bool = False

    def training_labels(self) -> list[Annotation] | None:
        """The labels to train on, or None when the image is not trusted yet.

        Only a human review or the auto-accept rule makes the annotations usable.
        An empty list is a valid answer: it means a reviewed image with no objects.
        """
        if self.status in (ReviewStatus.REVIEWED, ReviewStatus.AUTO_ACCEPTED):
            return list(self.annotations)
        return None


# Digits then Latin letters, as on Omani plates (for example 1871, 625AK, 33173).
PLATE_PATTERN = re.compile(rf"[0-9]{{1,{MAX_PLATE_DIGITS}}}[A-Z]{{0,3}}")


def normalize_plate(text: str) -> str:
    """Upper case, without spaces or dashes. Raises ValueError when it cannot be a plate."""
    cleaned = re.sub(r"[\s\-]", "", text).upper()
    if not PLATE_PATTERN.fullmatch(cleaned):
        raise ValueError("a plate is digits followed by letters, for example 1871 or 283KH")
    return cleaned


def suggest_plate(uri: str) -> str | None:
    """What the device read, from its file name `YYYYMMDD_HHMMSS_micro_<plate>_<kind>.jpg`.

    Only a suggestion for the person typing: the old reader is often wrong about the letters.
    """
    tokens = uri.rsplit("/", 1)[-1].rsplit(".", 1)[0].split("_")
    if len(tokens) < 5 or not tokens[0].isdigit():
        return None
    try:
        return normalize_plate(tokens[3])
    except ValueError:
        return None


def image_id_for(uri: str) -> str:
    """A stable id for an image, so importing the same file twice never duplicates it."""
    return hashlib.sha1(uri.encode("utf-8"), usedforsecurity=False).hexdigest()[:16]


def group_key(device: str, file_name: str) -> str:
    """The key that keeps frames of one vehicle together.

    Device images are named `YYYYMMDD_HHMMSS_micro_<plate>_<kind>.jpg`. The crop and the frame of
    one detection, and repeat passes of the same plate on the same day, share a key, so they
    always land on the same side of a train/validation split.
    """
    tokens = file_name.rsplit(".", 1)[0].split("_")
    if len(tokens) >= 5 and tokens[0].isdigit():
        return f"{device}/{tokens[0]}/{tokens[3]}"
    return f"{device}/{file_name.rsplit('.', 1)[0]}"
