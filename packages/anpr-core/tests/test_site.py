from datetime import date, datetime, timezone

import pytest
from anpr_core.site import Site, site_today, sun_times
from pydantic import ValidationError

SOHAR = Site(timezone="Asia/Muscat", latitude=24.35, longitude=56.71)


def test_sohar_december_sun_times_are_plausible() -> None:
    rise, sets = sun_times(SOHAR, date(2026, 12, 10))
    assert rise is not None
    assert sets is not None
    offset = rise.utcoffset()
    assert offset is not None
    assert offset.total_seconds() == 4 * 3600
    assert (6, 20) <= (rise.hour, rise.minute) <= (7, 10)
    assert (17, 0) <= (sets.hour, sets.minute) <= (17, 50)


def test_summer_days_are_longer_than_winter_days() -> None:
    winter = sun_times(SOHAR, date(2026, 12, 21))
    summer = sun_times(SOHAR, date(2026, 6, 21))
    (w_rise, w_set), (s_rise, s_set) = winter, summer
    assert w_rise is not None
    assert w_set is not None
    assert s_rise is not None
    assert s_set is not None
    assert s_set - s_rise > w_set - w_rise


def test_no_place_gives_no_sun_times() -> None:
    assert sun_times(Site(timezone="Asia/Muscat"), date(2026, 12, 10)) == (None, None)


def test_polar_summer_has_no_sunset() -> None:
    far_north = Site(timezone="UTC", latitude=80.0, longitude=0.0)
    assert sun_times(far_north, date(2026, 6, 21)) == (None, None)


def test_bad_zone_is_refused_with_a_clear_reason() -> None:
    with pytest.raises(ValidationError, match="not a time zone name"):
        Site(timezone="Mars/Olympus")


@pytest.mark.parametrize("fields", [{"latitude": 24.0}, {"longitude": 56.0}])
def test_place_needs_both_numbers(fields: dict[str, float]) -> None:
    with pytest.raises(ValidationError, match="both latitude and longitude"):
        Site(timezone="Asia/Muscat", **fields)


@pytest.mark.parametrize(
    "fields", [{"latitude": 91.0, "longitude": 0.0}, {"latitude": 0.0, "longitude": 181.0}]
)
def test_place_must_be_on_earth(fields: dict[str, float]) -> None:
    with pytest.raises(ValidationError):
        Site(timezone="UTC", **fields)


def test_site_today_shows_gate_time_in_its_zone() -> None:
    now = datetime(2026, 12, 10, 10, 3, tzinfo=timezone.utc)
    today = site_today(SOHAR, now)
    assert today.now == "14:03"
    assert today.sunrise is not None
    assert today.sunset is not None


def test_site_today_without_a_place_still_shows_the_time() -> None:
    today = site_today(
        Site(timezone="Asia/Muscat"), datetime(2026, 12, 10, 10, 3, tzinfo=timezone.utc)
    )
    assert (today.now, today.sunrise, today.sunset) == ("14:03", None, None)


def test_sun_times_fall_on_the_day_asked_for() -> None:
    for day in (date(2026, 12, 10), date(2026, 6, 21), date(2027, 1, 1)):
        rise, sets = sun_times(SOHAR, day)
        assert rise is not None
        assert sets is not None
        assert rise.date() == day
        assert sets.date() == day
