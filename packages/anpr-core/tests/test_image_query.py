import random

import pytest
from anpr_core.boxes import Box
from anpr_core.image_query import (
    QUEUE_NAMES,
    ImageQuery,
    UnknownQueue,
    devices_of,
    neighbours,
    queue_counts,
    select,
)
from anpr_core.labels import Annotation
from anpr_core.records import ImageRecord, ReviewStatus
from pydantic import ValidationError

BOX = Box(cx=0.5, cy=0.5, w=0.2, h=0.1)


def image(image_id: str, status: ReviewStatus = ReviewStatus.NEW, **changes: object) -> ImageRecord:
    record = ImageRecord(
        id=image_id,
        uri=f"gs://b/{image_id}.jpg",
        width=100,
        height=50,
        device="gate-a",
        group=image_id,
        status=status,
    )
    return record.model_copy(update=changes)


def ids(records: list[ImageRecord]) -> list[str]:
    return [r.id for r in records]


def test_status_none_lists_everything_by_id() -> None:
    records = [image("b"), image("a", ReviewStatus.REVIEWED)]
    assert ids(select(records, ImageQuery())) == ["a", "b"]


def test_an_unknown_queue_is_an_error() -> None:
    with pytest.raises(UnknownQueue):
        select([], ImageQuery(status="nonsense"))


def test_repository_order_queues_have_an_id_tiebreak() -> None:
    records = [image(i) for i in "dcba"]
    random.Random(1).shuffle(records)
    assert ids(select(records, ImageQuery(status="new"))) == ["a", "b", "c", "d"]
    auto = [image(i, ReviewStatus.AUTO_ACCEPTED) for i in "cab"]
    assert ids(select(auto, ImageQuery(status="auto_accepted"))) == ["a", "b", "c"]


def test_needs_plate_leaves_out_exam_background_unreadable_and_typed_images() -> None:
    reviewed = ReviewStatus.REVIEWED
    records = [
        image("a", reviewed),
        image("exam", reviewed, exam=True),
        image("bg", reviewed, background=True),
        image("bad", reviewed, plate_unreadable=True),
        image("typed", reviewed, plate_text="1871"),
        image("g", reviewed, golden=True),
    ]
    assert ids(select(records, ImageQuery(status="needs_plate"))) == ["g", "a"]


def test_the_reviewed_queue_is_newest_decision_first() -> None:
    reviewed = ReviewStatus.REVIEWED
    records = [
        image("a", reviewed, reviewed_at="2026-12-01T00:00:00Z"),
        image("b", reviewed, reviewed_at="2026-12-02T00:00:00Z"),
        image("c", reviewed),
    ]
    assert ids(select(records, ImageQuery(status="reviewed"))) == ["b", "a", "c"]


def test_the_device_filter_is_exact() -> None:
    records = [image("a", device="gate-a"), image("b", device="gate-ab")]
    assert ids(select(records, ImageQuery(device="gate-a"))) == ["a"]


def test_rear_means_a_rear_box_a_person_drew() -> None:
    human = Annotation(class_id=2, box=BOX, origin="human")
    ai = Annotation(class_id=2, box=BOX, confidence=0.9, origin="ai")
    front = Annotation(class_id=1, box=BOX, origin="human")
    records = [
        image("human", annotations=[human]),
        image("ai", annotations=[ai]),
        image("front", annotations=[front]),
    ]
    assert ids(select(records, ImageQuery(rear=True))) == ["human"]


def test_search_finds_plate_text_in_any_case_and_a_whole_id_only() -> None:
    records = [
        image("img-1871", plate_text="283KH"),
        image("b", plate_text="1871"),
        image("c"),
    ]
    assert ids(select(records, ImageQuery(q="kh"))) == ["img-1871"]
    assert ids(select(records, ImageQuery(q="187"))) == ["b"]  # a part of an id is not a match
    assert ids(select(records, ImageQuery(q="IMG-1871"))) == ["img-1871"]


def test_search_never_reveals_an_exam_or_audit_plate() -> None:
    records = [
        image("e", ReviewStatus.REVIEWED, exam=True, plate_text="1871"),
        image("a", ReviewStatus.AUTO_ACCEPTED, audit_pending=True, plate_text="1871"),
        image("p", ReviewStatus.REVIEWED, plate_text="1871"),
    ]
    assert ids(select(records, ImageQuery(q="1871"))) == ["p"]


def test_filters_combine() -> None:
    records = [
        image("a", ReviewStatus.REVIEWED, device="x", plate_text="1"),
        image("b", ReviewStatus.REVIEWED, device="y", plate_text="1"),
        image("c", ReviewStatus.PROPOSED, device="x", plate_text="1"),
    ]
    query = ImageQuery(status="reviewed", device="x", q="1")
    assert ids(select(records, query)) == ["a"]


def test_counts_equal_the_list_totals_for_each_queue() -> None:
    rng = random.Random(7)
    statuses = list(ReviewStatus)
    records = [
        image(
            f"i{n:03d}",
            rng.choice(statuses),
            device=rng.choice(["x", "y"]),
            audit_pending=rng.random() < 0.3,
            golden=rng.random() < 0.2,
            plate_text=rng.choice([None, "1871"]),
            exam=rng.random() < 0.1,
        )
        for n in range(300)
    ]
    for query in (ImageQuery(), ImageQuery(device="x"), ImageQuery(q="18")):
        counts = queue_counts(records, query)
        assert set(counts) == set(QUEUE_NAMES)
        for name in QUEUE_NAMES:
            assert counts[name] == len(select(records, query.model_copy(update={"status": name})))


def test_counts_ignore_the_querys_own_status() -> None:
    records = [image("a"), image("b", ReviewStatus.PROPOSED)]
    assert queue_counts(records, ImageQuery(status="new")) == queue_counts(records, ImageQuery())


def test_devices_are_listed_once_and_sorted() -> None:
    records = [image("a", device="b"), image("b", device="a"), image("c", device="b")]
    assert devices_of(records) == ["a", "b"]


def test_neighbours_at_both_ends_and_in_the_middle() -> None:
    ordered = [image(i) for i in "abc"]
    assert neighbours(ordered, "a").model_dump() == {
        "previous_id": None,
        "next_id": "b",
        "in_list": True,
    }
    assert neighbours(ordered, "b").model_dump() == {
        "previous_id": "a",
        "next_id": "c",
        "in_list": True,
    }
    assert neighbours(ordered, "c").model_dump() == {
        "previous_id": "b",
        "next_id": None,
        "in_list": True,
    }


def test_an_image_outside_the_list_has_no_neighbours_and_is_not_in_the_list() -> None:
    assert neighbours([image("a")], "z").model_dump() == {
        "previous_id": None,
        "next_id": None,
        "in_list": False,
    }


def test_a_one_row_list_is_still_in_the_list() -> None:
    assert neighbours([image("a")], "a").in_list is True


def test_rear_false_and_empty_values_are_handled() -> None:
    with pytest.raises(ValidationError):
        ImageQuery(rear=False)
    assert ImageQuery(q="", device="").model_dump() == {
        "status": None,
        "device": None,
        "rear": None,
        "q": None,
    }
