"""Top-ups take only pictures no training run is known to have seen, and keep the two sets apart."""

from anpr_core.boxes import Box
from anpr_core.jobs import JobKind, JobRecord, JobStatus, newest_training_job
from anpr_core.labels import Annotation
from anpr_core.records import ImageRecord, ReviewStatus
from anpr_core.splits import choose_exam, choose_golden

SINCE = "2026-12-10T12:00:00Z"
BEFORE = "2026-12-10T08:00:00Z"
AFTER = "2026-12-11T08:00:00Z"


def _rec(
    name: str,
    *,
    reviewed: str | None = AFTER,
    group: str | None = None,
    digits: str | None = None,
    status: ReviewStatus = ReviewStatus.REVIEWED,
    captured: str | None = None,
    **changes: object,
) -> ImageRecord:
    record = ImageRecord(
        id=name,
        uri=f"gs://b/{name}.jpg",
        width=100,
        height=100,
        device="gate-d",
        group=group or name,
        status=status,
        annotations=[Annotation(class_id=0, box=Box(cx=0.5, cy=0.5, w=0.2, h=0.1))],
        plate_text=digits,
        reviewed_at=reviewed,
        captured_at=captured,
        event_id=f"ev-{name}",
        near_enough=True,
    )
    return record.model_copy(update=changes)


def _exam(records: list[ImageRecord], since: str | None = SINCE) -> list[str]:
    return choose_exam(records, non_fronts=0, fronts=10, since=since)


def test_without_since_every_checked_picture_can_be_taken() -> None:
    assert _exam([_rec("old", reviewed=BEFORE)], since=None) == ["old"]


def test_only_pictures_checked_after_the_run_started_are_taken() -> None:
    chosen = _exam([_rec("old", reviewed=BEFORE), _rec("new"), _rec("never", reviewed=None)])
    assert chosen == ["new"]


def test_a_picture_touching_an_older_trained_one_is_skipped_by_group_digits_and_time() -> None:
    older = _rec(
        "older", reviewed=BEFORE, group="truck", digits="1871", captured="2026-12-09T10:00:00Z"
    )
    same_group = _rec("same-group", group="truck")
    same_digits = _rec("same-digits", digits="1871", captured="2026-12-11T10:00:00Z")
    neighbour = _rec("neighbour", captured="2026-12-09T10:05:00Z")
    stranger = _rec("stranger", digits="999", captured="2026-12-11T10:00:00Z")
    assert _exam([older, same_group, same_digits, neighbour, stranger]) == ["stranger"]


def test_an_auto_accepted_sibling_with_no_check_time_still_counts_as_seen() -> None:
    sibling = _rec("auto", reviewed=None, status=ReviewStatus.AUTO_ACCEPTED, digits="1871")
    assert _exam([sibling, _rec("new", digits="1871")]) == []


def test_a_picture_that_is_not_trainable_does_not_block_a_new_one() -> None:
    untrusted = _rec("raw", reviewed=BEFORE, status=ReviewStatus.PROPOSED, digits="1871")
    assert _exam([untrusted, _rec("new", digits="1871")]) == ["new"]


def test_a_since_that_leaves_too_few_pictures_adds_fewer_not_an_error() -> None:
    assert choose_exam([_rec("new")], non_fronts=25, fronts=160, since=SINCE) == ["new"]


def test_golden_takes_only_pictures_no_run_has_seen_too() -> None:
    records = [_rec("old", reviewed=BEFORE), _rec("new")]
    assert choose_golden(records, 5, since=SINCE) == ["new"]
    assert sorted(choose_golden(records, 5)) == ["new", "old"]


def test_an_exam_pick_that_touches_a_golden_picture_is_skipped() -> None:
    golden = _rec("g", golden=True, digits="1871")
    assert _exam([golden, _rec("same-digits", digits="1871"), _rec("free")], since=None) == ["free"]


def test_a_golden_pick_that_touches_the_exam_is_skipped() -> None:
    exam = _rec("e", exam=True, digits="1871")
    assert choose_golden([exam, _rec("same-digits", digits="1871"), _rec("free")], 5) == ["free"]


def _job(
    job_id: str, status: JobStatus, started: str | None, kind: JobKind = JobKind.TRAIN
) -> JobRecord:
    return JobRecord(
        id=job_id, kind=kind, status=status, created_at="2026-12-01T00:00:00Z", started_at=started
    )


def test_the_newest_training_job_is_a_running_or_succeeded_one_by_start_time() -> None:
    jobs = [
        _job("old", JobStatus.SUCCEEDED, "2026-12-02T00:00:00Z"),
        _job("ocr", JobStatus.RUNNING, "2026-12-05T00:00:00Z", JobKind.TRAIN_OCR),
        _job("failed", JobStatus.FAILED, "2026-12-09T00:00:00Z"),
        _job("queued", JobStatus.QUEUED, None),
        _job("tidy", JobStatus.SUCCEEDED, "2026-12-10T00:00:00Z", JobKind.TIDY),
        _job("digits", JobStatus.SUCCEEDED, "2026-12-11T00:00:00Z", JobKind.TRAIN_DIGITS),
    ]
    found = newest_training_job(jobs)
    assert found is not None
    assert found.id == "ocr"
    assert newest_training_job([]) is None
