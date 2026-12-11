import pytest
from anpr_core.records import ImageRecord
from anpr_core.review_rules import ExamLocked, refuse_if_exam


def _record(**changes: object) -> ImageRecord:
    record = ImageRecord(id="a", uri="gs://hub/a.jpg", width=10, height=10, device="d", group="g")
    return record.model_copy(update=changes)


def test_an_exam_picture_is_refused_and_the_message_names_the_way_out() -> None:
    with pytest.raises(ExamLocked, match="PUT /api/images/<id>/exam"):
        refuse_if_exam(_record(exam=True))


@pytest.mark.parametrize("record", [_record(), _record(golden=True), None])
def test_any_other_picture_and_no_picture_pass(record: ImageRecord | None) -> None:
    refuse_if_exam(record)
