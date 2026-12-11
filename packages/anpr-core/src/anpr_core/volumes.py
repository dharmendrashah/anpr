"""How many passes a gate sees and how many it accepts, by hour of the day.

The audit length, the camera-test length and the quiet trigger in the training plan all come from
these counts, so they are read from the real events and not guessed.
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from datetime import datetime, tzinfo

from anpr_core.edge import EdgeDecision, EdgeEvent, parse_time
from anpr_core.intervals import lower_bound, upper_bound

DAY_START_HOUR = 6  # the plan's daytime: 06:00 up to 18:00 site time
DAY_END_HOUR = 18


@dataclass(frozen=True)
class GateVolume:
    gate: str
    days: int  # calendar days with at least one capture, site time
    captures: int
    accepted: int
    night_captures: int
    night_accepted: int
    captures_by_hour: tuple[int, ...]  # 24 entries, site hour
    accepted_by_hour: tuple[int, ...]

    @property
    def accept_share(self) -> float:
        return self.accepted / self.captures if self.captures else 0.0

    @property
    def accept_share_bounds(self) -> tuple[float, float]:
        """Exact 95% lower and upper bound on the share of captures accepted."""
        if not self.captures:
            return (0.0, 1.0)
        return (
            lower_bound(self.accepted, self.captures, 0.975),
            upper_bound(self.accepted, self.captures, 0.975),
        )

    @property
    def accepted_per_day(self) -> float:
        return self.accepted / self.days if self.days else 0.0

    @property
    def night_accepted_per_day(self) -> float:
        return self.night_accepted / self.days if self.days else 0.0


def is_night(hour: int) -> bool:
    return not DAY_START_HOUR <= hour < DAY_END_HOUR


def _local(event: EdgeEvent, zone: tzinfo) -> datetime:
    return parse_time(event.captured_at).astimezone(zone)


def gate_volumes(events: list[EdgeEvent], zone: tzinfo) -> list[GateVolume]:
    """One row per gate, sorted by gate name. An event is "accepted" when the device read it."""
    by_gate: dict[str, list[EdgeEvent]] = {}
    for event in events:
        by_gate.setdefault(event.device_id, []).append(event)
    rows = []
    for gate in sorted(by_gate):
        captures: Counter[int] = Counter()
        accepted: Counter[int] = Counter()
        days: set[str] = set()
        for event in by_gate[gate]:
            local = _local(event, zone)
            days.add(local.date().isoformat())
            captures[local.hour] += 1
            if event.decision is EdgeDecision.READ:
                accepted[local.hour] += 1
        hours = range(24)
        rows.append(
            GateVolume(
                gate=gate,
                days=len(days),
                captures=sum(captures.values()),
                accepted=sum(accepted.values()),
                night_captures=sum(captures[h] for h in hours if is_night(h)),
                night_accepted=sum(accepted[h] for h in hours if is_night(h)),
                captures_by_hour=tuple(captures[h] for h in hours),
                accepted_by_hour=tuple(accepted[h] for h in hours),
            )
        )
    return rows
