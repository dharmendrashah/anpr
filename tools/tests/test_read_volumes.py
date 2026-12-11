import read_volumes as rv
from anpr_core.edge import EdgeDecision, EdgeEvent
from anpr_core.site import load_zone
from anpr_core.volumes import gate_volumes


def _event(event_id: str, at: str, decision: EdgeDecision) -> EdgeEvent:
    return EdgeEvent(
        id=event_id,
        device_id="gate-01",
        gate="gate-01",
        camera_id="cam1",
        captured_at=at,
        decision=decision,
        digits="1871" if decision is EdgeDecision.READ else None,
    )


def test_the_report_names_the_gate_the_counts_and_the_bounds() -> None:
    events = [
        _event("a", "2026-12-04T06:00:00Z", EdgeDecision.READ),
        _event("b", "2026-12-04T06:05:00Z", EdgeDecision.HELD),
    ]
    text = rv.render(gate_volumes(events, load_zone("Asia/Muscat")))
    assert "gate-01: 2 captures over 1 days, 1 accepted (50%" in text
    assert "fleet: 2 captures, 1 accepted, 1 gates" in text
    assert rv.HOUR_ROW in text


def test_an_empty_window_says_so() -> None:
    assert rv.render([]) == "no events in the window"
