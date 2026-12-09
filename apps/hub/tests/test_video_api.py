import struct
from typing import Any

import pytest
from hub_support import VIDEO_ROOT, World, build_hub

CAMERA = "172.19.22.16"
FOLDER = f"wb02/{CAMERA}"
DAY = f"{VIDEO_ROOT}/{FOLDER}/2026-12-09/"
START = 1796840055  # 2026-12-09T18:14:15Z


def box(kind: bytes, body: bytes) -> bytes:
    return struct.pack(">I4s", 8 + len(body), kind) + body


def mp4(seconds: int) -> bytes:
    movie = box(b"mvhd", bytes(4) + bytes(8) + struct.pack(">II", 1000, seconds * 1000) + bytes(80))
    return box(b"ftyp", bytes(16)) + box(b"mdat", bytes(64)) + box(b"moov", movie)


def iso(epoch: int) -> str:
    import datetime as dt

    return dt.datetime.fromtimestamp(epoch, tz=dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


@pytest.fixture
def world() -> World:
    built = build_hub()
    made = built.call("POST", "/api/edge/devices", {"id": "gate-l", "gate": "WB02 left"})
    assert made.status == 201
    put = built.call("PUT", "/api/edge/devices/gate-l", {"video": {"left": {"folder": FOLDER}}})
    assert put.status == 200, put.body
    built.store.write_bytes(f"{DAY}{CAMERA}-{START}-000.mp4", mp4(400))
    built.store.write_bytes(f"{DAY}{CAMERA}-{START}-001.mp4", mp4(90))
    built.store.write_bytes(f"{DAY}{CAMERA}-{START + 600}-000.mp4", mp4(300))
    return built


def watch(world: World, at: str, **query: str) -> Any:
    got = world.call(
        "GET", "/api/edge/video", query={"device": "gate-l", "camera": "left", "at": at, **query}
    )
    assert got.status == 200, got.body
    return got.body


def test_the_files_around_a_moment_are_offered_with_links_and_a_start_inside_the_first(
    world: World,
) -> None:
    plan = watch(world, iso(START + 100))
    assert plan["found"] is True
    assert plan["seek_seconds"] == 90.0  # ten seconds of lead-in
    assert [f["start"] for f in plan["files"]] == [iso(START), iso(START + 400), iso(START + 600)]
    assert plan["files"][0]["end"] == plan["files"][1]["start"]
    assert plan["files"][0]["url"].startswith("https://signed.example/tmsvideo/")


def test_a_moment_in_a_later_part_starts_in_that_part(world: World) -> None:
    plan = watch(world, iso(START + 450))
    assert plan["files"][0]["start"] == iso(START + 400)
    assert plan["seek_seconds"] == 40.0


def test_the_lead_in_reaches_back_into_the_part_before(world: World) -> None:
    plan = watch(world, iso(START + 405))
    assert plan["files"][0]["start"] == iso(START)
    assert plan["seek_seconds"] == 395.0


def test_a_gap_between_recordings_says_there_is_no_video(world: World) -> None:
    plan = watch(world, iso(START + 495))
    assert plan["found"] is False
    assert plan["files"] == []
    assert "no video" in plan["reason"]


def test_the_nudge_moves_the_moment_and_is_reported_back(world: World) -> None:
    plan = watch(world, iso(START + 100), nudge="30")
    assert plan["nudge_seconds"] == 30
    assert plan["moment"] == iso(START + 130)
    assert plan["seek_seconds"] == 120.0


def test_the_saved_nudge_is_used_when_none_is_asked_for(world: World) -> None:
    saved = {"video": {"left": {"folder": FOLDER, "nudge_seconds": -20}}}
    assert world.call("PUT", "/api/edge/devices/gate-l", saved).status == 200
    assert watch(world, iso(START + 100))["moment"] == iso(START + 80)


def test_a_camera_with_no_folder_says_to_set_one(world: World) -> None:
    got = world.call(
        "GET",
        "/api/edge/video",
        query={"device": "gate-l", "camera": "right", "at": iso(START)},
    )
    body: Any = got.body
    assert body["found"] is False
    assert "Settings" in body["reason"]


def test_a_recording_on_the_next_utc_day_is_found(world: World) -> None:
    late = 1796860790  # 2026-12-10T00:00:00Z minus a few seconds
    world.store.write_bytes(f"{VIDEO_ROOT}/{FOLDER}/2026-12-09/{CAMERA}-{late}-000.mp4", mp4(600))
    world.store.write_bytes(
        f"{VIDEO_ROOT}/{FOLDER}/2026-12-10/{CAMERA}-{late + 600}-000.mp4", mp4(600)
    )
    plan = watch(world, iso(late + 700))
    assert plan["files"][0]["start"] == iso(late + 600)


def test_files_in_the_time_of_day_style_are_read_as_recorder_time(world: World) -> None:
    folder = "wb01/172.19.22.2"
    world.call("PUT", "/api/edge/devices/gate-l", {"video": {"left": {"folder": folder}}})
    day = f"{VIDEO_ROOT}/{folder}/2026-12-09/"
    world.store.write_bytes(f"{day}172.19.22.2-233001.mp4", b"not an index")
    world.store.write_bytes(f"{day}172.19.22.2-234000.mp4", b"not an index")
    plan = watch(world, "2026-12-09T18:05:00Z")
    assert plan["files"][0]["start"] == "2026-12-09T18:00:01Z"
    assert plan["files"][0]["end"] == "2026-12-09T18:10:00Z"


@pytest.mark.parametrize(
    "query",
    [
        {"device": "nobody", "camera": "left", "at": "2026-12-09T18:00:00Z"},
        {"device": "gate-l", "camera": "left"},
        {"device": "gate-l", "camera": "left", "at": "yesterday"},
        {"device": "gate-l", "camera": "left", "at": "2026-12-09T18:00:00Z", "nudge": "x"},
        {"device": "gate-l", "camera": "left", "at": "2026-12-09T18:00:00Z", "nudge": "99999"},
    ],
)
def test_a_bad_video_request_is_refused(world: World, query: dict[str, str]) -> None:
    assert world.call("GET", "/api/edge/video", query=query).status in (404, 422)


def test_only_the_dashboard_may_watch(world: World) -> None:
    query = {"device": "gate-l", "camera": "left", "at": iso(START)}
    for token in (None, "wrong"):
        assert world.call("GET", "/api/edge/video", query=query, token=token).status == 401


@pytest.mark.parametrize(
    "folder", ["../x", "a/../b", "/abs", "a//b", "a b", "", "a/b/c/d/e", ".hidden"]
)
def test_a_video_folder_cannot_escape_the_recordings(world: World, folder: str) -> None:
    body = {"video": {"left": {"folder": folder}}}
    assert world.call("PUT", "/api/edge/devices/gate-l", body).status == 422


def test_the_gate_lists_where_its_cameras_keep_their_video(world: World) -> None:
    listed: Any = world.call("GET", "/api/edge/devices").body
    gate = next(d for d in listed["items"] if d["id"] == "gate-l")
    assert gate["video"] == {"left": {"folder": FOLDER, "nudge_seconds": 0}}


def test_a_folder_pasted_with_the_bucket_path_still_finds_the_files(world: World) -> None:
    pasted = {"video": {"left": {"folder": f"recordings/sohar/{FOLDER}"}}}
    assert world.call("PUT", "/api/edge/devices/gate-l", pasted).status == 200
    assert watch(world, iso(START + 100))["found"] is True


def test_a_bucket_that_refuses_the_hub_is_explained_not_a_server_error(world: World) -> None:
    class Refused(Exception):
        code = 403

    def refuse(prefix: str) -> list[str]:
        raise Refused("no access")

    world.store.list_uris = refuse  # type: ignore[method-assign]
    plan: Any = watch(world, iso(START + 100))
    assert plan["found"] is False
    assert "not allowed to read" in plan["reason"]
