from datetime import date, datetime, timedelta, timezone

from anpr_core.oman import OMAN, oman_date, oman_midnight


def test_an_oman_day_starts_four_hours_before_utc_midnight() -> None:
    assert oman_midnight(date(2026, 12, 10)) == datetime(2026, 12, 9, 20, tzinfo=timezone.utc)


def test_a_moment_late_in_the_utc_evening_is_already_the_next_oman_day() -> None:
    assert oman_date(datetime(2026, 12, 9, 20, 0, tzinfo=timezone.utc)) == date(2026, 12, 10)
    assert oman_date(datetime(2026, 12, 9, 19, 59, tzinfo=timezone.utc)) == date(2026, 12, 9)


def test_oman_time_is_the_same_all_year() -> None:
    assert OMAN.utcoffset(None) == timedelta(hours=4)
    assert oman_midnight(date(2026, 7, 1)) == datetime(2026, 6, 30, 20, tzinfo=timezone.utc)
