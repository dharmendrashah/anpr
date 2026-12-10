from typing import Any

import pytest
from hub_support import TOKEN, World, build_hub

FOUND = {
    "exposure_mode": "automatic",
    "shutter": 100,
    "gain": 0,
    "noise_2d": 128,
    "noise_3d": 128,
    "sharpness": 128,
    "bitrate": 4352,
}
NIGHT = {**FOUND, "exposure_mode": "manual", "shutter": 250, "gain": 40}
BASE = "/api/edge/devices/gate-01/cameras/left/settings"


@pytest.fixture
def world() -> World:
    return build_hub()


def _gate(world: World, software: str = "1.1.0") -> str:
    made: Any = world.call("POST", "/api/edge/devices", {"id": "gate-01", "gate": "WB01"}).body
    token = str(made["token"])
    beat = {"camera_status": {}, "software_version": software}
    world.call("POST", "/api/edge/heartbeat", beat, token=token)
    return token


def _report(world: World, token: str, **fields: Any) -> Any:
    body = {"camera_id": "left", "reachable": True, "observed": FOUND, **fields}
    return world.call("POST", "/api/edge/camera-report", body, token=token)


def _ready(world: World) -> str:
    token = _gate(world)
    assert _report(world, token).status == 200
    return token


def test_the_first_report_makes_version_0_and_the_camera_is_listed(world: World) -> None:
    _ready(world)
    rows: Any = world.call("GET", "/api/edge/cameras").body
    assert [(r["camera_id"], r["status"], r["active_version"]) for r in rows["items"]] == [
        ("left", "applied", 0)
    ]


def test_a_save_waits_for_the_gate_which_picks_it_up_and_reports(world: World) -> None:
    token = _ready(world)
    saved = world.call("POST", BASE, {"values": NIGHT, "note": "night", "base_version": 0})
    assert saved.status == 202
    work: Any = world.call("GET", "/api/edge/camera-work", token=token).body
    pending = work["cameras"][0]["pending"]
    assert (pending["version"], pending["values"]["shutter"]) == (1, 250)
    done = _report(world, token, observed=NIGHT, applied={"version": 1, "ok": True, "error": None})
    assert done.body["active_version"] == 1
    again: Any = world.call("GET", "/api/edge/camera-work", token=token).body
    assert again["cameras"][0]["pending"] is None
    detail: Any = world.call("GET", BASE).body
    assert [v["version"] for v in detail["versions"]] == [1, 0]
    assert detail["versions"][0]["created_by"] == "admin"


def test_a_failed_change_shows_its_error_on_the_hub(world: World) -> None:
    token = _ready(world)
    world.call("POST", BASE, {"values": NIGHT})
    _report(world, token, applied={"version": 1, "ok": False, "error": "gain stayed 0"})
    detail: Any = world.call("GET", BASE).body
    assert detail["camera"]["status"] == "failed"
    assert detail["versions"][0]["error"] == "gain stayed 0"
    assert detail["camera"]["active_version"] == 0


def test_a_change_nobody_picks_up_fails_after_a_minute(world: World) -> None:
    _ready(world)
    world.call("POST", BASE, {"values": NIGHT})
    world.now = "2026-12-04T20:02:00Z"
    detail: Any = world.call("GET", BASE).body
    assert "did not answer" in detail["versions"][0]["error"]


def test_a_second_save_while_one_waits_is_a_conflict(world: World) -> None:
    _ready(world)
    world.call("POST", BASE, {"values": NIGHT})
    assert world.call("POST", BASE, {"values": {**NIGHT, "gain": 50}}).status == 409


def test_saving_from_an_old_version_is_a_conflict(world: World) -> None:
    token = _ready(world)
    world.call("POST", BASE, {"values": NIGHT})
    _report(world, token, observed=NIGHT, applied={"version": 1, "ok": True})
    response = world.call("POST", BASE, {"values": FOUND, "base_version": 0})
    assert response.status == 409
    assert "changed to v1" in response.body["error"]  # type: ignore[index]


def test_nothing_changed_and_out_of_range_values_are_refused(world: World) -> None:
    _ready(world)
    assert world.call("POST", BASE, {"values": FOUND}).status == 422
    assert world.call("POST", BASE, {"values": {**NIGHT, "gain": 999}}).status in (400, 422)


def test_reset_makes_a_new_version_copied_from_v0(world: World) -> None:
    token = _ready(world)
    world.call("POST", BASE, {"values": NIGHT})
    _report(world, token, observed=NIGHT, applied={"version": 1, "ok": True})
    assert world.call("POST", BASE + "/reset", {}).status == 202
    detail: Any = world.call("GET", BASE).body
    newest = detail["versions"][0]
    assert (newest["version"], newest["values"], newest["note"]) == (2, FOUND, "Reset to v0")


def test_a_version_can_be_copied_to_another_camera(world: World) -> None:
    token = _ready(world)
    world.call("POST", BASE, {"values": NIGHT})
    _report(world, token, observed=NIGHT, applied={"version": 1, "ok": True})
    _report(world, token, camera_id="right")
    target = "/api/edge/devices/gate-01/cameras/right/settings/copy"
    body = {"from_device": "gate-01", "from_camera": "left", "from_version": 1}
    assert world.call("POST", target, body).status == 202
    detail: Any = world.call("GET", target.removesuffix("/copy")).body
    copied = detail["versions"][0]
    assert copied["values"] == NIGHT
    assert copied["copied_from"]["camera_id"] == "left"


def test_only_a_version_that_was_applied_can_be_copied(world: World) -> None:
    token = _ready(world)
    world.call("POST", BASE, {"values": NIGHT})
    _report(world, token, applied={"version": 1, "ok": False, "error": "no"})
    _report(world, token, camera_id="right")
    target = "/api/edge/devices/gate-01/cameras/right/settings/copy"
    body = {"from_device": "gate-01", "from_camera": "left", "from_version": 1}
    assert world.call("POST", target, body).status == 422


def test_an_old_gate_is_told_to_update(world: World) -> None:
    token = _gate(world, software="1.0.2")
    _report(world, token)
    response = world.call("POST", BASE, {"values": NIGHT})
    assert response.status == 409
    assert "Update the gate" in response.body["error"]  # type: ignore[index]
    rows: Any = world.call("GET", "/api/edge/cameras").body
    assert rows["items"][0]["status"] == "update_gate"


def test_an_unknown_camera_or_gate_is_not_found(world: World) -> None:
    _gate(world)
    assert world.call("GET", BASE).status == 404
    assert world.call("GET", "/api/edge/devices/nobody/cameras/x/settings").status == 404


def test_the_camera_calls_need_the_right_login(world: World) -> None:
    _ready(world)
    assert world.call("GET", "/api/edge/camera-work", token=TOKEN).status == 401
    assert world.call("GET", "/api/edge/cameras", token="x" * 24).status == 401
    assert world.call("GET", "/api/edge/cameras", token=None).status == 401


def test_a_camera_that_stops_answering_is_shown_unreachable(world: World) -> None:
    token = _ready(world)
    _report(world, token, reachable=False, observed=None, error="no answer")
    rows: Any = world.call("GET", "/api/edge/cameras").body
    assert (rows["items"][0]["status"], rows["items"][0]["last_error"]) == (
        "unreachable",
        "no answer",
    )


SCHEDULE = "/api/edge/devices/gate-01/cameras/left/schedule"


def _with_v1(world: World) -> str:
    token = _ready(world)
    world.call("POST", BASE, {"values": NIGHT})
    _report(world, token, observed=NIGHT, applied={"version": 1, "ok": True})
    return token


def _place(world: World) -> None:
    site = {"timezone": "Asia/Muscat", "latitude": 24.35, "longitude": 56.71}
    assert world.call("PUT", "/api/edge/devices/gate-01", {"site": site}).status == 200


def test_a_schedule_is_saved_and_handed_to_the_gate_with_the_values_it_needs(world: World) -> None:
    token = _with_v1(world)
    _place(world)
    rows = [
        {"at": "clock", "time": "06:00", "version": 0},
        {"at": "sunset", "offset_minutes": -30, "version": 1},
    ]
    saved = world.call("PUT", SCHEDULE, {"paused": False, "rows": rows})
    assert saved.status == 200
    work: Any = world.call("GET", "/api/edge/camera-work", token=token).body
    item = work["cameras"][0]
    assert item["schedule"]["rows"] == [
        {"at": "clock", "time": "06:00", "offset_minutes": 0, "version": 0},
        {"at": "sunset", "time": None, "offset_minutes": -30, "version": 1},
    ]
    assert item["site"]["timezone"] == "Asia/Muscat"
    assert item["scheduled_values"]["1"]["shutter"] == 250


def test_a_sun_row_needs_the_gates_place(world: World) -> None:
    _with_v1(world)
    response = world.call("PUT", SCHEDULE, {"rows": [{"at": "sunset", "version": 1}]})
    assert response.status == 422
    assert "time zone and place" in response.body["error"]  # type: ignore[index]


def test_a_schedule_can_only_use_versions_that_were_applied(world: World) -> None:
    _with_v1(world)
    assert (
        world.call(
            "PUT", SCHEDULE, {"rows": [{"at": "clock", "time": "06:00", "version": 7}]}
        ).status
        == 422
    )


def test_a_malformed_row_is_refused(world: World) -> None:
    _with_v1(world)
    assert world.call(
        "PUT", SCHEDULE, {"rows": [{"at": "clock", "time": "6am", "version": 0}]}
    ).status in (400, 422)


def test_a_scheduled_switch_changes_the_active_version_and_shows_in_the_history(
    world: World,
) -> None:
    token = _with_v1(world)
    scheduled = {"version": 0, "ok": True, "scheduled": True}
    done = _report(world, token, observed=FOUND, applied=scheduled)
    done_body: Any = done.body
    assert done_body["active_version"] == 0
    detail: Any = world.call("GET", BASE).body
    assert [(s["version"], s["ok"]) for s in detail["switches"]] == [(0, True)]
    assert [v["version"] for v in detail["versions"]] == [1, 0]  # no new version was made


def test_a_failed_scheduled_switch_keeps_the_version_and_says_why(world: World) -> None:
    token = _with_v1(world)
    _report(
        world,
        token,
        applied={"version": 0, "ok": False, "error": "gain stayed 40", "scheduled": True},
    )
    detail: Any = world.call("GET", BASE).body
    assert detail["camera"]["active_version"] == 1
    assert detail["switches"][0]["error"] == "gain stayed 40"


SNAP = "/api/edge/devices/gate-01/cameras/left/snapshot"


def _snap_ready(world: World) -> str:
    token = _gate(world, "1.3.0")
    assert _report(world, token).status == 200
    return token


def test_asking_for_a_picture_hands_the_gate_an_upload_link_and_shows_it_when_sent(
    world: World,
) -> None:
    token = _snap_ready(world)
    asked = world.call("POST", SNAP)
    assert asked.status == 202
    asked_body: Any = asked.body
    assert asked_body["snapshot_waiting"] is True
    work: Any = world.call("GET", "/api/edge/camera-work", token=token).body
    assert work["cameras"][0]["snapshot"]["upload_url"]
    done = _report(world, token, snapshot={"ok": True})
    assert done.status == 200
    detail: Any = world.call("GET", BASE).body
    assert detail["snapshot_waiting"] is False
    assert (detail["snapshot"]["settings_version"], detail["snapshot"]["error"]) == (0, None)
    assert detail["snapshot"]["url"]
    again: Any = world.call("GET", "/api/edge/camera-work", token=token).body
    assert again["cameras"][0]["snapshot"] is None


def test_a_picture_the_gate_could_not_take_shows_why(world: World) -> None:
    token = _snap_ready(world)
    world.call("POST", SNAP)
    _report(world, token, snapshot={"ok": False, "error": "no recent picture"})
    detail: Any = world.call("GET", BASE).body
    assert detail["snapshot"]["error"] == "no recent picture"
    assert detail["snapshot"]["url"] is None


def test_a_picture_the_gate_never_sends_fails_on_the_hub(world: World) -> None:
    _snap_ready(world)
    world.call("POST", SNAP)
    world.now = "2026-12-04T20:05:00Z"
    detail: Any = world.call("GET", BASE).body
    assert "did not answer" in detail["snapshot"]["error"]
    assert detail["snapshot_waiting"] is False


def test_an_old_gate_or_a_recording_cannot_be_asked_for_a_picture(world: World) -> None:
    _ready(world)  # software 1.1.0
    old = world.call("POST", SNAP)
    assert old.status == 409
    assert "Update the gate software" in str(old.body)


def test_a_gate_before_1_5_0_is_not_sent_the_new_settings_and_cannot_save_them(
    world: World,
) -> None:
    token = _gate(world, software="1.4.0")
    _report(world, token)
    refused = world.call("POST", BASE, {"values": {**NIGHT, "day_night": "automatic"}})
    assert refused.status == 409
    assert "Update the gate" in refused.body["error"]  # type: ignore[index]
    assert world.call("POST", BASE, {"values": NIGHT, "base_version": 0}).status == 202
    work: Any = world.call("GET", "/api/edge/camera-work", token=token).body
    sent = work["cameras"][0]["pending"]["values"]
    assert not {"shutter_slowest", "gain_max", "day_night"} & sent.keys()


def test_a_newer_gate_gets_the_limits_and_day_night_and_reports_them_back(world: World) -> None:
    token = _gate(world, software="1.5.0")
    seen = {**FOUND, "shutter_slowest": 30, "gain_max": 100, "day_night": "day"}
    assert _report(world, token, observed=seen).status == 200
    wanted = {**seen, "shutter_slowest": 500, "day_night": "automatic"}
    assert world.call("POST", BASE, {"values": wanted, "base_version": 0}).status == 202
    work: Any = world.call("GET", "/api/edge/camera-work", token=token).body
    assert work["cameras"][0]["pending"]["values"]["shutter_slowest"] == 500
    done = _report(world, token, observed=wanted, applied={"version": 1, "ok": True, "error": None})
    assert (done.body["active_version"], done.body["drift"]) == (1, [])
