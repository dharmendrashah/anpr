import io
from typing import Any

import pytest
from anpr_core.records import image_id_for
from hub_support import World, build_hub
from PIL import Image

BOXES = [
    {"class_id": 1, "box": {"cx": 0.5, "cy": 0.4, "w": 0.4, "h": 0.4}, "origin": "ai"},
    {"class_id": 0, "box": {"cx": 0.5, "cy": 0.55, "w": 0.1, "h": 0.04}, "origin": "ai"},
]
CONFIRMED = {
    "status": "verified",
    "queried": "1871",
    "match_type": "ALL_DIGITS",
    "matched_value": "1871",
}


@pytest.fixture
def world() -> World:
    return build_hub()


def _jpeg() -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", (640, 480), (10, 20, 30)).save(buffer, format="JPEG")
    return buffer.getvalue()


def _token(world: World) -> str:
    made = world.call("POST", "/api/edge/devices", {"id": "gate-01", "gate": "WB01 in"})
    body: Any = made.body
    return str(body["token"])


def _post(world: World, token: str, **changes: Any) -> str:
    event = {
        "id": "evt-1",
        "camera_id": "cam-1",
        "captured_at": "2026-12-04T19:59:30Z",
        "decision": "read",
        "digits": "1871",
        "ocr_confidence": 0.93,
        "detections": BOXES,
        "verification": CONFIRMED,
        **changes,
    }
    posted = world.call("POST", "/api/edge/events", event, token=token)
    assert posted.status == 201
    body: Any = posted.body
    return str(body["event"]["image_uri"])


def _arrive(world: World, token: str, uri: str) -> None:
    world.store.write_bytes(uri, _jpeg())
    assert world.call("POST", "/api/edge/events/evt-1/confirm", token=token).status == 200


def test_digits_the_backend_confirmed_are_kept_with_the_plate_box_when_the_picture_arrives(
    world: World,
) -> None:
    token = _token(world)
    uri = _post(world, token)
    _arrive(world, token, uri)
    record = world.records.get(image_id_for(uri))
    assert record is not None
    assert record.backend_digits == "1871"
    assert record.backend_plate is not None
    assert record.backend_plate.w == 0.1
    assert record.plate_text is None  # only a person types a label


def test_the_vehicle_front_around_the_plate_is_kept_too(world: World) -> None:
    token = _token(world)
    uri = _post(world, token)
    _arrive(world, token, uri)
    record = world.records.get(image_id_for(uri))
    assert record is not None
    assert record.backend_front is not None
    assert record.backend_front.w == 0.4


def test_a_front_that_does_not_hold_the_plate_is_not_kept(world: World) -> None:
    token = _token(world)
    far = {"class_id": 1, "box": {"cx": 0.1, "cy": 0.1, "w": 0.1, "h": 0.1}, "origin": "ai"}
    uri = _post(world, token, detections=[far, BOXES[1]])
    _arrive(world, token, uri)
    record = world.records.get(image_id_for(uri))
    assert record is not None
    assert record.backend_digits == "1871"
    assert record.backend_front is None


@pytest.mark.parametrize(
    "verification",
    [
        {**CONFIRMED, "match_type": "LAST_3_DIGITS", "matched_value": "871"},
        {**CONFIRMED, "matched_value": "1873"},
        {"status": "not_found", "queried": "1871"},
        None,
    ],
)
def test_a_partial_wrong_or_missing_confirmation_keeps_nothing(
    world: World, verification: dict[str, Any] | None
) -> None:
    token = _token(world)
    uri = _post(world, token, verification=verification)
    _arrive(world, token, uri)
    assert world.records.get(image_id_for(uri)) is None


def test_a_capture_without_a_plate_box_keeps_nothing(world: World) -> None:
    token = _token(world)
    uri = _post(world, token, detections=BOXES[:1])
    _arrive(world, token, uri)
    assert world.records.get(image_id_for(uri)) is None


def test_the_catch_up_call_keeps_confirmed_reads_whose_picture_came_earlier(
    world: World,
) -> None:
    token = _token(world)
    uri = _post(world, token)
    world.store.write_bytes(uri, _jpeg())
    event = world.events.get("evt-1")
    assert event is not None
    world.events.save(event.model_copy(update={"image_uploaded": True}))
    assert world.records.get(image_id_for(uri)) is None
    assert world.call("POST", "/api/edge/backend-reads").body == {"kept": 1}
    assert world.call("POST", "/api/edge/backend-reads").body == {"kept": 0}  # nothing twice
    record = world.records.get(image_id_for(uri))
    assert record is not None
    assert record.backend_digits == "1871"
