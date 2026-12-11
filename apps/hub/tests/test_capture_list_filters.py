"""The captures list: day ranges in Oman time, version, release and the backend outcomes."""

from datetime import date, timedelta
from typing import Any

import pytest
from anpr_core.edge import (
    CaptureOutcome,
    CaptureReview,
    EdgeDecision,
    EdgeEvent,
    Verification,
    VerificationStatus,
)
from anpr_core.records import ImageRecord
from hub_support import World, build_hub

# The hub's clock is 2026-12-04 20:00 UTC, which is 00:00 on 5 December in Oman.


@pytest.fixture
def world() -> World:
    return build_hub()


def save(
    world: World,
    event_id: str,
    at: str,
    *,
    status: VerificationStatus | None = None,
    camera: str = "cam1",
    digits: str | None = "1871",
    **more: Any,
) -> None:
    world.events.save(
        EdgeEvent(
            id=event_id,
            device_id="gate-1",
            gate="WB01",
            camera_id=camera,
            captured_at=at,
            decision=more.pop("decision", EdgeDecision.READ),
            digits=digits,
            verification=None if status is None else Verification(status=status),
            **more,
        )
    )


def ids(world: World, **query: str) -> list[str]:
    reply = world.call("GET", "/api/edge/events", query={"view": "all", **query})
    assert reply.status == 200, reply.body
    return [e["id"] for e in reply.body["items"]]  # type: ignore[index]


def days(world: World) -> None:
    save(world, "dec3", "2026-12-03T10:00:00Z", digits="3")
    save(world, "dec4-early", "2026-12-03T20:00:00Z", digits="4")  # Oman 4 Dec 00:00
    save(world, "dec4-late", "2026-12-04T19:59:59Z", digits="5")  # Oman 4 Dec 23:59:59
    save(world, "dec5", "2026-12-04T20:00:00Z", digits="6")  # Oman 5 Dec 00:00


def test_a_day_is_an_oman_day_not_a_utc_day(world: World) -> None:
    days(world)
    assert ids(world, **{"from": "2026-12-04", "to": "2026-12-04"}) == ["dec4-late", "dec4-early"]


def test_a_from_date_alone_runs_to_today(world: World) -> None:
    days(world)
    assert ids(world, **{"from": "2026-12-04"}) == ["dec5", "dec4-late", "dec4-early"]


def test_dates_beat_hours(world: World) -> None:
    days(world)
    got = ids(world, **{"from": "2026-12-03", "to": "2026-12-03", "hours": "1"})
    assert got == ["dec3"]


@pytest.mark.parametrize(
    "query",
    [
        {"to": "2026-12-04"},
        {"from": "2026-12-05", "to": "2026-12-04"},
        {"from": "yesterday"},
        {"from": "2026-12-04", "to": "2026-13-01"},
        {"from": "2016-01-01", "to": "2026-12-04"},
    ],
)
def test_bad_dates_are_refused(world: World, query: dict[str, str]) -> None:
    assert world.call("GET", "/api/edge/events", query=query).status == 422


def test_the_dates_may_span_exactly_ten_years(world: World) -> None:
    last = date(2026, 12, 5)

    def status(days: int) -> int:
        first = last - timedelta(days=days - 1)
        query = {"from": first.isoformat(), "to": last.isoformat()}
        return world.call("GET", "/api/edge/events", query=query).status

    assert status(3653) == 200
    assert status(3654) == 422


def test_version_and_release_pick_events_and_none_means_unknown(world: World) -> None:
    save(
        world, "v1", "2026-12-04T10:00:00Z", digits="1", settings_version=1, release_version="1.2.0"
    )
    save(
        world, "v2", "2026-12-04T10:01:00Z", digits="2", settings_version=2, release_version="1.3.0"
    )
    save(world, "old", "2026-12-04T10:02:00Z", digits="3")
    assert ids(world, version="2") == ["v2"]
    assert ids(world, version="none") == ["old"]
    assert ids(world, release="1.2.0") == ["v1"]
    assert ids(world, release="none") == ["old"]
    assert world.call("GET", "/api/edge/events", query={"version": "two"}).status == 422


def test_each_backend_answer_can_be_asked_for_on_its_own(world: World) -> None:
    for number, status in enumerate(VerificationStatus):
        save(world, status.value, f"2026-12-04T10:0{number}:00Z", status=status, digits=str(number))
    save(world, "never", "2026-12-04T10:09:00Z", digits="9")
    assert ids(world, backend="found") == ["verified"]
    assert ids(world, backend="rejected") == ["rejected"]
    assert ids(world, backend="error") == ["error"]
    assert sorted(ids(world, backend="problem")) == ["error", "rejected"]
    assert sorted(ids(world, backend="unasked")) == ["never", "skipped"]
    assert ids(world, backend="none") == ["never"]
    assert ids(world, backend="skipped") == ["skipped"]
    assert world.call("GET", "/api/edge/events", query={"backend": "maybe"}).status == 422


def test_backend_skipped_still_returns_held_captures_as_it_did_before(world: World) -> None:
    save(
        world,
        "held",
        "2026-12-04T10:00:00Z",
        status=VerificationStatus.SKIPPED,
        decision=EdgeDecision.HELD,
    )
    assert ids(world, backend="skipped") == ["held"]


def test_not_read_holds_the_held_and_the_no_plate_captures(world: World) -> None:
    save(world, "read", "2026-12-04T10:00:00Z", digits="1")
    save(world, "held", "2026-12-04T10:01:00Z", digits="2", decision=EdgeDecision.HELD)
    save(world, "none", "2026-12-04T10:02:00Z", digits=None, decision=EdgeDecision.NO_PLATE)
    assert sorted(ids(world, decision="not_read")) == ["held", "none"]
    assert ids(world, decision="read") == ["read"]
    assert world.call("GET", "/api/edge/events", query={"decision": "x"}).status == 422


def test_a_twin_just_before_a_day_starts_is_still_found_a_twin(world: World) -> None:
    save(world, "first", "2026-12-03T19:59:30Z")  # Oman 3 Dec 23:59:30
    save(world, "second", "2026-12-03T20:00:10Z", camera="cam2")  # Oman 4 Dec 00:00:10
    query = {"from": "2026-12-04", "to": "2026-12-04", "dedupe": "1"}
    assert ids(world, **query) == []
    assert ids(world, **{"from": "2026-12-04", "to": "2026-12-04"}) == ["second"]


def test_the_counts_follow_the_filters_but_not_the_view(world: World) -> None:
    days(world)
    reply = world.call(
        "GET", "/api/edge/events", query={"from": "2026-12-04", "to": "2026-12-04", "view": "wrong"}
    )
    assert reply.body["items"] == []  # type: ignore[index]
    assert reply.body["counts"]["all"] == 2  # type: ignore[index]


def test_a_reason_keeps_only_unchecked_captures_a_person_should_look_at_for_it(
    world: World,
) -> None:
    save(world, "far", "2026-12-04T10:00:00Z", digits="1", vehicle_area=0.04)
    save(world, "near", "2026-12-04T10:01:00Z", digits="2", vehicle_area=0.25)
    save(world, "noplate", "2026-12-04T10:02:00Z", digits=None, decision=EdgeDecision.NO_PLATE)
    assert ids(world, reason="small_vehicle") == ["far"]
    assert ids(world, reason="no_plate") == ["noplate"]
    assert ids(world, reason="frames_disagree") == []
    assert world.call("GET", "/api/edge/events", query={"reason": "boring"}).status == 422


def test_near_unanswered_keeps_checked_fronts_nobody_judged_close_or_far(world: World) -> None:
    def review(outcome: CaptureOutcome, near: bool | None) -> CaptureReview:
        return CaptureReview(outcome=outcome, checked_at="t", near_enough=near)

    save(world, "old", "2026-12-04T10:00:00Z", review=review(CaptureOutcome.RIGHT, None))
    save(world, "new", "2026-12-04T10:01:00Z", review=review(CaptureOutcome.RIGHT, True))
    save(world, "rear", "2026-12-04T10:02:00Z", review=review(CaptureOutcome.NOT_FRONT, None))
    save(world, "unchecked", "2026-12-04T10:03:00Z")
    assert ids(world, near="unanswered") == ["old"]
    assert world.call("GET", "/api/edge/events", query={"near": "yes"}).status == 422


def test_exam_keeps_only_captures_whose_training_image_is_in_the_exam(world: World) -> None:
    def checked(image_id: str) -> CaptureReview:
        return CaptureReview(outcome=CaptureOutcome.RIGHT, checked_at="t", image_id=image_id)

    save(world, "in", "2026-12-04T10:00:00Z", review=checked("img-in"))
    save(world, "out", "2026-12-04T10:01:00Z", review=checked("img-out"))
    save(world, "unchecked", "2026-12-04T10:02:00Z")
    for image_id, exam in (("img-in", True), ("img-out", False)):
        world.records.save(
            ImageRecord(
                id=image_id,
                uri=f"gs://b/{image_id}.jpg",
                width=10,
                height=10,
                group=image_id,
                device="gate-1",
                exam=exam,
            )
        )
    assert ids(world, exam="1") == ["in"]
    assert sorted(ids(world)) == ["in", "out", "unchecked"]
    assert world.call("GET", "/api/edge/events", query={"exam": "0"}).status == 422
