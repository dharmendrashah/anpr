from datetime import datetime, timedelta, timezone

import pytest
from anpr_core.exam import taken_at
from anpr_core.frame_sampling import moments_near, raw_frame_uri, sample_moments
from anpr_core.records import ImageRecord, group_key

START = datetime(2026, 12, 9, 6, 0, tzinfo=timezone.utc)
END = START + timedelta(hours=1)


def test_moments_are_inside_the_window_distinct_sorted_and_repeatable() -> None:
    first = sample_moments(START, END, 20, "a")
    assert first == sample_moments(START, END, 20, "a")
    assert first != sample_moments(START, END, 20, "b")
    assert first == sorted(set(first))
    assert all(START <= m < END for m in first)


def test_moments_near_stay_within_the_window_around_each_time_and_repeat() -> None:
    times = [START + timedelta(minutes=10 * k) for k in range(6)]
    moments = moments_near(times, "a", before=20, after=100)
    assert moments == moments_near(times, "a", before=20, after=100)
    assert moments != moments_near(times, "b", before=20, after=100)
    assert moments == sorted(set(moments))
    for time, moment in zip(times, moments, strict=True):
        assert time - timedelta(seconds=20) <= moment <= time + timedelta(seconds=100)


def test_moments_near_with_no_times_or_a_negative_window() -> None:
    assert moments_near([], "a") == []
    with pytest.raises(ValueError, match="negative"):
        moments_near([START], "a", before=-1)


def test_asking_for_more_moments_than_seconds_is_refused() -> None:
    with pytest.raises(ValueError, match="fewer seconds"):
        sample_moments(START, START + timedelta(seconds=3), 4, "a")
    with pytest.raises(ValueError, match="window"):
        sample_moments(END, START, 1, "a")


def test_a_frame_name_is_utc_and_the_import_and_exam_rules_read_it() -> None:
    oman = timezone(timedelta(hours=4))
    moment = datetime(2026, 12, 9, 14, 5, 7, tzinfo=oman)  # 10:05:07 UTC
    uri = raw_frame_uri("gs://anpr-hub/", "gate-wb1-left", moment)
    assert uri == (
        "gs://anpr-hub/images/edge/raw/gate-wb1-left/2026-12-09/"
        "20261209_100507_000000_raw100507_vehicle.jpg"
    )
    record = ImageRecord(
        id="x", uri=uri, width=1, height=1, device="gate-wb1-left", group="g", exam=False
    )
    assert taken_at(record) == datetime(2026, 12, 9, 10, 5, 7, tzinfo=timezone.utc)


def test_every_frame_is_its_own_group() -> None:
    a = raw_frame_uri("gs://b", "gate-x", START).rsplit("/", 1)[-1]
    b = raw_frame_uri("gs://b", "gate-x", START + timedelta(seconds=1)).rsplit("/", 1)[-1]
    assert group_key("gate-x", a) != group_key("gate-x", b)
