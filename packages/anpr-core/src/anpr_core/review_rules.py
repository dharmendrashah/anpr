"""Rules every route that changes a reviewed picture must follow, kept in one place.

A person's decision (`ReviewAnswer`) arrives from the gate list, the training pictures or a bulk
check. All three are judged by `validate_capture_review`, written to the image by `apply_answer`
and compared with the device's read by `outcome`, so no route can drift from another.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from anpr_core.edge import CaptureOutcome, EdgeEvent
from anpr_core.front_rules import REAR_SIDE, TRUCK_FRONT, rear_on_front
from anpr_core.labels import Annotation
from anpr_core.ocr import split_plate
from anpr_core.records import ImageRecord, NotFrontKind, ReviewStatus

MAX_BOXES = 12
SAME_BOX = 0.01  # boxes this close, in share of the frame, count as unchanged
REAR_ON_FRONT = "a box marked rear or side lies on the front: it is one or the other"


class ExamLocked(Exception):
    """The picture is in the exam, so its labels are fixed. Only `PUT .../exam` lets it out."""

    def __init__(self) -> None:
        super().__init__(
            "this picture is in the exam, so its labels are fixed; "
            "take it out of the exam first (PUT /api/images/<id>/exam)"
        )


class InvalidReview(ValueError):
    """The decision contradicts itself or the boxes. The message says what to change."""


class PictureNotArrived(Exception):
    """The capture's picture file has not reached the hub yet, so there is nothing to label."""

    def __init__(self) -> None:
        super().__init__("the picture has not arrived yet")


def refuse_if_exam(record: ImageRecord | None) -> None:
    """Raise `ExamLocked` for an exam picture. No picture yet (None) is nothing to protect."""
    if record is not None and record.exam:
        raise ExamLocked


@dataclass(frozen=True)
class ReviewAnswer:
    """What a person said about one picture. `front` False means a rear, side or no vehicle."""

    front: bool
    boxes: Sequence[Annotation] = ()
    plate_text: str | None = None
    plate_unreadable: bool = False
    near_enough: bool | None = None
    not_front_kind: NotFrontKind | None = None


def check(answer: ReviewAnswer) -> None:
    """Raise `InvalidReview` unless the answer says one thing and the boxes agree with it."""
    if len(answer.boxes) > MAX_BOXES:
        raise InvalidReview(f"at most {MAX_BOXES} boxes")
    fronts = sum(box.class_id == TRUCK_FRONT for box in answer.boxes)
    if not answer.front:
        if fronts:
            raise InvalidReview("a picture that is not a front has no front box: delete it")
        if answer.plate_text is not None or answer.plate_unreadable:
            raise InvalidReview("a rear or side has no plate to type")
        if answer.near_enough is not None:
            raise InvalidReview("how near it is only matters for a front")
        return
    if answer.not_front_kind is not None:
        raise InvalidReview("what a not-front shows only matters when it is not a front")
    if fronts == 0:
        raise InvalidReview(
            "mark the truck front nearest the camera, one box, or say this is not a front"
        )
    if fronts > 1:
        raise InvalidReview("mark only the vehicle nearest the camera, one truck front per image")
    if rear_on_front(answer.boxes):
        raise InvalidReview(REAR_ON_FRONT)
    if answer.plate_text is not None and answer.plate_unreadable:
        raise InvalidReview("a plate cannot be both typed and unreadable")
    if answer.plate_text is None and not answer.plate_unreadable:
        raise InvalidReview("type the plate number, or tick that it cannot be read")


def validate_capture_review(
    event: EdgeEvent | None, record: ImageRecord | None, answer: ReviewAnswer
) -> None:
    """Everything that can refuse a save, before anything is written.

    Raises `InvalidReview`, `PictureNotArrived` (the capture's file is missing) or `ExamLocked`.
    `event` is None for a picture with no capture; `record` is None while the capture's image has
    not been made yet.
    """
    check(answer)
    if event is not None and (not event.image_uploaded or event.image_uri is None):
        raise PictureNotArrived
    refuse_if_exam(record)


def apply_answer(record: ImageRecord, answer: ReviewAnswer, now: str) -> None:
    """Write the answer onto the image. A not-front keeps only its drawn rear or side boxes."""
    record.near_enough = answer.near_enough
    record.not_front_kind = answer.not_front_kind
    record.status = ReviewStatus.REVIEWED
    record.reviewed_at = now
    record.audit_pending = False
    record.background = not answer.front
    record.plate_box_loose = False  # a person has just looked at the boxes
    if answer.front:
        record.annotations = list(answer.boxes)
        record.plate_text = None if answer.plate_unreadable else answer.plate_text
        record.plate_unreadable = answer.plate_unreadable
    else:
        record.annotations = [box for box in answer.boxes if box.class_id == REAR_SIDE]
        record.plate_text, record.plate_unreadable = None, False
        record.golden = False  # a background example is never part of the exam


def _same_boxes(event: EdgeEvent, answer: ReviewAnswer) -> bool:
    """Did the person leave the device's boxes as they were?"""
    left = list(event.detections)
    if len(answer.boxes) != len(left):
        return False
    for given in answer.boxes:
        for index, seen in enumerate(left):
            if seen.class_id == given.class_id and all(
                abs(getattr(seen.box, side) - getattr(given.box, side)) <= SAME_BOX
                for side in ("cx", "cy", "w", "h")
            ):
                del left[index]
                break
        else:
            return False
    return True


def outcome(event: EdgeEvent, answer: ReviewAnswer) -> CaptureOutcome:
    """What the person's decision says about the device.

    The device reads digits only, so a person adding the letters is not a correction: the read is
    right when the boxes are unchanged and the digits are the same.
    """
    if not answer.front:
        return CaptureOutcome.NOT_FRONT
    if answer.plate_unreadable:
        return CaptureOutcome.UNREADABLE
    typed_digits = split_plate(answer.plate_text or "")[0]
    if _same_boxes(event, answer) and typed_digits == (event.digits or ""):
        return CaptureOutcome.RIGHT
    return CaptureOutcome.CORRECTED
