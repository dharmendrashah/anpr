"""An exam picture's labels are fixed: no review route may change it (409), and bulk skips it."""

from typing import Any

import pytest
from anpr_core.records import ImageRecord, image_id_for
from hub_support import World, build_hub
from test_capture_tools import _bulk, _gate, _send

TRUCK = {"class_id": 1, "box": {"cx": 0.5, "cy": 0.4, "w": 0.4, "h": 0.4}}


@pytest.fixture
def world() -> World:
    """Two checked captures, `a` (plate 1871) and `b` (plate 56880), each with its image."""
    world = build_hub()
    token = _gate(world, "gate-r")
    _send(world, token, "a", digits="1871", at="2026-12-04T19:50:00Z")
    _send(world, token, "b", digits="56880", at="2026-12-04T19:51:00Z")
    assert _bulk(world, ["a", "b"]).body["done"] == 2
    return world


def _image_of(world: World, event_id: str) -> ImageRecord:
    event = world.events.get(event_id)
    assert event is not None
    assert event.image_uri is not None
    record = world.records.get(image_id_for(event.image_uri))
    assert record is not None
    return record


def _lock(world: World, event_id: str) -> ImageRecord:
    record = _image_of(world, event_id)
    record.exam = True
    world.records.save(record)
    return record


def _event_plate(world: World, event_id: str) -> str | None:
    event = world.events.get(event_id)
    assert event is not None
    assert event.review is not None
    return event.review.plate


def test_a_gate_check_of_an_exam_picture_is_refused_and_changes_nothing(world: World) -> None:
    before = _lock(world, "a").model_dump()
    body = {"annotations": [TRUCK], "plate_text": "9999"}
    response = world.call("PUT", "/api/edge/events/a/review", body)
    assert response.status == 409
    assert "exam" in str(response.body)
    assert _image_of(world, "a").model_dump() == before
    assert _event_plate(world, "a") == "1871"


def test_undo_of_an_exam_picture_is_refused_and_the_capture_keeps_its_check(world: World) -> None:
    before = _lock(world, "a").model_dump()
    assert world.call("DELETE", "/api/edge/events/a/review").status == 409
    assert _image_of(world, "a").model_dump() == before
    assert _event_plate(world, "a") == "1871"


@pytest.mark.parametrize(
    ("method", "suffix", "body"),
    [
        ("PUT", "review", {"annotations": [TRUCK], "plate_text": "9999"}),
        ("PUT", "review", {"annotations": [], "unusable": True}),
        ("PUT", "reopen", None),
    ],
    ids=["accept", "reject", "send-back"],
)
def test_the_image_routes_refuse_an_exam_picture_and_change_nothing(
    world: World, method: str, suffix: str, body: dict[str, Any] | None
) -> None:
    locked = _lock(world, "a")
    before = locked.model_dump()
    response = world.call(method, f"/api/images/{locked.id}/{suffix}", body)
    assert response.status == 409
    assert _image_of(world, "a").model_dump() == before


def test_bulk_skips_an_exam_picture_with_the_reason_and_does_the_other(world: World) -> None:
    _lock(world, "a")
    result = _bulk(world, ["a", "b"]).body
    assert result["done"] == 1
    assert [s["id"] for s in result["skipped"]] == ["a"]
    assert "exam" in result["skipped"][0]["reason"]
    assert _image_of(world, "a").plate_text == "1871"


def test_taking_a_picture_out_of_the_exam_is_still_possible_and_unlocks_it(world: World) -> None:
    locked = _lock(world, "a")
    freed = world.call("PUT", f"/api/images/{locked.id}/exam", {"exam": False})
    assert freed.status == 200
    body = {"annotations": [TRUCK], "plate_text": "9999"}
    assert world.call("PUT", "/api/edge/events/a/review", body).status == 200
    assert _image_of(world, "a").plate_text == "9999"


def test_a_picture_that_is_not_in_the_exam_is_unaffected(world: World) -> None:
    body = {"annotations": [TRUCK], "plate_text": "9999"}
    assert world.call("PUT", "/api/edge/events/a/review", body).status == 200
    assert world.call("DELETE", "/api/edge/events/a/review").status == 200
