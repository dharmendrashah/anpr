from datetime import date

from anpr_core.analytics import by_day, count, each_day
from anpr_core.edge import EdgeDecision, EdgeEvent, Verification, VerificationStatus


def event(
    event_id: str,
    at: str,
    decision: EdgeDecision = EdgeDecision.READ,
    status: VerificationStatus | None = None,
) -> EdgeEvent:
    return EdgeEvent(
        id=event_id,
        device_id="d1",
        gate="G1",
        camera_id="cam1",
        captured_at=at,
        decision=decision,
        digits="1871" if decision is EdgeDecision.READ else None,
        verification=None if status is None else Verification(status=status),
    )


def test_counts_split_what_was_read_by_the_backend_answer() -> None:
    S = VerificationStatus
    events = [
        event("a", "2026-12-04T10:00:00Z", status=S.VERIFIED),
        event("b", "2026-12-04T10:01:00Z", status=S.VERIFIED),
        event("c", "2026-12-04T10:02:00Z", status=S.NOT_FOUND),
        event("d", "2026-12-04T10:03:00Z", status=S.REJECTED),
        event("e", "2026-12-04T10:04:00Z", status=S.ERROR),
        event("f", "2026-12-04T10:05:00Z", status=S.SKIPPED),
        event("g", "2026-12-04T10:06:00Z"),  # no result reported
        event("h", "2026-12-04T10:07:00Z", EdgeDecision.HELD),
        event("i", "2026-12-04T10:08:00Z", EdgeDecision.NO_PLATE),
    ]
    got = count(events)
    assert got.model_dump() == {
        "seen": 9,
        "read": 7,
        "confirmed": 2,
        "not_found": 1,
        "rejected": 1,
        "error": 1,
        "unasked": 2,
        "held": 1,
        "no_plate": 1,
    }
    assert got.confirmed + got.not_found + got.rejected + got.error + got.unasked == got.read
    assert got.read + got.held + got.no_plate == got.seen


def test_nothing_counts_as_zero() -> None:
    assert count([]).seen == 0


def test_a_day_is_an_oman_day_even_when_the_stored_time_has_another_offset() -> None:
    events = [
        event("utc-evening", "2026-12-04T19:59:59Z"),  # Oman 4 Dec 23:59:59
        event("utc-midnight", "2026-12-04T20:00:00Z"),  # Oman 5 Dec 00:00
        event("offset", "2026-12-05T01:30:00+05:30"),  # 4 Dec 20:00 UTC, Oman 5 Dec
    ]
    days = by_day(events)
    assert {d: c.seen for d, c in days.items()} == {date(2026, 12, 4): 1, date(2026, 12, 5): 2}


def test_days_without_a_capture_are_left_out_and_each_day_fills_them() -> None:
    days = by_day([event("a", "2026-12-04T10:00:00Z"), event("b", "2026-12-07T10:00:00Z")])
    assert sorted(days) == [date(2026, 12, 4), date(2026, 12, 7)]
    assert each_day(date(2026, 12, 4), date(2026, 12, 7)) == [
        date(2026, 12, 4),
        date(2026, 12, 5),
        date(2026, 12, 6),
        date(2026, 12, 7),
    ]
    assert each_day(date(2026, 12, 4), date(2026, 12, 4)) == [date(2026, 12, 4)]
