from datetime import datetime, timezone

from anpr_core.check_list import (
    CheckRow,
    gate_row,
    is_standalone,
    merged,
    picture_counts,
    picture_queue,
    picture_row,
    picture_state,
    pictures,
)
from anpr_core.edge import CaptureOutcome, CaptureReview, EdgeDecision, EdgeEvent
from anpr_core.image_query import ImageQuery
from anpr_core.records import ImageRecord, ReviewStatus


def picture(name: str, status: ReviewStatus = ReviewStatus.PROPOSED, **more: object) -> ImageRecord:
    record = ImageRecord(
        id=name,
        uri=f"gs://b/images/20261204_101500_{name}.jpg",
        width=10,
        height=10,
        device="gate-a",
        group=name,
        status=status,
    )
    return record.model_copy(update=more)


def capture(name: str = "e1", at: str = "2026-12-04T10:00:00Z", **more: object) -> EdgeEvent:
    event = EdgeEvent(
        id=name,
        device_id="gate-a",
        gate="G1",
        camera_id="cam1",
        captured_at=at,
        decision=EdgeDecision.READ,
        digits="1871",
        letters="KH",
    )
    return event.model_copy(update=more)


def review(outcome: CaptureOutcome, plate: str | None = None) -> CaptureReview:
    return CaptureReview(outcome=outcome, checked_at="2026-12-04T11:00:00Z", plate=plate)


ALL = ImageQuery()


def test_a_picture_made_from_a_capture_is_not_listed_again() -> None:
    assert is_standalone(picture("a"))
    assert not is_standalone(picture("b", event_id="e1"))
    rows = pictures([picture("a"), picture("b", event_id="e1")], "all", ALL, None, None)
    assert [r.id for r in rows] == ["a"]


def test_needs_a_look_means_to_review_no_proposals_and_plate_missing() -> None:
    records = [
        picture("p"),
        picture("n", ReviewStatus.NEW),
        picture("m", ReviewStatus.REVIEWED),  # reviewed, no plate typed yet
        picture("r", ReviewStatus.REVIEWED, plate_text="1871"),
        picture("u", ReviewStatus.UNUSABLE),
    ]
    got = {r.id for r in pictures(records, "needs-look", ALL, None, None)}
    assert got == {"p", "n", "m"}
    assert {r.id for r in pictures(records, "checked", ALL, None, None)} == {"m", "r"}


def test_corrected_has_no_meaning_for_a_picture() -> None:
    assert pictures([picture("a")], "wrong", ALL, None, None) == []


def test_a_queue_wins_over_the_view() -> None:
    records = [picture("p"), picture("u", ReviewStatus.UNUSABLE)]
    assert [r.id for r in pictures(records, "needs-look", ALL, "unusable", None)] == ["u"]


def test_device_and_search_filters_apply_to_pictures() -> None:
    records = [
        picture("a", ReviewStatus.REVIEWED, plate_text="1871"),
        picture("b", ReviewStatus.REVIEWED, plate_text="9999", device="gate-b"),
    ]
    got = pictures(records, "checked", ImageQuery(device="gate-a"), None, None)
    assert [r.id for r in got] == ["a"]
    got = pictures(records, "checked", ImageQuery(q="999"), None, None)
    assert [r.id for r in got] == ["b"]


def test_a_window_keeps_pictures_taken_inside_it_and_drops_those_with_no_time() -> None:
    start = datetime(2026, 12, 4, tzinfo=timezone.utc)
    end = datetime(2026, 12, 5, tzinfo=timezone.utc)
    old = picture("old", uri="gs://b/images/20261101_101500_old.jpg")
    nameless = picture("none", uri="gs://b/images/x.jpg")
    got = pictures([picture("in"), old, nameless], "all", ALL, None, (start, end))
    assert [r.id for r in got] == ["in"]
    assert {r.id for r in pictures([old, nameless], "all", ALL, None, None)} == {"old", "none"}


def test_counts_per_view() -> None:
    records = [picture("p"), picture("r", ReviewStatus.REVIEWED, plate_text="1")]
    assert picture_counts(records, ALL, None) == {
        "needs-look": 1,
        "checked": 1,
        "wrong": 0,
        "audit": 0,
        "all": 2,
    }


def test_picture_states() -> None:
    assert picture_state(picture("a")) == "needs_look"
    assert picture_state(picture("a", ReviewStatus.UNUSABLE)) == "rejected"
    assert picture_state(picture("a", ReviewStatus.REVIEWED, plate_text="1")) == "checked"
    assert picture_state(picture("a", ReviewStatus.REVIEWED, plate_unreadable=True)) == "checked"
    assert picture_state(picture("a", ReviewStatus.REVIEWED, exam=True)) == "checked"
    assert (
        picture_state(picture("a", ReviewStatus.AUTO_ACCEPTED, audit_pending=True)) == "needs_look"
    )


def test_a_picture_row_names_the_queue_that_holds_it() -> None:
    def queue(status: ReviewStatus, **more: object) -> str:
        return picture_queue(picture("a", status, **more))

    assert queue(ReviewStatus.PROPOSED) == "proposed"
    assert queue(ReviewStatus.NEW) == "new"
    assert queue(ReviewStatus.UNUSABLE) == "unusable"
    assert queue(ReviewStatus.REVIEWED) == "needs_plate"
    assert queue(ReviewStatus.REVIEWED, plate_text="1") == "reviewed"
    assert queue(ReviewStatus.AUTO_ACCEPTED) == "auto_accepted"
    assert queue(ReviewStatus.AUTO_ACCEPTED, audit_pending=True) == "audit"
    assert picture_row(picture("a")).queue == "proposed"


def test_an_exam_or_audit_picture_never_shows_its_plate() -> None:
    exam = picture_row(picture("e", ReviewStatus.REVIEWED, exam=True, plate_text="1871"))
    audit = picture_row(
        picture("a", ReviewStatus.AUTO_ACCEPTED, audit_pending=True, plate_text="1")
    )
    plain = picture_row(picture("p", ReviewStatus.REVIEWED, plate_text="1871"))
    assert (exam.plate, exam.blind) == (None, True)
    assert (audit.plate, audit.blind) == (None, True)
    assert (plain.plate, plain.blind) == ("1871", False)


def test_a_gate_row_shows_the_typed_plate_once_checked_and_the_read_before() -> None:
    assert gate_row(capture(), ["held"], None, False).plate == "1871KH"
    fixed = capture(review=review(CaptureOutcome.CORRECTED, "56300"))
    row = gate_row(fixed, [], None, False)
    assert (row.plate, row.state) == ("56300", "corrected")
    right = gate_row(capture(review=review(CaptureOutcome.RIGHT)), [], None, False)
    assert (right.plate, right.state) == ("1871KH", "checked")


def test_a_blind_gate_row_hides_the_read() -> None:
    row = gate_row(capture(), [], None, True)
    assert (row.plate, row.blind) == (None, True)


def test_a_gate_row_carries_the_set_its_picture_belongs_to() -> None:
    image = picture("i", golden=True)
    row = gate_row(capture(), [], image, False)
    assert (row.image_id, row.golden, row.exam) == ("i", True, False)


def rows(*items: tuple[str, str | None]) -> list[CheckRow]:
    return [
        CheckRow(
            kind="gate",
            id=i,
            at=t,
            device="d",
            state="checked",
            reasons=[],
            plate=None,
            blind=False,
            golden=False,
            exam=False,
            image_id=None,
        )
        for i, t in items
    ]


def test_merging_orders_by_time_and_puts_undated_rows_last() -> None:
    given = rows(("old", "2026-12-01T00:00:00Z"), ("none", None), ("new", "2026-12-05T00:00:00Z"))
    assert [r.id for r in merged(given, False)] == ["new", "old", "none"]
    assert [r.id for r in merged(given, True)] == ["old", "new", "none"]


def test_a_rare_plate_comes_before_newer_rows_of_the_same_list() -> None:
    given = rows(("old", "2026-12-01T00:00:00Z"), ("new", "2026-12-05T00:00:00Z"))
    given[0] = given[0].model_copy(update={"reasons": ["rare_plate"]})
    assert [r.id for r in merged(given, False)] == ["old", "new"]


def test_a_picture_with_no_typed_plate_shows_what_the_gate_read() -> None:
    backend = picture_row(picture("n", ReviewStatus.NEW, backend_digits="70765"))
    by_name = picture_row(
        picture("n", ReviewStatus.NEW, uri="gs://b/images/20261212_144750_266857_70765_vehicle.jpg")
    )
    typed = picture_row(picture("t", ReviewStatus.REVIEWED, plate_text="1871", backend_digits="9"))
    unreadable = picture_row(
        picture("u", ReviewStatus.REVIEWED, plate_unreadable=True, backend_digits="9")
    )
    assert backend.plate == "70765"
    assert by_name.plate == "70765"
    assert typed.plate == "1871"
    assert unreadable.plate is None
    assert picture_row(picture("x", ReviewStatus.NEW)).plate is None


def test_a_row_says_when_the_backend_confirmed_it_and_nobody_checked() -> None:
    assert picture_row(picture("n", ReviewStatus.NEW, backend_digits="70765")).backend_confirmed
    assert picture_row(picture("p", backend_digits="70765")).backend_confirmed
    assert not picture_row(picture("n", ReviewStatus.NEW)).backend_confirmed
    assert not picture_row(
        picture("r", ReviewStatus.REVIEWED, backend_digits="70765", plate_text="1")
    ).backend_confirmed
    assert not picture_row(
        picture("g", ReviewStatus.NEW, backend_digits="70765", golden=True)
    ).backend_confirmed
    assert not picture_row(
        picture("e", ReviewStatus.NEW, backend_digits="70765", exam=True)
    ).backend_confirmed


def test_a_gate_row_is_confirmed_through_its_picture_record() -> None:
    image = picture("i", ReviewStatus.NEW, backend_digits="70765")
    assert gate_row(capture(), [], image, False).backend_confirmed
    assert not gate_row(capture(), [], None, False).backend_confirmed


def test_needs_a_look_leaves_out_pictures_the_backend_confirmed() -> None:
    records = [
        picture("plain", ReviewStatus.NEW),
        picture("sure", ReviewStatus.NEW, backend_digits="70765"),
    ]
    query = ImageQuery()
    assert [r.id for r in pictures(records, "needs-look", query, None, None)] == ["plain"]
    assert {r.id for r in pictures(records, "all", query, None, None)} == {"plain", "sure"}
    assert {r.id for r in pictures(records, "needs-look", query, "new", None)} == {"plain", "sure"}
    assert picture_counts(records, query, None)["needs-look"] == 1
