from typing import Any

import pytest
from anpr_core.edge import EdgeDecision, hash_token
from hub_support import NOW, TOKEN, World, build_hub

DEVICE_TOKEN_KEY = "token"


@pytest.fixture
def world() -> World:
    return build_hub()


def _register(world: World, device_id: str = "gate-01", gate: str = "WB01 in") -> str:
    response = world.call("POST", "/api/edge/devices", {"id": device_id, "gate": gate})
    assert response.status == 201
    return str(response.body[DEVICE_TOKEN_KEY])  # type: ignore[index]


def _device_call(
    world: World,
    token: str | None,
    method: str,
    path: str,
    body: object | None = None,
    query: dict[str, str] | None = None,
) -> Any:
    return world.call(method, path, body, query=query, token=token)


def _event(event_id: str = "evt-1", **changes: Any) -> dict[str, Any]:
    values: dict[str, Any] = {
        "id": event_id,
        "camera_id": "cam-1",
        "captured_at": "2026-12-04T19:59:30Z",
        "decision": "read",
        "digits": "1871",
        "letters": "WA",
        "ocr_confidence": 0.93,
        "vehicle_area": 0.16,
        "plate_sharpness": 1.8,
        "frames_seen": 6,
        "agreeing_frames": 5,
        "latency_ms": 310,
        "models": {"plate": "plate-3fe877059f"},
        "software_version": "0.1.0",
        "detections": [
            {
                "class_id": 1,
                "box": {"cx": 0.5, "cy": 0.4, "w": 0.4, "h": 0.4},
                "confidence": 0.95,
                "origin": "ai",
            },
            {
                "class_id": 0,
                "box": {"cx": 0.5, "cy": 0.55, "w": 0.1, "h": 0.04},
                "confidence": 0.9,
                "origin": "ai",
            },
        ],
    }
    return {**values, **changes}


# --- registering devices (the dashboard) ----------------------------------------------------


def test_a_new_device_gets_a_secret_shown_once_and_only_its_hash_is_kept(world: World) -> None:
    token = _register(world)
    assert len(token) >= 40
    stored = world.devices.get("gate-01")
    assert stored is not None
    assert stored.token_hash == hash_token(token)
    assert token not in stored.model_dump_json()
    listed = world.call("GET", "/api/edge/devices").body["items"]  # type: ignore[index]
    assert token not in str(listed)
    assert "token_hash" not in listed[0]


def test_a_device_id_can_only_be_registered_once(world: World) -> None:
    _register(world)
    assert world.call("POST", "/api/edge/devices", {"id": "gate-01", "gate": "other"}).status == 409


@pytest.mark.parametrize(
    "body", [{}, {"id": "a b", "gate": "g"}, {"id": "../x", "gate": "g"}, {"id": "ok"}]
)
def test_bad_device_registrations_are_refused(world: World, body: object) -> None:
    assert world.call("POST", "/api/edge/devices", body).status == 422


def test_only_the_admin_token_manages_devices(world: World) -> None:
    device_token = _register(world)
    for token in (None, "wrong", device_token):
        assert world.call("GET", "/api/edge/devices", token=token).status == 401
        assert (
            world.call("POST", "/api/edge/devices", {"id": "x", "gate": "g"}, token=token).status
            == 401
        )
        assert world.call("GET", "/api/edge/events", token=token).status == 401
        assert world.call("GET", "/api/edge/stats", token=token).status == 401


def test_a_lost_device_can_get_a_new_secret_and_the_old_one_stops_working(world: World) -> None:
    old = _register(world)
    new = str(world.call("POST", "/api/edge/devices/gate-01/token").body["token"])  # type: ignore[index]
    assert new != old
    assert _device_call(world, old, "POST", "/api/edge/heartbeat", {}).status == 401
    assert _device_call(world, new, "POST", "/api/edge/heartbeat", {}).status == 200
    assert world.call("POST", "/api/edge/devices/ghost/token").status == 404


def test_a_disabled_device_is_turned_away_until_enabled_again(world: World) -> None:
    token = _register(world)
    assert world.call("PUT", "/api/edge/devices/gate-01/enabled", {"enabled": False}).status == 200
    refused = _device_call(world, token, "POST", "/api/edge/heartbeat", {})
    assert refused.status == 403
    world.call("PUT", "/api/edge/devices/gate-01/enabled", {"enabled": True})
    assert _device_call(world, token, "POST", "/api/edge/heartbeat", {}).status == 200
    assert world.call("PUT", "/api/edge/devices/ghost/enabled", {"enabled": True}).status == 404


# --- device login ---------------------------------------------------------------------------


@pytest.mark.parametrize("token", [None, "", "nonsense", TOKEN])
def test_unknown_tokens_cannot_report(world: World, token: str | None) -> None:
    _register(world)
    assert _device_call(world, token, "POST", "/api/edge/heartbeat", {}).status == 401
    assert _device_call(world, token, "POST", "/api/edge/events", _event()).status == 401
    assert world.events.list_since("2000-01-01T00:00:00Z") == []


# --- heartbeat ------------------------------------------------------------------------------


def test_a_heartbeat_tells_the_hub_the_device_is_alive_and_what_it_runs(world: World) -> None:
    token = _register(world)
    beat = {
        "software_version": "0.1.0",
        "models": {"plate": "plate-3fe877059f"},
        "queue_depth": 4,
        "camera_status": {"cam-1": "ok", "cam-2": "no frames for 30 s"},
    }
    response = _device_call(world, token, "POST", "/api/edge/heartbeat", beat)
    assert response.body == {"ok": True, "server_time": NOW, "release": None}
    shown = world.call("GET", "/api/edge/devices").body["items"][0]  # type: ignore[index]
    assert shown["online"] is True
    assert (shown["software_version"], shown["queue_depth"]) == ("0.1.0", 4)
    assert shown["camera_status"]["cam-2"] == "no frames for 30 s"
    world.now = "2026-12-04T20:10:00Z"  # ten minutes of silence
    assert world.call("GET", "/api/edge/devices").body["items"][0]["online"] is False  # type: ignore[index]


@pytest.mark.parametrize(
    "beat",
    [
        {"queue_depth": -1},
        {"surprise": 1},
        {"models": {f"m{n}": "x" for n in range(40)}},
        {"software_version": "v" * 99},
    ],
)
def test_silly_heartbeats_are_refused(world: World, beat: dict[str, Any]) -> None:
    token = _register(world)
    assert _device_call(world, token, "POST", "/api/edge/heartbeat", beat).status == 422


# --- reporting a vehicle pass ---------------------------------------------------------------


def test_an_event_is_stored_with_the_devices_own_identity_and_gets_an_upload_link(
    world: World,
) -> None:
    token = _register(world, "gate-01", "WB01 in")
    response = _device_call(world, token, "POST", "/api/edge/events", _event())
    assert response.status == 201
    body = response.body
    assert body["content_type"] == "image/jpeg"
    assert body["upload_url"].startswith(
        "https://upload.example/hub/images/edge/gate-01/2026-12-04/"
    )
    stored = world.events.get("evt-1")
    assert stored is not None
    assert (stored.device_id, stored.gate, stored.received_at) == ("gate-01", "WB01 in", NOW)
    assert (stored.digits, stored.letters, stored.decision) == ("1871", "WA", EdgeDecision.READ)
    assert stored.image_uri == (
        "gs://hub/images/edge/gate-01/2026-12-04/20261204_195930_000000_1871WA_vehicle.jpg"
    )
    assert stored.image_uploaded is False
    assert [a.class_id for a in stored.detections] == [1, 0]


def test_a_device_cannot_claim_another_devices_name_or_gate(world: World) -> None:
    token = _register(world, "gate-01", "WB01 in")
    forged = _event(device_id="gate-99", gate="WB09 out")
    assert _device_call(world, token, "POST", "/api/edge/events", forged).status == 422
    stored_ok = _device_call(world, token, "POST", "/api/edge/events", _event("evt-2"))
    assert stored_ok.status == 201
    assert world.events.get("evt-2").gate == "WB01 in"  # type: ignore[union-attr]


def test_sending_the_same_event_again_changes_nothing_and_offers_the_link_again(
    world: World,
) -> None:
    token = _register(world)
    first = _device_call(world, token, "POST", "/api/edge/events", _event())
    again = _device_call(world, token, "POST", "/api/edge/events", _event(digits="9999"))
    assert (first.status, again.status) == (201, 200)
    assert again.body["upload_url"] == first.body["upload_url"]
    assert len(world.events.list_since("2000-01-01T00:00:00Z")) == 1
    assert world.events.get("evt-1").digits == "1871"  # type: ignore[union-attr]  # the first report stands


def test_an_event_id_cannot_be_taken_over_by_another_device(world: World) -> None:
    first, second = _register(world, "gate-01"), _register(world, "gate-02")
    _device_call(world, first, "POST", "/api/edge/events", _event())
    clash = _device_call(world, second, "POST", "/api/edge/events", _event())
    assert clash.status == 409
    assert world.events.get("evt-1").device_id == "gate-01"  # type: ignore[union-attr]


def test_an_event_from_a_wrong_clock_is_refused_so_the_fault_is_noticed(world: World) -> None:
    token = _register(world)
    future = _event(captured_at="2026-12-04T22:00:00Z")
    refused = _device_call(world, token, "POST", "/api/edge/events", future)
    assert refused.status == 422
    assert "device clock" in refused.body["error"]
    near = _event("evt-2", captured_at="2026-12-04T20:05:00Z")  # a few minutes ahead is tolerated
    assert _device_call(world, token, "POST", "/api/edge/events", near).status == 201
    old = _event("evt-3", captured_at="2026-11-20T08:00:00Z")  # a long outage is replayed as it was
    assert _device_call(world, token, "POST", "/api/edge/events", old).status == 201


@pytest.mark.parametrize(
    "changes",
    [
        {"digits": "12ab"},
        {"digits": "1234567"},
        {"letters": "wa"},
        {"letters": "ABCD"},
        {"ocr_confidence": 1.4},
        {"vehicle_area": 2},
        {"decision": "maybe"},
        {"captured_at": "yesterday"},
        {"id": "../etc"},
        {"id": ""},
        {"frames_seen": 0},
        {"latency_ms": -5},
        {"surprise": True},
        {"detections": [{"class_id": 1, "box": {"cx": 0.99, "cy": 0.5, "w": 0.5, "h": 0.5}}]},
    ],
)
def test_events_that_make_no_sense_are_refused_and_stored_nowhere(
    world: World, changes: dict[str, Any]
) -> None:
    token = _register(world)
    assert _device_call(world, token, "POST", "/api/edge/events", _event(**changes)).status == 422
    assert world.events.list_since("2000-01-01T00:00:00Z") == []


def test_a_pass_with_no_plate_or_a_held_read_is_a_normal_event(world: World) -> None:
    token = _register(world)
    bare = _event(
        "evt-a",
        decision="no_plate",
        digits=None,
        letters=None,
        ocr_confidence=None,
        plate_sharpness=None,
    )
    assert _device_call(world, token, "POST", "/api/edge/events", bare).status == 201
    held = _event("evt-b", decision="held", ocr_confidence=0.4, letters=None)
    assert _device_call(world, token, "POST", "/api/edge/events", held).status == 201
    assert world.events.get("evt-a").image_uri.endswith("_xevta_vehicle.jpg")  # type: ignore[union-attr]


# --- confirming the picture -----------------------------------------------------------------


def test_the_event_is_marked_complete_only_when_the_picture_really_arrived(world: World) -> None:
    token = _register(world)
    uri = _device_call(world, token, "POST", "/api/edge/events", _event()).body["event"][
        "image_uri"
    ]
    early = _device_call(world, token, "POST", "/api/edge/events/evt-1/confirm")
    assert early.status == 409
    assert world.events.get("evt-1").image_uploaded is False  # type: ignore[union-attr]
    world.store.write_bytes(uri, b"jpeg")
    done = _device_call(world, token, "POST", "/api/edge/events/evt-1/confirm")
    assert done.status == 200
    assert done.body["upload_url"] is None  # nothing more to send
    assert world.events.get("evt-1").image_uploaded is True  # type: ignore[union-attr]
    again = _device_call(world, token, "POST", "/api/edge/events/evt-1/confirm")
    assert again.status == 200  # confirming twice is harmless
    repeat = _device_call(world, token, "POST", "/api/edge/events", _event())
    assert repeat.body["upload_url"] is None


def test_a_device_can_only_confirm_its_own_events(world: World) -> None:
    first, second = _register(world, "gate-01"), _register(world, "gate-02")
    _device_call(world, first, "POST", "/api/edge/events", _event())
    assert _device_call(world, second, "POST", "/api/edge/events/evt-1/confirm").status == 404
    assert _device_call(world, first, "POST", "/api/edge/events/ghost/confirm").status == 404


# --- looking at events (the dashboard) ------------------------------------------------------


def _fill(world: World) -> None:
    one, two = _register(world, "gate-01", "WB01 in"), _register(world, "gate-02", "WB02 out")
    spec = [
        (one, "a1", "read", 0.95, 300),
        (one, "a2", "read", 0.6, 500),
        (one, "a3", "held", 0.4, 400),
        (two, "b1", "no_plate", None, 200),
        (two, "b2", "read", 0.9, 100),
    ]
    for n, (token, event_id, decision, confidence, latency) in enumerate(spec):
        event = _event(
            event_id,
            decision=decision,
            ocr_confidence=confidence,
            latency_ms=latency,
            captured_at=f"2026-12-04T19:{10 + n}:00Z",
        )
        if decision == "no_plate":
            event.update(digits=None, letters=None)
        assert _device_call(world, token, "POST", "/api/edge/events", event).status == 201


def test_events_are_listed_newest_first_and_can_be_filtered(world: World) -> None:
    _fill(world)
    ids = [e["id"] for e in world.call("GET", "/api/edge/events").body["items"]]  # type: ignore[index]
    assert ids == ["b2", "b1", "a3", "a2", "a1"]
    only = world.call("GET", "/api/edge/events", query={"device": "gate-01"}).body["items"]  # type: ignore[index]
    assert [e["id"] for e in only] == ["a3", "a2", "a1"]
    held = world.call("GET", "/api/edge/events", query={"decision": "held"}).body["items"]  # type: ignore[index]
    assert [e["id"] for e in held] == ["a3"]
    page = world.call("GET", "/api/edge/events", query={"limit": "2", "offset": "1"}).body
    assert [e["id"] for e in page["items"]] == ["b1", "a3"]  # type: ignore[index]
    assert page["total"] == 5  # type: ignore[index]


def test_only_events_inside_the_time_window_are_listed(world: World) -> None:
    token = _register(world)
    _device_call(
        world, token, "POST", "/api/edge/events", _event("old", captured_at="2026-12-01T10:00:00Z")
    )
    _device_call(
        world, token, "POST", "/api/edge/events", _event("new", captured_at="2026-12-04T19:30:00Z")
    )
    day = world.call("GET", "/api/edge/events").body["items"]  # type: ignore[index]
    assert [e["id"] for e in day] == ["new"]
    week = world.call("GET", "/api/edge/events", query={"hours": "168"}).body["items"]  # type: ignore[index]
    assert [e["id"] for e in week] == ["new", "old"]


@pytest.mark.parametrize(
    "query",
    [
        {"limit": "0"},
        {"limit": "500"},
        {"limit": "x"},
        {"offset": "-1"},
        {"hours": "0"},
        {"hours": "9999"},
        {"hours": "x"},
        {"decision": "maybe"},
    ],
)
def test_bad_event_queries_are_refused(world: World, query: dict[str, str]) -> None:
    assert world.call("GET", "/api/edge/events", query=query).status == 422


def test_the_picture_link_appears_only_once_the_picture_is_confirmed(world: World) -> None:
    token = _register(world)
    uri = _device_call(world, token, "POST", "/api/edge/events", _event()).body["event"][
        "image_uri"
    ]
    assert world.call("GET", "/api/edge/events").body["items"][0]["image_url"] is None  # type: ignore[index]
    world.store.write_bytes(uri, b"jpeg")
    _device_call(world, token, "POST", "/api/edge/events/evt-1/confirm")
    shown = world.call("GET", "/api/edge/events").body["items"][0]  # type: ignore[index]
    assert shown["image_url"] == "https://signed.example/" + uri.removeprefix("gs://")


# --- statistics: how the models perform at each gate ----------------------------------------


def test_statistics_show_each_gates_reads_holds_and_confidence(world: World) -> None:
    _fill(world)
    stats = world.call("GET", "/api/edge/stats").body
    assert stats["events"] == 5  # type: ignore[index]
    assert stats["by_decision"] == {"read": 3, "held": 1, "no_plate": 1}  # type: ignore[index]
    one, two = stats["devices"]  # type: ignore[index]
    assert (one["device_id"], one["events"], one["read"], one["held"]) == ("gate-01", 3, 2, 1)
    assert one["mean_ocr_confidence"] == pytest.approx((0.95 + 0.6 + 0.4) / 3)
    assert one["shaky_reads"] == 2  # 0.6 and 0.4 are under 0.8
    assert one["mean_latency_ms"] == pytest.approx(400)
    assert (two["no_plate"], two["read"], two["unsent_pictures"]) == (1, 1, 2)


def test_a_device_with_no_events_still_appears_with_empty_figures(world: World) -> None:
    _register(world)
    [row] = world.call("GET", "/api/edge/stats").body["devices"]  # type: ignore[index]
    assert (row["events"], row["mean_ocr_confidence"], row["mean_latency_ms"]) == (0, None, None)


# --- timings and the backend's verdict --------------------------------------------------------


def _timed(
    event_id: str, total: int, backend: int | None, status: str, **extra: int | None
) -> dict[str, Any]:
    timings = {
        "vehicle_ms": 100,
        "plate_ms": 60,
        "ocr_ms": 40,
        "backend_ms": backend,
        "total_ms": total,
    }
    timings.update(extra)
    verification: dict[str, Any] = {"status": status, "queried": "1871"}
    if status == "verified":
        verification.update(match_type="ALL_DIGITS", matched_value="1871", http_status=200)
    return _event(event_id, timings=timings, verification=verification)


def test_the_timings_and_the_backend_verdict_are_stored_and_shown(world: World) -> None:
    token = _register(world)
    sent = _timed("evt-t", 330, 130, "verified")
    assert _device_call(world, token, "POST", "/api/edge/events", sent).status == 201
    shown = world.call("GET", "/api/edge/events").body["items"][0]  # type: ignore[index]
    assert shown["timings"] == sent["timings"]
    assert shown["verification"]["match_type"] == "ALL_DIGITS"
    assert shown["verification"]["status"] == "verified"


def test_an_event_without_timings_or_a_verdict_still_shows_with_blanks(world: World) -> None:
    token = _register(world)
    _device_call(world, token, "POST", "/api/edge/events", _event())
    shown = world.call("GET", "/api/edge/events").body["items"][0]  # type: ignore[index]
    assert (shown["timings"], shown["verification"]) == (None, None)


@pytest.mark.parametrize(
    "changes",
    [
        {"timings": {"vehicle_ms": -4}},
        {"timings": {"total_ms": 99_999_999}},
        {"timings": {"surprise": 1}},
        {"verification": {"status": "maybe"}},
        {"verification": {"status": "verified", "http_status": 7}},
        {"verification": {"status": "error", "message": "x" * 500}},
    ],
)
def test_nonsense_timings_or_verdicts_are_refused(world: World, changes: dict[str, Any]) -> None:
    token = _register(world)
    assert _device_call(world, token, "POST", "/api/edge/events", _event(**changes)).status == 422
    assert world.events.list_since("2000-01-01T00:00:00Z") == []


def test_statistics_average_each_step_only_over_the_events_where_it_ran(world: World) -> None:
    token = _register(world)
    spec = [
        _timed("a", 300, 100, "verified"),
        _timed("b", 500, 300, "not_found"),
        _timed("c", 200, None, "skipped", ocr_ms=None),  # nothing read, no backend call
        _timed("d", 900, 700, "error"),
        _timed("e", 250, 50, "rejected"),
        _event("f"),  # an older device that reports no timings at all
    ]
    for event in spec:
        assert _device_call(world, token, "POST", "/api/edge/events", event).status == 201
    [row] = world.call("GET", "/api/edge/stats").body["devices"]  # type: ignore[index]
    assert row["events"] == 6
    assert row["mean_vehicle_ms"] == pytest.approx(100)
    assert row["mean_ocr_ms"] == pytest.approx(40)  # event c did not read, so it is not averaged
    assert row["mean_backend_ms"] == pytest.approx((100 + 300 + 700 + 50) / 4)
    assert row["mean_total_ms"] == pytest.approx((300 + 500 + 200 + 900 + 250) / 5)
    assert row["slowest_total_ms"] == 900
    assert (row["verified"], row["not_found"], row["backend_problems"]) == (1, 1, 2)


def test_a_device_that_has_reported_no_timings_shows_blanks_not_zeros(world: World) -> None:
    _register(world)
    [row] = world.call("GET", "/api/edge/stats").body["devices"]  # type: ignore[index]
    assert row["mean_total_ms"] is None
    assert row["slowest_total_ms"] is None
    assert (row["verified"], row["not_found"], row["backend_problems"]) == (0, 0, 0)
