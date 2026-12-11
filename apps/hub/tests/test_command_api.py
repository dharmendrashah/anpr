from typing import Any

import pytest
from hub_support import World, build_hub

NOW = "2026-12-04T20:00:00Z"
REPORT = {"agent_version": "0.1.0", "sent_at": NOW, "hostname": "jetson"}
BASE = "/api/edge/devices/gate-01/commands"


@pytest.fixture
def world() -> World:
    return build_hub()


def _gate(world: World, name: str = "gate-01") -> str:
    made: Any = world.call("POST", "/api/edge/devices", {"id": name, "gate": "WB01"}).body
    return str(made["token"])


def _queue(world: World, kind: str = "run", text: str = "df -h") -> Any:
    reply = world.call("POST", BASE, {"kind": kind, "text": text})
    assert reply.status == 201, reply.body
    return reply.body


def _ack(world: World, token: str) -> Any:
    return world.call("POST", "/api/agent/report", REPORT, token=token).body


def test_a_command_waits_in_the_queue_until_the_agent_calls(world: World) -> None:
    token = _gate(world)
    queued = _queue(world)
    assert (queued["status"], queued["kind"], queued["text"]) == ("queued", "run", "df -h")
    ack = _ack(world, token)
    assert ack["command"] == {
        "id": queued["id"],
        "device_id": "gate-01",
        "kind": "run",
        "text": "df -h",
        "not_after": None,
        "signature": None,
    }
    assert ack["poll_seconds"] == 2  # a command is open: the agent calls often
    assert _ack(world, token)["command"] is None  # never handed over twice
    listed: Any = world.call("GET", BASE).body
    assert [c["status"] for c in listed["items"]] == ["running"]


def test_the_agents_answer_is_stored_with_its_exit_code(world: World) -> None:
    token = _gate(world)
    command_id = _queue(world)["id"]
    _ack(world, token)
    path = f"/api/agent/commands/{command_id}/result"
    reply = world.call("POST", path, {"exit_code": 0, "output": "Filesystem  Size"}, token=token)
    assert reply.status == 200
    got: Any = world.call("GET", f"{BASE}/{command_id}").body
    assert (got["status"], got["exit_code"], got["output"]) == ("done", 0, "Filesystem  Size")
    assert got["finished_at"] == NOW


def test_a_nonzero_exit_code_is_a_failed_command(world: World) -> None:
    token = _gate(world)
    command_id = _queue(world)["id"]
    _ack(world, token)
    path = f"/api/agent/commands/{command_id}/result"
    world.call("POST", path, {"exit_code": 126, "output": "not allowed"}, token=token)
    got: Any = world.call("GET", f"{BASE}/{command_id}").body
    assert (got["status"], got["exit_code"]) == ("failed", 126)


def test_a_second_answer_does_not_change_the_first(world: World) -> None:
    token = _gate(world)
    command_id = _queue(world)["id"]
    _ack(world, token)
    path = f"/api/agent/commands/{command_id}/result"
    world.call("POST", path, {"exit_code": 0, "output": "first"}, token=token)
    world.call("POST", path, {"exit_code": 1, "output": "second"}, token=token)
    got: Any = world.call("GET", f"{BASE}/{command_id}").body
    assert (got["status"], got["output"]) == ("done", "first")


def test_a_very_long_output_is_cut(world: World) -> None:
    token = _gate(world)
    command_id = _queue(world)["id"]
    _ack(world, token)
    world.call(
        "POST",
        f"/api/agent/commands/{command_id}/result",
        {"exit_code": 0, "output": "x" * 70_000},
        token=token,
    )
    got: Any = world.call("GET", f"{BASE}/{command_id}").body
    assert len(got["output"]) == 64 * 1024


def test_another_gate_cannot_answer_a_command_that_is_not_its_own(world: World) -> None:
    token = _gate(world)
    other = _gate(world, "gate-02")
    command_id = _queue(world)["id"]
    _ack(world, token)
    reply = world.call(
        "POST", f"/api/agent/commands/{command_id}/result", {"exit_code": 0}, token=other
    )
    assert reply.status == 404


def test_only_one_command_is_open_at_a_time(world: World) -> None:
    _gate(world)
    first = _queue(world)
    reply = world.call("POST", BASE, {"kind": "run", "text": "uptime"})
    assert reply.status == 409
    assert first["id"] in str(reply.body)


@pytest.mark.parametrize(
    "body",
    [
        {"kind": "action", "text": "format_disk"},
        {"kind": "run", "text": "df -h\nrm -rf /"},
        {"kind": "run", "text": "caf\u00e9"},
        {"kind": "run", "text": ""},
        {"kind": "run", "text": "x" * 501},
        {"kind": "exec", "text": "df"},
        {"kind": "run", "text": "df", "extra": 1},
    ],
)
def test_a_request_of_the_wrong_shape_is_refused(world: World, body: dict[str, object]) -> None:
    _gate(world)
    assert world.call("POST", BASE, body).status == 422


def test_a_known_action_is_accepted_and_an_unknown_gate_is_not_found(world: World) -> None:
    _gate(world)
    assert _queue(world, "action", "clean_images")["text"] == "clean_images"
    assert (
        world.call(
            "POST", "/api/edge/devices/nobody/commands", {"kind": "run", "text": "df"}
        ).status
        == 404
    )
    assert world.call("GET", "/api/edge/devices/nobody/commands").status == 404


def test_a_waiting_command_can_be_cancelled_but_a_running_one_cannot(world: World) -> None:
    token = _gate(world)
    first = _queue(world)
    cancelled: Any = world.call("POST", f"{BASE}/{first['id']}/cancel").body
    assert cancelled["status"] == "cancelled"
    assert _ack(world, token)["command"] is None  # a cancelled command is not handed over
    second = _queue(world)
    _ack(world, token)
    assert world.call("POST", f"{BASE}/{second['id']}/cancel").status == 409


def test_a_command_the_gate_never_picked_up_expires(world: World) -> None:
    _gate(world)
    queued = _queue(world)
    world.now = "2026-12-04T20:10:01Z"
    got: Any = world.call("GET", f"{BASE}/{queued['id']}").body
    assert got["status"] == "expired"
    page: Any = world.call("GET", BASE).body
    assert [c["status"] for c in page["items"]] == ["expired"]
    assert world.call("POST", BASE, {"kind": "run", "text": "df"}).status == 201  # queue is free


def test_the_agent_is_not_told_to_hurry_when_nothing_is_open(world: World) -> None:
    token = _gate(world)
    assert _ack(world, token)["poll_seconds"] == 30


def test_commands_need_the_owners_token_and_results_need_a_device_login(world: World) -> None:
    _gate(world)
    assert world.call("POST", BASE, {"kind": "run", "text": "df"}, token=None).status == 401
    assert world.call("GET", BASE, token="wrong").status == 401
    assert (
        world.call("POST", "/api/agent/commands/abc/result", {"exit_code": 0}, token="x").status
        == 401
    )


def test_the_agent_is_told_to_call_often_while_the_console_page_is_open(world: World) -> None:
    token = _gate(world)
    assert _ack(world, token)["poll_seconds"] == 30
    world.call("GET", BASE)  # the page asks for its list
    assert _ack(world, token)["poll_seconds"] == 2
    world.now = "2026-12-04T20:00:16Z"
    assert _ack(world, token)["poll_seconds"] == 30  # the page stopped asking


def test_a_report_does_not_wipe_the_console_mark(world: World) -> None:
    token = _gate(world)
    _ack(world, token)
    world.call("GET", BASE)
    _ack(world, token)
    stored = world.agents.get("gate-01")
    assert stored is not None
    assert stored.console_seen_at == NOW
