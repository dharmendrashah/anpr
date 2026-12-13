import pytest
from anpr_core.boxes import Box
from anpr_core.edge import CaptureOutcome, EdgeEvent
from anpr_core.labels import Annotation
from anpr_core.records import ImageRecord, NotFrontKind, ReviewStatus
from anpr_core.review_rules import (
    MAX_BOXES,
    ExamLocked,
    InvalidReview,
    PictureNotArrived,
    ReviewAnswer,
    apply_answer,
    check,
    outcome,
    refuse_if_exam,
    validate_capture_review,
)


def _record(**changes: object) -> ImageRecord:
    record = ImageRecord(id="a", uri="gs://hub/a.jpg", width=10, height=10, device="d", group="g")
    return record.model_copy(update=changes)


def test_an_exam_picture_is_refused_and_the_message_names_the_way_out() -> None:
    with pytest.raises(ExamLocked, match="PUT /api/images/<id>/exam"):
        refuse_if_exam(_record(exam=True))


@pytest.mark.parametrize("record", [_record(), _record(golden=True), None])
def test_any_other_picture_and_no_picture_pass(record: ImageRecord | None) -> None:
    refuse_if_exam(record)


# --- the answer checks, the picture checks and what an answer writes ---

PLATE, TRUCK, REAR = 0, 1, 2


def _box(
    class_id: int, cx: float = 0.5, cy: float = 0.5, w: float = 0.3, h: float = 0.3
) -> Annotation:
    return Annotation(class_id=class_id, box=Box(cx=cx, cy=cy, w=w, h=h))


TOO_MANY = [_box(PLATE, cx=0.3 + 0.03 * n) for n in range(MAX_BOXES)]
TOO_MANY.append(_box(TRUCK))


def _front(**changes: object) -> ReviewAnswer:
    answer = ReviewAnswer(
        front=True, boxes=(_box(TRUCK), _box(PLATE, cy=0.6, w=0.1, h=0.04)), plate_text="1871"
    )
    return ReviewAnswer(**{**answer.__dict__, **changes})


def _event(**changes: object) -> EdgeEvent:
    base: dict[str, object] = {
        "id": "e1",
        "device_id": "gate-1",
        "gate": "WB01 in",
        "camera_id": "cam",
        "captured_at": "2026-12-04T19:59:30Z",
        "received_at": "2026-12-04T19:59:31Z",
        "decision": "held",
        "digits": "1871",
        "detections": [_box(TRUCK), _box(PLATE, cy=0.6, w=0.1, h=0.04)],
        "image_uri": "gs://hub/a.jpg",
        "image_uploaded": True,
    }
    return EdgeEvent.model_validate({**base, **changes})


def test_a_front_with_one_front_box_and_a_plate_passes() -> None:
    check(_front())
    check(_front(plate_text=None, plate_unreadable=True))


@pytest.mark.parametrize(
    ("answer", "words"),
    [
        (_front(boxes=()), "truck front"),
        (_front(boxes=(_box(TRUCK), _box(TRUCK, cx=0.2))), "nearest the camera"),
        (_front(boxes=(_box(TRUCK), _box(REAR))), "one or the other"),
        (
            _front(boxes=tuple(TOO_MANY)),
            "at most",
        ),
        (_front(plate_text=None), "type the plate"),
        (_front(plate_unreadable=True), "both typed and unreadable"),
        (_front(not_front_kind=NotFrontKind.REAR), "only matters when it is not a front"),
        (ReviewAnswer(front=False, boxes=(_box(TRUCK),)), "no front box"),
        (ReviewAnswer(front=False, plate_text="1871"), "no plate"),
        (ReviewAnswer(front=False, near_enough=True), "only matters for a front"),
    ],
)
def test_a_contradicting_answer_is_refused_with_what_to_change(
    answer: ReviewAnswer, words: str
) -> None:
    with pytest.raises(InvalidReview, match=words):
        check(answer)


def test_a_not_front_may_carry_a_kind_and_rear_boxes_but_no_front() -> None:
    check(ReviewAnswer(front=False, not_front_kind=NotFrontKind.SIDE, boxes=(_box(REAR),)))
    check(ReviewAnswer(front=False))


def test_a_capture_whose_file_has_not_arrived_is_refused_before_anything_else_is_asked() -> None:
    with pytest.raises(PictureNotArrived):
        validate_capture_review(_event(image_uploaded=False), None, _front())
    with pytest.raises(InvalidReview):
        validate_capture_review(_event(image_uploaded=False), None, _front(boxes=()))


def test_an_exam_picture_is_refused_by_the_one_check_with_or_without_a_capture() -> None:
    with pytest.raises(ExamLocked):
        validate_capture_review(_event(), _record(exam=True), _front())
    with pytest.raises(ExamLocked):
        validate_capture_review(None, _record(exam=True), _front())
    validate_capture_review(None, _record(), _front())


def test_a_front_is_written_with_its_boxes_and_plate_and_clears_the_old_not_front_flag() -> None:
    record = _record(background=True, golden=True)
    apply_answer(record, _front(near_enough=True), "2026-12-05T00:00:00Z")
    assert (record.status, record.background, record.golden, record.near_enough) == (
        ReviewStatus.REVIEWED,
        False,
        True,
        True,
    )
    assert (len(record.annotations), record.plate_text, record.reviewed_at) == (
        2,
        "1871",
        "2026-12-05T00:00:00Z",
    )


def test_saving_a_picture_clears_the_loose_plate_box_mark() -> None:
    record = _record(plate_box_loose=True)
    apply_answer(record, _front(), "2026-12-05T00:00:00Z")
    assert record.plate_box_loose is False


def test_a_not_front_keeps_only_its_rear_boxes_and_leaves_the_golden_set() -> None:
    record = _record(golden=True, plate_text="1871", near_enough=True)
    answer = ReviewAnswer(
        front=False, not_front_kind=NotFrontKind.REAR, boxes=(_box(REAR), _box(PLATE))
    )
    apply_answer(record, answer, "2026-12-05T00:00:00Z")
    assert [a.class_id for a in record.annotations] == [REAR]
    assert (record.background, record.golden, record.plate_text, record.near_enough) == (
        True,
        False,
        None,
        None,
    )
    assert record.not_front_kind is NotFrontKind.REAR


def test_the_outcome_is_right_for_the_devices_boxes_and_digits_else_corrected() -> None:
    event = _event()
    assert outcome(event, _front()) is CaptureOutcome.RIGHT
    assert (
        outcome(event, _front(plate_text="1871AK")) is CaptureOutcome.RIGHT
    )  # letters are not a correction
    assert outcome(event, _front(plate_text="1872")) is CaptureOutcome.CORRECTED
    moved = (_box(TRUCK, cx=0.6), _box(PLATE, cy=0.6, w=0.1, h=0.04))
    assert outcome(event, _front(boxes=moved)) is CaptureOutcome.CORRECTED
    assert (
        outcome(event, _front(plate_text=None, plate_unreadable=True)) is CaptureOutcome.UNREADABLE
    )
    assert outcome(event, ReviewAnswer(front=False)) is CaptureOutcome.NOT_FRONT
