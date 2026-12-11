from typing import Any

import pytest
from anpr_core.agent import AgentRecord, AgentReport, assess, clock_offset
from anpr_core.edge import EdgeDevice

NOW = "2026-12-11T10:00:00Z"


def _device(**fields: Any) -> EdgeDevice:
    base: dict[str, Any] = {
        "id": "gate-01",
        "gate": "WB01",
        "created_at": "2026-12-01T00:00:00Z",
        "token_hash": "x",
        "last_seen_at": "2026-12-11T09:59:30Z",
        "camera_status": {"left": "ok"},
    }
    return EdgeDevice(**{**base, **fields})


def _record(received_at: str = NOW, offset: float = 0.0, **fields: Any) -> AgentRecord:
    report = AgentReport(agent_version="0.1.0", sent_at=NOW, **fields)
    return AgentRecord(id="gate-01", received_at=received_at, clock_offset_s=offset, report=report)


def _texts(device: EdgeDevice, record: AgentRecord | None) -> list[str]:
    return [r.text for r in assess(device, record, NOW).reasons]


def test_a_quiet_healthy_gate_is_green() -> None:
    health = assess(_device(), _record(container_state="running", ram_total_mb=8000), NOW)
    assert (health.status, health.reasons, health.agent) == ("green", [], True)


def test_a_gate_without_an_agent_is_judged_on_its_heartbeat_alone() -> None:
    health = assess(_device(camera_status={"left": "no picture"}), None, NOW)
    assert (health.status, health.agent) == ("red", False)
    assert [r.text for r in health.reasons] == ["camera left: no picture"]
    assert assess(_device(), None, NOW).status == "green"


def test_no_heartbeat_ever_or_for_three_minutes_is_red() -> None:
    assert _texts(_device(last_seen_at=None), None) == ["the gate software has never reported"]
    stale = _device(last_seen_at="2026-12-11T09:56:00Z", camera_status={"left": "down"})
    # a stale heartbeat's camera and queue readings are old, so they are not listed
    assert _texts(stale, None) == ["no word from the gate software for over 3 minutes"]


def test_a_silent_agent_is_red_and_its_old_readings_are_not_judged() -> None:
    old = _record(received_at="2026-12-11T09:50:00Z", container_state="exited")
    assert _texts(_device(), old) == ["no report from the device agent for over 3 minutes"]


def test_red_reasons_come_before_amber_ones() -> None:
    record = _record(
        container_state="exited",
        throttled=True,
        disks=[{"path": "/", "total_gb": 100, "used_gb": 96}],
    )
    health = assess(_device(queue_depth=500), record, NOW)
    assert health.status == "red"
    levels = [r.level for r in health.reasons]
    assert levels == sorted(levels, key=lambda level: level != "red")
    assert {"red", "amber"} <= set(levels)


@pytest.mark.parametrize(
    ("fields", "level", "text"),
    [
        ({"container_state": "exited"}, "red", "the gate container is exited"),
        ({"container_state": "missing"}, "red", "the gate container is missing"),
        ({"disks": [{"path": "/", "total_gb": 100, "used_gb": 96}]}, "red", "disk / is 96% full"),
        ({"disks": [{"path": "/", "total_gb": 100, "used_gb": 86}]}, "amber", "disk / is 86% full"),
        ({"ram_total_mb": 1000, "ram_used_mb": 920}, "amber", "memory is 92% used"),
        ({"gpu_temp_c": 83.0}, "amber", "running hot at 83 C"),
        ({"cpu_temp_c": 85.0, "gpu_temp_c": 60.0}, "amber", "running hot at 85 C"),
        ({"throttled": True}, "amber", "the processor is being slowed down (throttled)"),
        (
            {"container_restarts_hour": 3},
            "amber",
            "the gate container restarted 3 times in an hour",
        ),
        ({"update_state": "rolled_back"}, "amber", "the last software update rolled back"),
        ({"update_state": "failed"}, "amber", "the last software update failed"),
        (
            {"agent_note": "went back to 0.2.0: x"},
            "amber",
            "an agent update was undone: went back to 0.2.0: x",
        ),
        ({"reboot_required": True}, "amber", "a reboot is needed"),
    ],
)
def test_each_machine_rule(fields: dict[str, Any], level: str, text: str) -> None:
    reasons = assess(_device(), _record(**fields), NOW).reasons
    assert [(r.level, r.text) for r in reasons] == [(level, text)]


@pytest.mark.parametrize(
    "fields",
    [
        {"disks": [{"path": "/", "total_gb": 100, "used_gb": 85}]},  # exactly at the line is fine
        {"ram_total_mb": 1000, "ram_used_mb": 900},
        {"gpu_temp_c": 80.0},
        {"container_restarts_hour": 2},
        {"update_state": "idle"},
        {"ram_total_mb": 0, "ram_used_mb": 0},  # no total: no judgement, no division by zero
        {"disks": [{"path": "/", "total_gb": 0, "used_gb": 0}]},
    ],
)
def test_readings_at_the_line_or_missing_are_not_a_problem(fields: dict[str, Any]) -> None:
    assert _texts(_device(), _record(**fields)) == []


def test_a_clock_far_off_is_red_in_either_direction() -> None:
    assert _texts(_device(), _record(offset=45.0)) == ["the machine clock is +45 s off"]
    assert _texts(_device(), _record(offset=-45.0)) == ["the machine clock is -45 s off"]
    assert _texts(_device(), _record(offset=30.0)) == []


def test_a_long_event_queue_is_amber() -> None:
    assert _texts(_device(queue_depth=101), None) == ["101 events are waiting to be sent"]
    assert _texts(_device(queue_depth=100), None) == []


def test_clock_offset_is_the_machine_minus_the_hub() -> None:
    report = AgentReport(agent_version="0.1.0", sent_at="2026-12-11T10:00:42Z")
    assert clock_offset(report, NOW) == 42.0
