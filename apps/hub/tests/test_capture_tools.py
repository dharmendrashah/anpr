import io
from typing import Any

import pytest
from anpr_core.jobs import JobKind, JobRecord, JobStatus
from anpr_core.records import NotFrontKind
from hub_support import World, build_hub
from PIL import Image

TRUCK, PLATE = 1, 0
BOXES = [
    {"class_id": TRUCK, "box": {"cx": 0.5, "cy": 0.4, "w": 0.4, "h": 0.4}, "confidence": 0.9},
    {"class_id": PLATE, "box": {"cx": 0.5, "cy": 0.55, "w": 0.1, "h": 0.04}, "confidence": 0.9},
]


def call(world: World, *args: Any, **kwargs: Any) -> Any:
    return world.call(*args, **kwargs)


@pytest.fixture
def world() -> World:
    return build_hub()


def _gate(world: World, device_id: str, gate: str = "WB01") -> str:
    made = call(world, "POST", "/api/edge/devices", {"id": device_id, "gate": gate})
    return str(made.body["token"])


def _jpeg() -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", (64, 48)).save(buffer, format="JPEG")
    return buffer.getvalue()


def _send(
    world: World,
    token: str,
    event_id: str,
    *,
    camera: str = "left",
    at: str = "2026-12-04T19:59:30Z",
    digits: str | None = "56880",
    detections: list[dict[str, Any]] | None = None,
    release: str = "1.2.0",
    picture: bool = True,
    **more: Any,
) -> None:
    event = {
        "id": event_id,
        "camera_id": camera,
        "captured_at": at,
        "decision": "read",
        "digits": digits,
        "ocr_confidence": 0.9,
        "vehicle_area": 0.3,
        "detections": BOXES if detections is None else detections,
        "release_version": release,
        **more,
    }
    posted = call(world, "POST", "/api/edge/events", event, token=token)
    assert posted.status == 201, posted.body
    if picture:
        world.store.write_bytes(str(posted.body["event"]["image_uri"]), _jpeg())
        assert (
            call(world, "POST", f"/api/edge/events/{event_id}/confirm", token=token).status == 200
        )


SAME = [{"class_id": b["class_id"], "box": b["box"]} for b in BOXES]


def _events(world: World, **query: str) -> Any:
    return call(world, "GET", "/api/edge/events", query={"view": "all", **query}).body


# --- the same truck seen by both cameras of a gate ---


def test_the_second_camera_of_a_gate_reporting_the_same_truck_is_marked_as_its_twin(
    world: World,
) -> None:
    right, left = _gate(world, "gate-r"), _gate(world, "gate-l")
    _send(world, right, "first", camera="right", at="2026-12-04T19:59:30Z")
    _send(world, left, "second", camera="left", at="2026-12-04T19:59:50Z")
    by_id = {e["id"]: e for e in _events(world)["items"]}
    assert by_id["second"]["twin_of"] == "first"
    assert by_id["first"]["twin_of"] is None


def test_hiding_twins_keeps_only_the_first_capture_and_counts_without_the_rest(
    world: World,
) -> None:
    right, left = _gate(world, "gate-r"), _gate(world, "gate-l")
    _send(world, right, "first", camera="right")
    _send(world, left, "second", camera="left", at="2026-12-04T19:59:40Z")
    page = _events(world, dedupe="1")
    assert [e["id"] for e in page["items"]] == ["first"]
    assert page["counts"]["all"] == 1


@pytest.mark.parametrize(
    "later",
    [
        {"at": "2026-12-04T20:05:30Z"},  # minutes later: another visit
        {"digits": "56881"},  # another plate
        {"digits": None},  # nothing read, nothing to match on
    ],
)
def test_captures_that_are_not_the_same_truck_are_not_twins(
    world: World, later: dict[str, Any]
) -> None:
    right, left = _gate(world, "gate-r"), _gate(world, "gate-l")
    _send(world, right, "first", camera="right")
    _send(world, left, "second", camera="left", **{"at": "2026-12-04T19:59:40Z", **later})
    assert all(e["twin_of"] is None for e in _events(world)["items"])


def test_the_same_camera_seeing_the_same_plate_twice_is_not_a_twin(world: World) -> None:
    token = _gate(world, "gate-r")
    _send(world, token, "first", camera="right")
    _send(world, token, "second", camera="right", at="2026-12-04T19:59:40Z")
    assert all(e["twin_of"] is None for e in _events(world)["items"])


def test_another_gate_with_the_same_plate_is_not_a_twin(world: World) -> None:
    _send(world, _gate(world, "gate-a", "WB01"), "first")
    _send(world, _gate(world, "gate-b", "WB02"), "second", at="2026-12-04T19:59:40Z")
    assert all(e["twin_of"] is None for e in _events(world)["items"])


# --- saying many are right at once ---


def _bulk(world: World, ids: list[str], action: str = "right") -> Any:
    return call(world, "POST", "/api/edge/review-bulk", {"ids": ids, "action": action})


def test_confirming_many_reads_checks_each_and_adds_their_pictures_to_training(
    world: World,
) -> None:
    token = _gate(world, "gate-r")
    _send(world, token, "a", digits="1871", at="2026-12-04T19:50:00Z")
    _send(world, token, "b", digits="56880", at="2026-12-04T19:51:00Z")
    result = _bulk(world, ["a", "b"])
    assert (result.status, result.body) == (200, {"done": 2, "skipped": []})
    assert sorted(str(r.plate_text) for r in world.records.list()) == ["1871", "56880"]
    page = _events(world, view="checked")
    assert {e["review"]["outcome"] for e in page["items"]} == {"right"}


def test_a_capture_that_cannot_be_confirmed_is_skipped_with_the_reason_and_the_rest_go_ahead(
    world: World,
) -> None:
    token = _gate(world, "gate-r")
    _send(world, token, "ok", at="2026-12-04T19:50:00Z")
    _send(world, token, "nodigits", digits=None, at="2026-12-04T19:51:00Z")
    _send(world, token, "nofront", detections=BOXES[1:], at="2026-12-04T19:52:00Z")
    _send(world, token, "nopicture", picture=False, at="2026-12-04T19:53:00Z")
    result = _bulk(world, ["ok", "nodigits", "nofront", "nopicture", "ghost"]).body
    assert result["done"] == 1
    reasons = {s["id"]: s["reason"] for s in result["skipped"]}
    assert set(reasons) == {"nodigits", "nofront", "nopicture", "ghost"}
    assert "no digits" in reasons["nodigits"]
    assert "one vehicle front" in reasons["nofront"]
    assert "not arrived" in reasons["nopicture"]
    assert reasons["ghost"] == "unknown capture"
    assert len(world.records.list()) == 1


def test_many_rears_can_be_marked_not_a_front_at_once(world: World) -> None:
    token = _gate(world, "gate-r")
    _send(world, token, "a", digits=None, detections=[])
    _send(world, token, "b", at="2026-12-04T19:51:00Z")
    assert _bulk(world, ["a", "b"], "not_front").body["done"] == 2
    assert all(r.background for r in world.records.list())


def test_the_same_id_twice_in_one_request_is_handled_once(world: World) -> None:
    _send(world, _gate(world, "gate-r"), "a")
    assert _bulk(world, ["a", "a"]).body == {"done": 1, "skipped": []}


@pytest.mark.parametrize(
    "body",
    [
        {"ids": [], "action": "right"},
        {"ids": ["a"], "action": "delete"},
        {"ids": ["a"]},
        {"ids": [f"e{i}" for i in range(101)], "action": "right"},
        {"ids": ["a"], "action": "right", "x": 1},
    ],
)
def test_a_bad_bulk_request_is_refused(world: World, body: dict[str, Any]) -> None:
    assert call(world, "POST", "/api/edge/review-bulk", body).status == 422


def test_only_the_dashboard_may_check_in_bulk(world: World) -> None:
    token = _gate(world, "gate-r")
    for bad in (None, "wrong", token):
        assert (
            call(
                world, "POST", "/api/edge/review-bulk", {"ids": ["a"], "action": "right"}, token=bad
            ).status
            == 401
        )


# --- what has been added for training ---


def _tally(world: World) -> Any:
    body = dict(call(world, "GET", "/api/edge/training-tally").body)
    for pool in ("front_negatives", "front_negatives_needed", "exam_images"):
        body.pop(pool)  # the pool counts are tested below
    body.pop("corrected")
    body.pop("checked_read")  # tested in their own test
    body.pop("auto_train_min")  # tested with the automatic start
    return body


def test_the_tally_counts_checks_added_today_and_those_waiting_for_the_next_run(
    world: World,
) -> None:
    assert _tally(world) == {"added_today": 0, "waiting": 0}
    token = _gate(world, "gate-r")
    _send(world, token, "a")
    _send(world, token, "b", at="2026-12-04T19:51:00Z")
    _bulk(world, ["a", "b"])
    assert _tally(world) == {"added_today": 2, "waiting": 2}


def test_the_tally_counts_checked_reads_and_those_that_were_wrong_or_not_a_front(
    world: World,
) -> None:
    token = _gate(world, "gate-r")
    for n, event_id in enumerate(("a", "b", "c")):
        _send(world, token, event_id, at=f"2026-12-04T19:5{n}:00Z", digits=f"1{n}")
    _bulk(world, ["a"])
    call(world, "PUT", "/api/edge/events/b/review", {"front": False})
    call(world, "PUT", "/api/edge/events/c/review", {"annotations": SAME, "plate_unreadable": True})
    tally = call(world, "GET", "/api/edge/training-tally").body
    assert (tally["checked_read"], tally["corrected"]) == (2, 1)


def _run(job_id: str, *, started: str | None, status: JobStatus = JobStatus.RUNNING) -> JobRecord:
    return JobRecord(
        id=job_id,
        kind=JobKind.TRAIN,
        status=status,
        created_at="2026-12-04T19:00:00Z",
        started_at=started,
    )


@pytest.mark.parametrize("status", [JobStatus.QUEUED, JobStatus.FAILED])
def test_a_queued_or_failed_run_trained_on_nothing_and_does_not_empty_the_waiting_count(
    world: World, status: JobStatus
) -> None:
    token = _gate(world, "gate-r")
    _send(world, token, "a")
    _bulk(world, ["a"])
    world.jobs.save(_run("j1", started="2026-12-04T20:00:01Z", status=status))
    assert _tally(world)["waiting"] == 1


def test_the_waiting_count_starts_at_the_runs_start_not_its_creation(world: World) -> None:
    token = _gate(world, "gate-r")
    _send(world, token, "a")
    world.now = "2026-12-04T19:30:00Z"
    _bulk(world, ["a"])
    world.jobs.save(
        _run("j1", started="2026-12-04T19:45:00Z")
    )  # created at 19:00, before the check
    assert _tally(world)["waiting"] == 0


def test_a_training_run_starting_empties_the_waiting_count_but_not_todays_count(
    world: World,
) -> None:
    token = _gate(world, "gate-r")
    _send(world, token, "a")
    _bulk(world, ["a"])
    world.jobs.save(_run("j1", started="2026-12-04T20:00:01Z"))
    assert _tally(world) == {"added_today": 1, "waiting": 0}
    _send(world, token, "b", at="2026-12-04T19:51:00Z")
    world.now = "2026-12-04T20:30:00Z"
    _bulk(world, ["b"])
    assert _tally(world) == {"added_today": 2, "waiting": 1}


def test_runs_that_are_not_training_do_not_empty_the_waiting_count(world: World) -> None:
    token = _gate(world, "gate-r")
    _send(world, token, "a")
    _bulk(world, ["a"])
    world.jobs.save(JobRecord(id="j1", kind=JobKind.INGEST, created_at="2026-12-04T20:00:01Z"))
    assert _tally(world)["waiting"] == 1


# --- how right each gate and release is ---


def test_stats_say_how_many_checked_captures_the_device_had_right_per_gate_and_release(
    world: World,
) -> None:
    token = _gate(world, "gate-r")
    _send(world, token, "a", release="1.2.0")
    _send(world, token, "b", release="1.2.0", at="2026-12-04T19:51:00Z")
    _send(world, token, "c", release="1.1.0", at="2026-12-04T19:52:00Z")
    _bulk(world, ["a"])
    call(world, "PUT", "/api/edge/events/b/review", {"front": False})
    stats = call(world, "GET", "/api/edge/stats").body
    gate = stats["devices"][0]
    assert (gate["checked"], gate["right"]) == (2, 1)
    assert stats["releases"] == [
        {
            "release_version": "1.2.0",
            "events": 2,
            "checked": 2,
            "right": 1,
            "corrected": 0,
            "not_front": 1,
            "unreadable": 0,
            "by_device": [{"device_id": "gate-r", "events": 2, "checked": 2, "right": 1}],
        },
        {
            "release_version": "1.1.0",
            "events": 1,
            "checked": 0,
            "right": 0,
            "corrected": 0,
            "not_front": 0,
            "unreadable": 0,
            "by_device": [{"device_id": "gate-r", "events": 1, "checked": 0, "right": 0}],
        },
    ]


def test_a_release_split_by_gate_counts_wrong_and_unreadable_checks(world: World) -> None:
    right, left = _gate(world, "gate-r"), _gate(world, "gate-l", "WB02")
    _send(world, right, "a", release="1.3.0", digits="1")
    _send(world, left, "b", release="1.3.0", digits="2", at="2026-12-04T19:51:00Z")
    _send(world, left, "c", release="1.3.0", digits="3", at="2026-12-04T19:52:00Z")
    _bulk(world, ["a"])
    call(world, "PUT", "/api/edge/events/b/review", {"annotations": SAME, "plate_unreadable": True})
    call(world, "PUT", "/api/edge/events/c/review", {"annotations": SAME, "plate_text": "99"})
    row = call(world, "GET", "/api/edge/stats").body["releases"][0]
    assert (row["right"], row["corrected"], row["unreadable"]) == (1, 1, 1)
    assert row["by_device"] == [
        {"device_id": "gate-l", "events": 2, "checked": 2, "right": 0},
        {"device_id": "gate-r", "events": 1, "checked": 1, "right": 1},
    ]


def test_stats_group_events_by_camera_version_with_the_median_plate_width(world: World) -> None:
    token = _gate(world, "gate-v")
    _send(world, token, "a", settings_version=0, plate_width_px=80, at="2026-12-04T19:50:00Z")
    _send(world, token, "b", settings_version=1, plate_width_px=120, at="2026-12-04T19:51:00Z")
    _send(world, token, "c", settings_version=1, plate_width_px=140, at="2026-12-04T19:52:00Z")
    _send(world, token, "d", at="2026-12-04T19:53:00Z")
    _bulk(world, ["b"])
    gate = call(world, "GET", "/api/edge/stats").body["devices"][0]
    rows = [
        (r["settings_version"], r["events"], r["median_plate_width_px"], r["checked"], r["right"])
        for r in gate["by_version"]
    ]
    assert rows == [(None, 1, None, 0, 0), (0, 1, 80, 0, 0), (1, 2, 140, 1, 1)]
    assert gate["median_plate_width_px"] == 120


def test_many_rears_can_carry_what_they_show_and_it_reaches_the_training_record(
    world: World,
) -> None:
    token = _gate(world, "gate-r")
    _send(world, token, "a", at="2026-12-04T19:50:00Z")
    body = {"ids": ["a"], "action": "not_front", "not_front_kind": "rear"}
    assert call(world, "POST", "/api/edge/review-bulk", body).body["done"] == 1
    assert [r.not_front_kind for r in world.records.list()] == [NotFrontKind.REAR]


def test_a_kind_with_the_right_action_is_refused(world: World) -> None:
    token = _gate(world, "gate-r")
    _send(world, token, "a")
    body = {"ids": ["a"], "action": "right", "not_front_kind": "rear"}
    assert call(world, "POST", "/api/edge/review-bulk", body).status == 422


def test_the_tally_says_how_many_not_front_pictures_are_ready_and_how_many_are_needed(
    world: World,
) -> None:
    token = _gate(world, "gate-r")
    for n in range(3):
        _send(world, token, f"r{n}", at=f"2026-12-04T19:5{n}:00Z", digits=None, detections=[])
    _bulk(world, ["r0", "r1", "r2"], "not_front")
    body = call(world, "GET", "/api/edge/training-tally").body
    assert (body["front_negatives"], body["front_negatives_needed"]) == (3, 75)
    assert body["exam_images"] == 0
