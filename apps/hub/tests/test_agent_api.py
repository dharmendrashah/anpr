from typing import Any

import pytest
from hub_support import World, build_hub

NOW = "2026-12-04T20:00:00Z"
REPORT = {
    "agent_version": "0.1.0",
    "sent_at": NOW,
    "hostname": "jetson-wb1",
    "interfaces": [{"name": "eth0", "up": True, "addresses": ["172.19.22.40"]}],
    "ram_total_mb": 7600,
    "ram_used_mb": 3000,
    "container_state": "running",
}


@pytest.fixture
def world() -> World:
    return build_hub()


def _gate(world: World, name: str = "gate-01", *, beat: bool = True) -> str:
    made: Any = world.call("POST", "/api/edge/devices", {"id": name, "gate": "WB01"}).body
    token = str(made["token"])
    if beat:
        world.call("POST", "/api/edge/heartbeat", {"camera_status": {"left": "ok"}}, token=token)
    return token


def test_a_report_is_stored_and_the_agent_is_told_when_to_call_again(world: World) -> None:
    token = _gate(world)
    reply = world.call("POST", "/api/agent/report", REPORT, token=token)
    assert reply.status == 200
    body: Any = reply.body
    assert (body["ok"], body["server_time"], body["poll_seconds"]) == (True, NOW, 30)
    assert body["update"] is None
    detail: Any = world.call("GET", "/api/agent/devices/gate-01").body
    assert detail["record"]["report"]["hostname"] == "jetson-wb1"
    assert detail["record"]["clock_offset_s"] == 0.0
    assert detail["health"] == {"status": "green", "reasons": [], "agent": True}


def test_the_address_the_hub_saw_is_kept_but_a_junk_header_is_not(world: World) -> None:
    token = _gate(world)
    headers = {"authorization": f"Bearer {token}", "x-forwarded-for": "203.0.113.9, 10.1.1.1"}
    from anpr_hub.http import Request

    world.hub.handle(Request("POST", "/api/agent/report", {}, REPORT, headers))
    detail: Any = world.call("GET", "/api/agent/devices/gate-01").body
    assert detail["record"]["seen_ip"] == "203.0.113.9"
    headers["x-forwarded-for"] = "<script>"
    world.hub.handle(Request("POST", "/api/agent/report", {}, REPORT, headers))
    detail = world.call("GET", "/api/agent/devices/gate-01").body
    assert detail["record"]["seen_ip"] is None


def test_a_newer_report_replaces_the_older_one(world: World) -> None:
    token = _gate(world)
    world.call("POST", "/api/agent/report", REPORT, token=token)
    world.call("POST", "/api/agent/report", {**REPORT, "hostname": "renamed"}, token=token)
    detail: Any = world.call("GET", "/api/agent/devices/gate-01").body
    assert detail["record"]["report"]["hostname"] == "renamed"


def test_fields_a_newer_agent_adds_are_ignored_not_refused(world: World) -> None:
    token = _gate(world)
    reply = world.call("POST", "/api/agent/report", {**REPORT, "a_future_reading": 1}, token=token)
    assert reply.status == 200


def test_a_report_needs_a_device_login(world: World) -> None:
    _gate(world)
    assert world.call("POST", "/api/agent/report", REPORT, token=None).status == 401
    assert world.call("POST", "/api/agent/report", REPORT, token="wrong").status == 401


def test_a_disabled_device_cannot_report(world: World) -> None:
    token = _gate(world)
    world.call("PUT", "/api/edge/devices/gate-01/enabled", {"enabled": False})
    assert world.call("POST", "/api/agent/report", REPORT, token=token).status == 403


@pytest.mark.parametrize(
    "body",
    [
        {},
        {**REPORT, "sent_at": "not a time"},
        {**REPORT, "cpu_load_pct": 140},
        {**REPORT, "ram_used_mb": -1},
        {**REPORT, "interfaces": [{"name": "x" * 40, "up": True}]},
    ],
)
def test_a_malformed_report_is_refused_and_nothing_is_stored(world: World, body: Any) -> None:
    token = _gate(world)
    assert world.call("POST", "/api/agent/report", body, token=token).status == 422
    assert world.agents.list() == []


def test_a_clock_a_day_out_is_refused(world: World) -> None:
    token = _gate(world)
    reply = world.call(
        "POST", "/api/agent/report", {**REPORT, "sent_at": "2026-12-06T20:00:00Z"}, token=token
    )
    assert reply.status == 422
    assert world.agents.list() == []


def test_a_clock_a_little_out_is_stored_and_makes_the_gate_red(world: World) -> None:
    token = _gate(world)
    world.call(
        "POST", "/api/agent/report", {**REPORT, "sent_at": "2026-12-04T20:02:00Z"}, token=token
    )
    detail: Any = world.call("GET", "/api/agent/devices/gate-01").body
    assert detail["record"]["clock_offset_s"] == 120.0
    assert detail["health"]["status"] == "red"


def test_health_lists_every_device_and_goes_stale_as_time_passes(world: World) -> None:
    token = _gate(world)
    _gate(world, "gate-02", beat=False)
    world.call("POST", "/api/agent/report", REPORT, token=token)
    page: Any = world.call("GET", "/api/agent/health").body
    by_id = {i["device_id"]: i for i in page["items"]}
    assert by_id["gate-01"]["health"]["status"] == "green"
    assert by_id["gate-01"]["report_at"] == NOW
    assert by_id["gate-02"]["health"]["status"] == "red"  # never reported
    assert by_id["gate-02"]["report_at"] is None
    world.now = "2026-12-04T20:05:00Z"
    again: Any = world.call("GET", "/api/agent/health").body
    assert {i["device_id"]: i["health"]["status"] for i in again["items"]}["gate-01"] == "red"


def test_the_dashboard_calls_need_the_admin_token(world: World) -> None:
    _gate(world)
    assert world.call("GET", "/api/agent/health", token=None).status == 401
    assert world.call("GET", "/api/agent/devices/gate-01", token="nope").status == 401


def test_an_unknown_device_is_a_404(world: World) -> None:
    assert world.call("GET", "/api/agent/devices/nobody").status == 404


def test_a_device_with_no_agent_still_has_a_detail_with_no_record(world: World) -> None:
    _gate(world)
    detail: Any = world.call("GET", "/api/agent/devices/gate-01").body
    assert detail["record"] is None
    assert detail["health"]["agent"] is False
