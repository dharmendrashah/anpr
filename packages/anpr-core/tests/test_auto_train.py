from datetime import datetime, timedelta, timezone

import pytest
from anpr_core.auto_train import AutoTrainRule, is_due, waiting_since
from anpr_core.boxes import Box
from anpr_core.front_rules import REAR_SIDE
from anpr_core.labels import Annotation
from anpr_core.records import ImageRecord, ReviewStatus

NOW = datetime(2026, 12, 12, 12, 0, tzinfo=timezone.utc)
RULE = AutoTrainRule(min_waiting=100, cooldown=timedelta(hours=24))


def record(
    name: str,
    reviewed_at: str | None,
    *,
    golden: bool = False,
    exam: bool = False,
    status: ReviewStatus = ReviewStatus.REVIEWED,
) -> ImageRecord:
    return ImageRecord(
        id=name,
        uri=f"gs://b/{name}.jpg",
        status=status,
        reviewed_at=reviewed_at,
        golden=golden,
        exam=exam,
        width=10,
        height=10,
        device="d",
        group="g",
    )


def test_counts_only_checks_after_the_last_run() -> None:
    records = [record("a", "2026-12-12T10:00:00Z"), record("b", "2026-12-12T08:00:00Z")]
    assert waiting_since(records, "2026-12-12T09:00:00Z") == 1


def test_golden_exam_and_unreviewed_pictures_do_not_count() -> None:
    records = [
        record("a", "2026-12-12T10:00:00Z", golden=True),
        record("b", "2026-12-12T10:00:00Z", exam=True),
        record("c", "2026-12-12T10:00:00Z", status=ReviewStatus.PROPOSED),
        record("d", None),
    ]
    assert waiting_since(records, "") == 0


def confirmed(name: str, captured_at: str | None, status: ReviewStatus) -> ImageRecord:
    return record(name, None, status=status).model_copy(
        update={"backend_digits": "1871", "captured_at": captured_at}
    )


def test_a_capture_the_backend_confirmed_after_the_last_run_counts() -> None:
    records = [
        confirmed("new", "2026-12-12T10:00:00Z", ReviewStatus.PROPOSED),
        confirmed("old", "2026-12-12T08:00:00Z", ReviewStatus.PROPOSED),
        confirmed("undated", None, ReviewStatus.PROPOSED),
        confirmed("ai", "2026-12-12T10:00:00Z", ReviewStatus.AUTO_ACCEPTED),
        confirmed("unusable", "2026-12-12T10:00:00Z", ReviewStatus.UNUSABLE),
    ]
    assert waiting_since(records, "2026-12-12T09:00:00Z") == 1
    assert waiting_since(records[:3], "") == 2


def test_a_rear_proposal_with_backend_digits_is_not_a_new_capture() -> None:
    rear = confirmed("rear", "2026-12-12T10:00:00Z", ReviewStatus.PROPOSED).model_copy(
        update={
            "background": True,
            "proposals": [Annotation(class_id=REAR_SIDE, box=Box(cx=0.5, cy=0.5, w=0.2, h=0.2))],
        }
    )
    assert waiting_since([rear], "") == 0


def test_not_due_below_the_threshold() -> None:
    assert not is_due(RULE, 99, None, NOW)


def test_due_at_the_threshold_with_no_earlier_run() -> None:
    assert is_due(RULE, 100, None, NOW)


def test_not_due_inside_the_cooldown() -> None:
    assert not is_due(RULE, 500, NOW - timedelta(hours=23), NOW)


def test_due_once_the_cooldown_has_passed() -> None:
    assert is_due(RULE, 100, NOW - timedelta(hours=24), NOW)


def test_a_threshold_of_zero_switches_it_off() -> None:
    assert not is_due(AutoTrainRule(0, timedelta(0)), 10_000, None, NOW)


def test_a_negative_setting_is_refused() -> None:
    with pytest.raises(ValueError, match="min_waiting"):
        AutoTrainRule(-1, timedelta(0))
    with pytest.raises(ValueError, match="cooldown"):
        AutoTrainRule(1, timedelta(hours=-1))
