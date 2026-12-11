from zoneinfo import ZoneInfo

from anpr_core.edge import EdgeDecision, EdgeEvent
from anpr_core.volumes import gate_volumes, is_night

MUSCAT = ZoneInfo("Asia/Muscat")  # UTC+4


def event(
    event_id: str, at: str, gate: str = "G1", read: bool = True, device: str = "d1"
) -> EdgeEvent:
    decision = EdgeDecision.READ if read else EdgeDecision.HELD
    return EdgeEvent(
        id=event_id,
        device_id=device,
        gate=gate,
        camera_id="cam1",
        captured_at=at,
        decision=decision,
        digits="1871" if read else None,
    )


def test_hours_are_site_hours_not_utc() -> None:
    rows = gate_volumes([event("a", "2026-12-04T07:30:00Z")], MUSCAT)  # 11:30 in Muscat
    assert rows[0].captures_by_hour[11] == 1
    assert rows[0].captures_by_hour[7] == 0


def test_night_is_before_six_and_from_eighteen() -> None:
    assert [is_night(h) for h in (5, 6, 17, 18, 23, 0)] == [True, False, False, True, True, True]


def test_a_gate_row_counts_captures_accepted_and_night() -> None:
    events = [
        event("a", "2026-12-04T06:00:00Z"),  # 10:00 day, accepted
        event("b", "2026-12-04T06:10:00Z", read=False),  # day, held
        event("c", "2026-12-04T15:00:00Z"),  # 19:00 night, accepted
        event("d", "2026-12-05T15:00:00Z", read=False),  # next day, night, held
    ]
    (row,) = gate_volumes(events, MUSCAT)
    assert (row.days, row.captures, row.accepted) == (2, 4, 2)
    assert (row.night_captures, row.night_accepted) == (2, 1)
    assert row.accept_share == 0.5
    assert row.accepted_per_day == 1.0
    low, high = row.accept_share_bounds
    assert low < 0.5 < high


def test_gates_are_kept_apart_and_sorted() -> None:
    events = [
        event("a", "2026-12-04T06:00:00Z", device="B"),
        event("b", "2026-12-04T06:00:00Z", device="A"),
    ]
    assert [r.gate for r in gate_volumes(events, MUSCAT)] == ["A", "B"]


def test_a_day_is_a_site_day() -> None:
    # 20:30Z is 00:30 the next day in Muscat, so these two events fall on two site days
    events = [event("a", "2026-12-04T19:00:00Z"), event("b", "2026-12-04T20:30:00Z")]
    (row,) = gate_volumes(events, MUSCAT)
    assert row.days == 2


def test_no_events_give_no_rows() -> None:
    assert gate_volumes([], MUSCAT) == []


def test_one_device_with_two_spellings_of_its_gate_is_one_row() -> None:
    # the live events carry "WB02 right" and "wb02-left" style names; the device id is the key
    events = [
        event("a", "2026-12-04T06:00:00Z", gate="WB02 right"),
        event("b", "2026-12-04T06:05:00Z", gate="wb02-right"),
    ]
    (row,) = gate_volumes(events, MUSCAT)
    assert (row.gate, row.captures) == ("d1", 2)
