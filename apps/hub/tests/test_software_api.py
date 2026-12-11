from typing import Any

import pytest
from hub_support import World, build_hub

NOW = "2026-12-04T20:00:00Z"
REPORT = {"agent_version": "0.1.0", "sent_at": NOW}


@pytest.fixture
def world() -> World:
    return build_hub()


def _gate(world: World, name: str = "gate-01") -> str:
    made: Any = world.call("POST", "/api/edge/devices", {"id": name, "gate": "WB01"}).body
    token = str(made["token"])
    beat = {"camera_status": {"left": "ok"}, "software_version": "1.6.0", "queue_depth": 2}
    world.call("POST", "/api/edge/heartbeat", {**beat, "models": {"plate": "p-1"}}, token=token)
    return token


def _publish(world: World, version: str, note: str = "") -> None:
    reply = world.call("POST", "/api/software", {"version": version, "note": note})
    assert reply.status == 201


def _ack(world: World, token: str) -> Any:
    return world.call("POST", "/api/agent/report", REPORT, token=token).body


def _event(world: World, token: str, captured_at: str) -> None:
    body = {
        "id": "evt-" + "".join(c for c in captured_at if c.isdigit()),
        "camera_id": "left",
        "captured_at": captured_at,
        "decision": "no_plate",
        "vehicle_area": 0.1,
        "frames_seen": 1,
        "agreeing_frames": 0,
        "latency_ms": 100,
        "models": {},
        "software_version": "1.6.0",
    }
    assert world.call("POST", "/api/edge/events", body, token=token).status in (200, 201)


def test_publishing_lists_a_version_and_moves_no_gate(world: World) -> None:
    token = _gate(world)
    _publish(world, "1.7.0", "veto only")
    view: Any = world.call("GET", "/api/software").body
    assert [v["version"] for v in view["versions"]] == ["1.7.0"]
    assert view["stable"] is None
    assert view["gates"][0]["effective"] is None
    assert _ack(world, token)["update"] is None


def test_the_same_version_cannot_be_published_twice(world: World) -> None:
    _publish(world, "1.7.0")
    assert world.call("POST", "/api/software", {"version": "1.7.0"}).status == 409


@pytest.mark.parametrize("version", ["1.7", "v1.7.0", "1.7.0-cpu", "1.7.0; rm -rf", ""])
def test_a_version_must_look_like_a_version(world: World, version: str) -> None:
    assert world.call("POST", "/api/software", {"version": version}).status == 422


def test_a_gate_is_asked_to_run_the_version_the_owner_picked(world: World) -> None:
    token = _gate(world)
    _publish(world, "1.7.0")
    reply = world.call("PUT", "/api/software/devices/gate-01", {"target": "1.7.0"})
    assert reply.status == 200
    assert _ack(world, token)["update"] == {"target": "1.7.0", "quiet": True}
    view: Any = world.call("GET", "/api/software").body
    gate = view["gates"][0]
    assert (gate["running"], gate["target"], gate["effective"]) == ("1.6.0", "1.7.0", "1.7.0")


def test_a_target_must_be_a_published_version_for_a_known_gate(world: World) -> None:
    _gate(world)
    assert world.call("PUT", "/api/software/devices/gate-01", {"target": "9.9.9"}).status == 409
    _publish(world, "1.7.0")
    assert world.call("PUT", "/api/software/devices/nobody", {"target": "1.7.0"}).status == 404
    both = {"target": "1.7.0", "follow_stable": True}
    assert world.call("PUT", "/api/software/devices/gate-01", both).status == 422


def test_a_gate_that_follows_stable_moves_when_stable_moves(world: World) -> None:
    token = _gate(world)
    _gate(world, "gate-02")
    _publish(world, "1.6.0")
    _publish(world, "1.7.0")
    world.call("PUT", "/api/software/devices/gate-01", {"follow_stable": True})
    assert _ack(world, token)["update"] is None  # nothing is stable yet
    world.call("POST", "/api/software/1.6.0/stable")
    assert _ack(world, token)["update"]["target"] == "1.6.0"
    world.now = "2026-12-04T20:10:00Z"
    world.call("POST", "/api/software/1.7.0/stable")
    assert _ack(world, token)["update"]["target"] == "1.7.0"
    view: Any = world.call("GET", "/api/software").body
    assert view["stable"] == "1.7.0"
    assert [g["effective"] for g in view["gates"]] == ["1.7.0", None]  # gate-02 does not follow


def test_marking_an_unknown_version_stable_is_a_404(world: World) -> None:
    assert world.call("POST", "/api/software/1.7.0/stable").status == 404


def test_the_gate_is_not_quiet_while_vehicles_are_passing(world: World) -> None:
    token = _gate(world)
    _publish(world, "1.7.0")
    world.call("PUT", "/api/software/devices/gate-01", {"target": "1.7.0"})
    _event(world, token, "2026-12-04T19:57:00Z")
    assert _ack(world, token)["update"]["quiet"] is False
    world.now = "2026-12-04T20:04:00Z"  # the pass is now over 5 minutes old
    assert _ack(world, token)["update"]["quiet"] is True


def test_a_pass_at_another_gate_does_not_stop_this_one(world: World) -> None:
    token = _gate(world)
    other = _gate(world, "gate-02")
    _publish(world, "1.7.0")
    world.call("PUT", "/api/software/devices/gate-01", {"target": "1.7.0"})
    _event(world, other, "2026-12-04T19:59:00Z")
    assert _ack(world, token)["update"]["quiet"] is True


def test_the_ack_says_what_the_gate_software_last_reported(world: World) -> None:
    token = _gate(world)
    assert _ack(world, token)["gate"] == {
        "software_version": "1.6.0",
        "last_seen_at": NOW,
        "models": {"plate": "p-1"},
        "camera_status": {"left": "ok"},
        "queue_depth": 2,
    }


def test_the_dashboard_sees_what_the_agent_says_about_the_update(world: World) -> None:
    token = _gate(world)
    report = {**REPORT, "update_state": "rolled_back", "update_note": "queue grew"}
    world.call("POST", "/api/agent/report", report, token=token)
    view: Any = world.call("GET", "/api/software").body
    gate = view["gates"][0]
    assert (gate["update_state"], gate["update_note"]) == ("rolled_back", "queue grew")


def test_the_software_calls_need_the_admin_token(world: World) -> None:
    token = _gate(world)
    assert world.call("GET", "/api/software", token=None).status == 401
    assert world.call("GET", "/api/software", token=token).status in (401, 403)
    assert world.call("POST", "/api/software", {"version": "1.7.0"}, token=token).status in (
        401,
        403,
    )
