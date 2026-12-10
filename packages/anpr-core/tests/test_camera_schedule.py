from datetime import datetime, timedelta, timezone

import pytest
from anpr_core.camera_schedule import (
    CameraSchedule,
    ScheduleRow,
    in_effect,
    missing_place,
)
from anpr_core.site import Site
from pydantic import ValidationError

MUSCAT = Site(timezone="Asia/Muscat", latitude=24.35, longitude=56.71)
NO_PLACE = Site(timezone="Asia/Muscat")


def local(hour: int, minute: int = 0, day: int = 10) -> datetime:
    """A moment given in Muscat time (UTC+4)."""
    return datetime(2026, 12, day, hour, minute, tzinfo=timezone.utc) - timedelta(hours=4)


def clock(time: str, version: int) -> ScheduleRow:
    return ScheduleRow(at="clock", time=time, version=version)


def test_the_latest_row_that_has_passed_is_in_effect() -> None:
    schedule = CameraSchedule(rows=[clock("06:00", 1), clock("18:00", 2)])
    assert in_effect(schedule, NO_PLACE, local(12)) == in_effect(schedule, NO_PLACE, local(6, 1))
    slot = in_effect(schedule, NO_PLACE, local(19))
    assert slot is not None
    assert slot.version == 2


def test_before_the_first_row_yesterdays_last_row_is_still_in_effect() -> None:
    schedule = CameraSchedule(rows=[clock("06:00", 1), clock("18:00", 2)])
    slot = in_effect(schedule, NO_PLACE, local(3))
    assert slot is not None
    assert (slot.version, slot.id) == (2, "2026-12-09#1")


def test_the_slot_changes_when_a_new_row_takes_over_and_again_the_next_day() -> None:
    schedule = CameraSchedule(rows=[clock("06:00", 1), clock("18:00", 2)])
    ids = [
        in_effect(schedule, NO_PLACE, local(h, day=d))
        for h, d in ((7, 10), (12, 10), (19, 10), (7, 11))
    ]
    assert [s.id for s in ids if s] == [
        "2026-12-10#0",
        "2026-12-10#0",
        "2026-12-10#1",
        "2026-12-11#0",
    ]


def test_sun_rows_follow_the_place_and_the_offset() -> None:
    schedule = CameraSchedule(
        rows=[
            ScheduleRow(at="sunrise", offset_minutes=30, version=1),
            ScheduleRow(at="sunset", offset_minutes=-30, version=2),
        ]
    )
    assert in_effect(schedule, MUSCAT, local(12)).version == 1  # type: ignore[union-attr]
    assert in_effect(schedule, MUSCAT, local(20)).version == 2  # type: ignore[union-attr]
    assert in_effect(schedule, MUSCAT, local(5)).version == 2  # type: ignore[union-attr]


def test_a_sun_row_without_a_place_is_skipped_and_reported_as_missing_a_place() -> None:
    schedule = CameraSchedule(rows=[ScheduleRow(at="sunset", version=2)])
    assert in_effect(schedule, NO_PLACE, local(20)) is None
    assert missing_place(schedule, NO_PLACE)
    assert missing_place(schedule, None)
    assert not missing_place(CameraSchedule(rows=[clock("06:00", 1)]), None)


def test_an_empty_schedule_has_nothing_in_effect() -> None:
    assert in_effect(CameraSchedule(), MUSCAT, local(12)) is None


@pytest.mark.parametrize(
    "row",
    [
        {"at": "clock", "version": 1},
        {"at": "clock", "time": "25:00", "version": 1},
        {"at": "clock", "time": "06:00", "offset_minutes": 5, "version": 1},
        {"at": "sunrise", "time": "06:00", "version": 1},
        {"at": "sunset", "offset_minutes": 999, "version": 1},
        {"at": "dawn", "version": 1},
    ],
)
def test_malformed_rows_are_refused(row: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        ScheduleRow.model_validate(row)


def test_a_schedule_holds_at_most_twelve_rows() -> None:
    with pytest.raises(ValidationError):
        CameraSchedule(rows=[clock("06:00", 1)] * 13)
