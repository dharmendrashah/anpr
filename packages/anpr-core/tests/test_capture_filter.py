from datetime import datetime, timedelta, timezone

import anpr_core.capture_filter as capture_filter
import pytest
from anpr_core.capture_filter import (
    BackendGroup,
    FilterSpec,
    View,
    apply_filters,
    backend_group,
    find_twins,
    read_bounds,
)
from anpr_core.edge import (
    CaptureOutcome,
    CaptureReview,
    EdgeDecision,
    EdgeEvent,
    Verification,
    VerificationStatus,
)

T0 = datetime(2026, 12, 10, 6, 0, tzinfo=timezone.utc)


def event(
    event_id: str,
    seconds: float = 0,
    *,
    camera: str = "cam1",
    digits: str | None = "1871",
    gate: str = "G1",
    device: str = "d1",
    decision: EdgeDecision = EdgeDecision.READ,
    status: VerificationStatus | None = None,
    **more: object,
) -> EdgeEvent:
    at = (T0 + timedelta(seconds=seconds)).strftime("%Y-%m-%dT%H:%M:%SZ")
    return EdgeEvent(
        id=event_id,
        device_id=device,
        gate=gate,
        camera_id=camera,
        captured_at=at,
        decision=decision,
        digits=digits,
        verification=None if status is None else Verification(status=status),
        **more,
    )


def ids(found: list[EdgeEvent]) -> list[str]:
    return [e.id for e in found]


def test_the_other_camera_repeating_a_plate_within_two_minutes_is_a_twin() -> None:
    twins = find_twins([event("a", 0), event("b", 100, camera="cam2")])
    assert twins == {"b": "a"}


def test_a_twin_is_judged_against_firsts_only_so_a_chain_does_not_form() -> None:
    # B repeats A. C is on A's camera 200 s after A, so no first of another camera is in reach.
    events = [event("a", 0), event("b", 100, camera="cam2"), event("c", 200)]
    assert find_twins(events) == {"b": "a"}


def test_the_same_camera_the_same_plate_the_same_gate_rules_do_not_make_a_twin() -> None:
    assert find_twins([event("a", 0), event("b", 10)]) == {}
    assert find_twins([event("a", 0), event("b", 10, camera="cam2", gate="G2")]) == {}
    assert find_twins([event("a", 0), event("b", 10, camera="cam2", digits="9999")]) == {}
    assert find_twins([event("a", 0), event("b", 121, camera="cam2")]) == {}
    assert (
        find_twins([event("a", 0, digits=None), event("b", 10, camera="cam2", digits=None)]) == {}
    )


def test_twins_are_found_in_time_order_whatever_order_the_events_come_in() -> None:
    assert find_twins([event("b", 100, camera="cam2"), event("a", 0)]) == {"b": "a"}


def test_an_offset_time_is_compared_as_a_moment_not_as_text() -> None:
    first = event("a", 0).model_copy(update={"captured_at": "2026-12-10T10:00:00+04:00"})
    second = event("b", 30, camera="cam2")  # 06:00:30Z, 30 s after 10:00+04:00
    assert find_twins([first, second]) == {"b": "a"}


def test_two_devices_with_the_same_camera_id_are_different_cameras() -> None:
    events = [event("a", 0), event("b", 10, device="d2")]
    assert find_twins(events) == {"b": "a"}


def test_finding_twins_takes_time_in_proportion_to_the_events(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls = 0
    real = capture_filter._seconds_between

    def counting(earlier: datetime, later: datetime) -> float:
        nonlocal calls
        calls += 1
        return real(earlier, later)

    monkeypatch.setattr(capture_filter, "_seconds_between", counting)

    def work(count: int) -> int:
        nonlocal calls
        calls = 0
        find_twins(event(f"e{i}", i * 200, camera=f"cam{i % 2}") for i in range(count))
        return calls

    assert work(20_000) < 15 * work(2_000)


def test_an_event_just_before_the_window_is_never_counted_but_still_judges_twins() -> None:
    before = event("a", -60)
    inside = event("b", 30, camera="cam2")
    spec = FilterSpec(start=T0, end=T0 + timedelta(hours=1), hide_twins=True)
    found = apply_filters([before, inside], spec)
    assert found.events == []  # b is a twin of a and hidden; a is outside the window
    assert found.counts.all == 0
    shown = apply_filters([before, inside], FilterSpec(start=T0, end=T0 + timedelta(hours=1)))
    assert ids(shown.events) == ["b"]
    assert shown.twins == {"b": "a"}


def test_the_window_is_closed_at_the_start_and_open_at_the_end() -> None:
    events = [event("at-start", 0, digits="1"), event("at-end", 3600, digits="2")]
    spec = FilterSpec(start=T0, end=T0 + timedelta(hours=1))
    assert ids(apply_filters(events, spec).events) == ["at-start"]


def test_read_bounds_reach_two_minutes_beyond_the_window() -> None:
    low, high = read_bounds(FilterSpec(start=T0, end=T0 + timedelta(hours=1)))
    assert (low, high) == (T0 - timedelta(seconds=120), T0 + timedelta(hours=1, seconds=120))
    assert read_bounds(FilterSpec()) == (None, None)


@pytest.mark.parametrize(
    ("status", "group"),
    [
        (None, BackendGroup.NONE),
        (VerificationStatus.VERIFIED, BackendGroup.FOUND),
        (VerificationStatus.NOT_FOUND, BackendGroup.NOT_FOUND),
        (VerificationStatus.REJECTED, BackendGroup.REJECTED),
        (VerificationStatus.ERROR, BackendGroup.ERROR),
        (VerificationStatus.SKIPPED, BackendGroup.SKIPPED),
    ],
)
def test_every_backend_answer_has_its_own_group(
    status: VerificationStatus | None, group: BackendGroup
) -> None:
    assert backend_group(event("x", status=status)) is group


def test_a_set_of_backend_groups_keeps_any_of_them() -> None:
    events = [
        event("found", status=VerificationStatus.VERIFIED, digits="1"),
        event("rejected", status=VerificationStatus.REJECTED, digits="2"),
        event("error", status=VerificationStatus.ERROR, digits="3"),
        event("none", digits="4"),
    ]
    both = frozenset({BackendGroup.REJECTED, BackendGroup.ERROR})
    assert ids(apply_filters(events, FilterSpec(backend=both)).events) == ["rejected", "error"]


def test_no_decision_is_implied_by_a_backend_filter() -> None:
    held = event("held", decision=EdgeDecision.HELD, status=VerificationStatus.SKIPPED)
    spec = FilterSpec(backend=frozenset({BackendGroup.SKIPPED}))
    assert ids(apply_filters([held], spec).events) == ["held"]


def test_version_and_release_can_ask_for_the_unknown() -> None:
    events = [
        event("v1", settings_version=1, release_version="1.2.0", digits="1"),
        event("v2", settings_version=2, release_version="1.3.0", digits="2"),
        event("none", digits="3"),
    ]
    assert ids(apply_filters(events, FilterSpec(version=frozenset({1}))).events) == ["v1"]
    assert ids(apply_filters(events, FilterSpec(version=frozenset({None}))).events) == ["none"]
    assert ids(apply_filters(events, FilterSpec(release=frozenset({"1.3.0"}))).events) == ["v2"]
    assert ids(apply_filters(events, FilterSpec(release=frozenset({""}))).events) == ["none"]


def test_device_camera_decision_and_text_filters_combine() -> None:
    events = [
        event("a", camera="cam1", digits="1871"),
        event("b", camera="cam2", digits="1871", device="d2"),
        event("c", camera="cam1", digits="2222", decision=EdgeDecision.HELD),
    ]
    spec = FilterSpec(device="d1", camera="cam1", decision=frozenset({EdgeDecision.READ}), q="18-7")
    assert ids(apply_filters(events, spec).events) == ["a"]


def test_counts_cover_the_window_and_filters_but_not_the_view() -> None:
    wrong = CaptureReview(outcome=CaptureOutcome.NOT_FRONT, checked_at="2026-12-10T07:00:00Z")
    events = [
        event("held", decision=EdgeDecision.HELD, digits="1", ocr_confidence=0.3),
        event("wrong", digits="2", review=wrong),
        event("fine", digits="3"),
    ]
    found = apply_filters(events, FilterSpec(view=View.WRONG))
    assert ids(found.events) == ["wrong"]
    assert (found.counts.all, found.counts.checked, found.counts.wrong) == (3, 1, 1)
    assert found.counts.needs_look >= 1


def _audit(events: list[EdgeEvent]) -> list[str]:
    spec = FilterSpec(view=View.AUDIT)
    return sorted(ids(apply_filters(events, spec).events))


def test_the_audit_view_holds_one_accepted_truck_per_plate_and_day() -> None:
    events = [
        event("first", 0, image_uploaded=True),
        event("again", 600, image_uploaded=True),  # the same truck, later the same day
        event("tomorrow", 24 * 3600, image_uploaded=True),
        event("other", 60, digits="2222", image_uploaded=True),
    ]
    assert _audit(events) == ["first", "other", "tomorrow"]


def test_the_audit_view_leaves_out_twins_unread_and_pictureless_captures() -> None:
    events = [
        event("a", 0, image_uploaded=True),
        event("twin", 30, camera="cam2", image_uploaded=True),
        event("held", 60, digits="3333", decision=EdgeDecision.HELD, image_uploaded=True),
        event("noplate", 70, digits=None, decision=EdgeDecision.NO_PLATE, image_uploaded=True),
        event("nopicture", 80, digits="4444"),
    ]
    assert _audit(events) == ["a"]


def test_the_audit_view_keeps_the_earliest_capture_whatever_the_input_order() -> None:
    events = [event("late", 600, image_uploaded=True), event("early", 0, image_uploaded=True)]
    assert _audit(events) == ["early"]


def test_audit_counts_say_how_many_are_checked_and_how_many_were_not_right() -> None:
    def checked(outcome: CaptureOutcome) -> CaptureReview:
        return CaptureReview(outcome=outcome, plate="1871", checked_at="2026-12-10T07:00:00Z")

    events = [
        event("a", 0, digits="1111", image_uploaded=True, review=checked(CaptureOutcome.RIGHT)),
        event(
            "b", 10, digits="2222", image_uploaded=True, review=checked(CaptureOutcome.CORRECTED)
        ),
        event(
            "c", 20, digits="3333", image_uploaded=True, review=checked(CaptureOutcome.UNREADABLE)
        ),
        event("d", 30, digits="4444", image_uploaded=True),
    ]
    counts = apply_filters(events, FilterSpec()).counts
    assert (counts.audit, counts.audit_checked, counts.audit_wrong) == (4, 3, 2)
