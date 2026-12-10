"""Where a gate stands: its time zone and place, and the sun times that follow from them.

Sunrise and sunset use the standard "sunrise equation" (good to about a minute), so they need no
outside package or service and the hub and the gate work out the same times.
"""

from __future__ import annotations

import math
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import BaseModel, ConfigDict, Field, model_validator

_JULIAN_UNIX_EPOCH = 2440587.5  # the Julian date of 1970-01-01 00:00 UTC
_JULIAN_J2000 = 2451545.0
_SUN_ALTITUDE = -0.833  # degrees: the sun's upper edge on the horizon, with refraction


def load_zone(name: str) -> ZoneInfo:
    try:
        return ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError, OSError) as error:
        raise ValueError(f"{name!r} is not a time zone name (for example Asia/Muscat)") from error


class Site(BaseModel):
    """A gate's time zone and, when sun times are needed, its place."""

    model_config = ConfigDict(extra="forbid")

    timezone: str = Field(min_length=1, max_length=64)
    latitude: float | None = Field(default=None, ge=-90.0, le=90.0)
    longitude: float | None = Field(default=None, ge=-180.0, le=180.0)

    @model_validator(mode="after")
    def _valid(self) -> Site:
        load_zone(self.timezone)
        if (self.latitude is None) != (self.longitude is None):
            raise ValueError("give both latitude and longitude, or neither")
        return self

    @property
    def zone(self) -> ZoneInfo:
        return load_zone(self.timezone)

    @property
    def has_place(self) -> bool:
        return self.latitude is not None and self.longitude is not None


class SiteToday(BaseModel):
    """What the settings page shows so a person can check the zone and the place."""

    now: str  # the gate's local time, HH:MM
    sunrise: str | None  # HH:MM, or none when there is no place or no sunrise today
    sunset: str | None


def _sun_event(day: date, latitude: float, longitude: float, rising: bool) -> datetime | None:
    n = day.toordinal() - date(2000, 1, 1).toordinal() + 1
    mean_solar = n - longitude / 360.0
    anomaly = math.radians((357.5291 + 0.98560028 * mean_solar) % 360.0)
    centre = (
        1.9148 * math.sin(anomaly) + 0.0200 * math.sin(2 * anomaly) + 0.0003 * math.sin(3 * anomaly)
    )
    ecliptic = math.radians((math.degrees(anomaly) + centre + 180.0 + 102.9372) % 360.0)
    transit = (
        _JULIAN_J2000 + mean_solar + 0.0053 * math.sin(anomaly) - 0.0069 * math.sin(2 * ecliptic)
    )
    declination = math.asin(math.sin(ecliptic) * math.sin(math.radians(23.4397)))
    lat = math.radians(latitude)
    cos_hour = (math.sin(math.radians(_SUN_ALTITUDE)) - math.sin(lat) * math.sin(declination)) / (
        math.cos(lat) * math.cos(declination)
    )
    if not -1.0 <= cos_hour <= 1.0:
        return None  # the sun does not rise or set that day
    hour_angle = math.degrees(math.acos(cos_hour))
    julian = transit - hour_angle / 360.0 if rising else transit + hour_angle / 360.0
    seconds = (julian - _JULIAN_UNIX_EPOCH) * 86400.0
    return datetime.fromtimestamp(0, tz=timezone.utc) + timedelta(seconds=seconds)


def sun_times(site: Site, day: date) -> tuple[datetime | None, datetime | None]:
    """Sunrise and sunset of a local day, in the gate's zone. None where the sun gives no time."""
    if site.latitude is None or site.longitude is None:
        return None, None
    zone = site.zone
    out: list[datetime | None] = []
    for rising in (True, False):
        found = _sun_event(day, site.latitude, site.longitude, rising)
        out.append(None if found is None else found.astimezone(zone).replace(microsecond=0))
    return out[0], out[1]


def site_today(site: Site, now: datetime) -> SiteToday:
    local = now.astimezone(site.zone)
    rise, sets = sun_times(site, local.date())

    def hhmm(value: datetime | None) -> str | None:
        return None if value is None else f"{value:%H:%M}"

    return SiteToday(now=f"{local:%H:%M}", sunrise=hhmm(rise), sunset=hhmm(sets))
