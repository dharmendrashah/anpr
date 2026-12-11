import io
from typing import Any

import pytest
from anpr_core.edge import CaptureOutcome, EdgeEvent
from anpr_core.records import ImageRecord, NotFrontKind, ReviewStatus, image_id_for
from hub_support import World, build_hub
from PIL import Image

TRUCK, PLATE = 1, 0
DEVICE_BOXES = [
    {
        "class_id": TRUCK,
        "box": {"cx": 0.5, "cy": 0.4, "w": 0.4, "h": 0.4},
        "confidence": 0.95,
        "origin": "ai",
    },
    {
        "class_id": PLATE,
        "box": {"cx": 0.5, "cy": 0.55, "w": 0.1, "h": 0.04},
        "confidence": 0.9,
        "origin": "ai",
    },
]
SAME = [{"class_id": b["class_id"], "box": b["box"]} for b in DEVICE_BOXES]


NO_AUDIT = {"audit": 0, "audit_checked": 0, "audit_wrong": 0}  # these events have no stored picture


def call(world: World, *args: Any, **kwargs: Any) -> Any:
    return world.call(*args, **kwargs)


@pytest.fixture
def world() -> World:
    return build_hub()


def _jpeg(width: int = 640, height: int = 480) -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", (width, height), (10, 20, 30)).save(buffer, format="JPEG")
    return buffer.getvalue()


def _capture(
    world: World, event_id: str = "evt-1", *, uploaded: bool = True, **changes: Any
) -> str:
    """A capture whose picture arrived (or not). Returns the id of the training image it becomes."""
    token = str(
        call(world, "POST", "/api/edge/devices", {"id": "gate-01", "gate": "WB01 in"}).body["token"]
    )
    event = {
        "id": event_id,
        "camera_id": "cam-1",
        "captured_at": "2026-12-04T19:59:30Z",
        "decision": "held",
        "digits": "56880",
        "ocr_confidence": 0.43,
        "vehicle_area": 0.3,
        "detections": DEVICE_BOXES,
        **changes,
    }
    posted = call(world, "POST", "/api/edge/events", event, token=token)
    assert posted.status == 201
    uri = str(posted.body["event"]["image_uri"])
    if uploaded:
        world.store.write_bytes(uri, _jpeg())
        assert (
            call(world, "POST", f"/api/edge/events/{event_id}/confirm", token=token).status == 200
        )
    return image_id_for(uri)


def _review(world: World, event_id: str = "evt-1", **body: Any) -> Any:
    return call(world, "PUT", f"/api/edge/events/{event_id}/review", {"annotations": SAME, **body})


def _stored(world: World, event_id: str = "evt-1") -> EdgeEvent:
    event = world.events.get(event_id)
    assert event is not None
    return event


def _image(world: World, image_id: str) -> ImageRecord:
    record = world.records.get(image_id)
    assert record is not None
    return record


# --- confirming and correcting ---


def test_confirming_the_device_read_marks_it_right_and_adds_a_training_image(world: World) -> None:
    image_id = _capture(world)
    response = _review(world, plate_text="56880")
    assert response.status == 200
    review = response.body["review"]
    assert (review["outcome"], review["plate"], review["image_id"]) == ("right", "56880", image_id)
    record = _image(world, image_id)
    assert record.status is ReviewStatus.REVIEWED
    assert record.plate_text == "56880"
    assert [(a.class_id, a.origin) for a in record.annotations] == [
        (TRUCK, "human"),
        (PLATE, "human"),
    ]
    assert (record.width, record.height) == (640, 480)
    assert (record.device, record.group) == ("gate-01", "gate-01/20261204/56880")
    assert record.golden is False


def test_adding_the_letters_the_device_does_not_read_is_not_a_correction(world: World) -> None:
    _capture(world, digits="1871")
    assert _review(world, plate_text="1871 wa").body["review"]["outcome"] == "right"


def test_a_different_plate_is_a_correction_and_the_typed_text_is_what_trains(world: World) -> None:
    image_id = _capture(world)
    response = _review(world, plate_text="56300")
    assert response.body["review"]["outcome"] == "corrected"
    assert _image(world, image_id).plate_text == "56300"


def test_moving_a_box_is_a_correction_even_when_the_plate_was_right(world: World) -> None:
    image_id = _capture(world)
    moved = [SAME[0], {"class_id": PLATE, "box": {"cx": 0.6, "cy": 0.55, "w": 0.1, "h": 0.04}}]
    response = call(
        world, "PUT", "/api/edge/events/evt-1/review", {"annotations": moved, "plate_text": "56880"}
    )
    assert response.body["review"]["outcome"] == "corrected"
    assert _image(world, image_id).annotations[1].box.cx == 0.6


def test_a_tiny_nudge_of_a_box_is_not_counted_as_moving_it(world: World) -> None:
    _capture(world)
    nudged = [SAME[0], {"class_id": PLATE, "box": {"cx": 0.505, "cy": 0.55, "w": 0.1, "h": 0.04}}]
    response = call(
        world,
        "PUT",
        "/api/edge/events/evt-1/review",
        {"annotations": nudged, "plate_text": "56880"},
    )
    assert response.body["review"]["outcome"] == "right"


def test_a_plate_that_cannot_be_read_is_recorded_without_text(world: World) -> None:
    image_id = _capture(world)
    response = _review(world, plate_unreadable=True)
    assert response.body["review"] == {
        "outcome": "unreadable",
        "checked_at": "2026-12-04T20:00:00Z",
        "plate": None,
        "near_enough": None,
        "not_front_kind": None,
        "image_id": image_id,
        "via": "gate",
    }
    record = _image(world, image_id)
    assert (record.plate_text, record.plate_unreadable) == (None, True)


def test_a_capture_the_device_found_no_plate_on_can_get_one_drawn_by_a_person(world: World) -> None:
    image_id = _capture(
        world, decision="no_plate", digits=None, ocr_confidence=None, detections=DEVICE_BOXES[:1]
    )
    response = _review(world, plate_text="1871")
    assert response.body["review"]["outcome"] == "corrected"
    assert [a.class_id for a in _image(world, image_id).annotations] == [TRUCK, PLATE]


# --- not a front: a lesson in what to ignore ---


def test_the_rear_of_a_truck_becomes_a_background_example_with_no_boxes(world: World) -> None:
    image_id = _capture(world)
    response = call(world, "PUT", "/api/edge/events/evt-1/review", {"front": False})
    assert response.body["review"]["outcome"] == "not_front"
    record = _image(world, image_id)
    assert record.background is True
    assert (record.status, record.annotations, record.plate_text) == (
        ReviewStatus.REVIEWED,
        [],
        None,
    )
    assert record.training_labels() == []  # trusted, and empty: nothing to find in this picture


def test_a_rear_box_on_the_front_is_refused_and_the_capture_stays_unchecked(
    world: World,
) -> None:
    _capture(world)
    on_front = {"class_id": 2, "box": DEVICE_BOXES[0]["box"]}
    response = _review(world, annotations=[*SAME, on_front], plate_text="56880")
    assert response.status == 422
    assert "one or the other" in response.body["error"]
    assert _stored(world).review is None


def test_a_not_front_that_comes_with_a_front_box_or_a_plate_is_refused_and_writes_nothing(
    world: World,
) -> None:
    image_id = _capture(world)
    for body in ({"front": False, "annotations": SAME}, {"front": False, "plate_text": "1871"}):
        assert call(world, "PUT", "/api/edge/events/evt-1/review", body).status == 422
    assert world.records.get(image_id) is None
    assert _stored(world).review is None


def test_a_background_example_is_not_listed_as_a_plate_waiting_to_be_typed(world: World) -> None:
    _capture(world)
    call(world, "PUT", "/api/edge/events/evt-1/review", {"front": False})
    queue = call(world, "GET", "/api/images", query={"status": "needs_plate"}).body
    assert queue["items"] == []


def test_changing_a_background_example_into_a_real_front_clears_the_flag(world: World) -> None:
    image_id = _capture(world)
    call(world, "PUT", "/api/edge/events/evt-1/review", {"front": False})
    _review(world, plate_text="56880")
    record = _image(world, image_id)
    assert (record.background, len(record.annotations)) == (False, 2)


# --- looking at the same capture again, and taking a decision back ---


def test_checking_a_capture_again_replaces_the_decision_and_makes_no_second_image(
    world: World,
) -> None:
    image_id = _capture(world)
    _review(world, plate_text="56880")
    _review(world, plate_text="56300")
    assert _image(world, image_id).plate_text == "56300"
    assert len(world.records.list()) == 1
    review = _stored(world).review
    assert review is not None
    assert review.outcome is CaptureOutcome.CORRECTED


def test_the_image_the_import_already_made_is_reused_not_duplicated(world: World) -> None:
    image_id = _capture(world)
    uri = _stored(world).image_uri
    world.records.save(
        ImageRecord(
            id=image_id,
            uri=str(uri),
            width=640,
            height=480,
            device="gate-01",
            group="gate-01/20261204/56880",
            status=ReviewStatus.PROPOSED,
            proposals=[],
        )
    )
    _review(world, plate_text="56880")
    assert len(world.records.list()) == 1
    assert _image(world, image_id).status is ReviewStatus.REVIEWED


def test_a_golden_image_stays_golden_when_its_plate_is_corrected(world: World) -> None:
    image_id = _capture(world)
    _review(world, plate_text="56880")
    record = _image(world, image_id)
    record.golden = True
    world.records.save(record)
    _review(world, plate_text="56300")
    assert _image(world, image_id).golden is True


def test_a_background_example_is_taken_out_of_the_golden_set(world: World) -> None:
    image_id = _capture(world)
    _review(world, plate_text="56880")
    record = _image(world, image_id)
    record.golden = True
    world.records.save(record)
    call(world, "PUT", "/api/edge/events/evt-1/review", {"front": False})
    assert _image(world, image_id).golden is False


def test_undoing_a_decision_returns_the_capture_to_the_queue_and_the_image_to_unreviewed(
    world: World,
) -> None:
    image_id = _capture(world)
    _review(world, plate_text="56300")
    undone = call(world, "DELETE", "/api/edge/events/evt-1/review")
    assert undone.status == 200
    assert undone.body["review"] is None
    record = _image(world, image_id)
    assert (record.status, record.annotations, record.plate_text) == (ReviewStatus.NEW, [], None)
    assert record.training_labels() is None  # no longer trusted for training
    assert "held" in undone.body["reasons"]  # it needs a look again


def test_undoing_a_background_example_clears_its_flag(world: World) -> None:
    image_id = _capture(world)
    call(world, "PUT", "/api/edge/events/evt-1/review", {"front": False})
    call(world, "DELETE", "/api/edge/events/evt-1/review")
    assert _image(world, image_id).background is False


def test_undoing_a_capture_nobody_checked_changes_nothing(world: World) -> None:
    _capture(world)
    assert call(world, "DELETE", "/api/edge/events/evt-1/review").status == 200
    assert world.records.list() == []


# --- what the list shows afterwards ---


def test_a_checked_capture_leaves_the_queue_and_is_counted(world: World) -> None:
    _capture(world)
    before = call(world, "GET", "/api/edge/events", query={"view": "needs-look"}).body["total"]
    _review(world, plate_text="56300")
    after = call(world, "GET", "/api/edge/events", query={"view": "needs-look"}).body
    assert (before, after["total"]) == (1, 0)
    assert after["counts"] == {"all": 1, "needs_look": 0, "checked": 1, "wrong": 1, **NO_AUDIT}
    assert call(world, "GET", "/api/edge/events", query={"view": "wrong"}).body["total"] == 1


# --- refusals ---


@pytest.mark.parametrize(
    "body",
    [
        {"annotations": []},  # no vehicle front
        {"annotations": [SAME[1]], "plate_text": "1871"},  # a plate but no front
        {
            "annotations": [SAME[0], SAME[0]],
            "plate_text": "1871",
        },  # two fronts: only the nearest counts
        {"annotations": SAME},  # no plate text and not marked unreadable
        {"annotations": SAME, "plate_text": "1871", "plate_unreadable": True},
        {"annotations": SAME, "plate_text": "ABC"},  # not digits then letters
        {"annotations": SAME, "plate_text": ""},
        {"annotations": [{"class_id": 7, "box": SAME[0]["box"]}], "plate_text": "1"},
        {
            "annotations": [
                {"class_id": TRUCK, "box": {"cx": 0.99, "cy": 0.5, "w": 0.5, "h": 0.5}}
            ],
            "plate_text": "1",
        },
        {"annotations": SAME, "plate_text": "1871", "surprise": 1},
    ],
)
def test_a_decision_that_could_not_be_trained_on_is_refused_and_changes_nothing(
    world: World, body: dict[str, Any]
) -> None:
    _capture(world)
    assert call(world, "PUT", "/api/edge/events/evt-1/review", body).status == 422
    assert world.records.list() == []
    assert _stored(world).review is None


def test_a_capture_whose_picture_has_not_arrived_cannot_be_checked(world: World) -> None:
    _capture(world, uploaded=False)
    refused = _review(world, plate_text="56880")
    assert refused.status == 409
    assert "picture has not arrived" in refused.body["error"]


def test_a_picture_that_is_not_a_jpeg_cannot_become_a_training_image(world: World) -> None:
    image_id = _capture(world)
    uri = _stored(world).image_uri
    world.store.write_bytes(str(uri), b"this is not a picture")
    refused = _review(world, plate_text="56880")
    assert refused.status == 409
    assert "cannot be read" in refused.body["error"]
    assert world.records.get(image_id) is None


def test_a_picture_that_has_gone_from_storage_cannot_be_checked(world: World) -> None:
    _capture(world)
    del world.store.files[str(_stored(world).image_uri)]
    assert _review(world, plate_text="56880").status == 409


def test_an_unknown_capture_is_not_found(world: World) -> None:
    assert _review(world, "ghost", plate_text="1").status == 404
    assert call(world, "DELETE", "/api/edge/events/ghost/review").status == 404


def test_only_the_dashboard_may_check_a_capture(world: World) -> None:
    _capture(world)
    token = str(call(world, "POST", "/api/edge/devices/gate-01/token").body["token"])
    for bad in (None, "wrong", token):
        assert (
            call(world, "PUT", "/api/edge/events/evt-1/review", {"front": False}, token=bad).status
            == 401
        )
        assert call(world, "DELETE", "/api/edge/events/evt-1/review", token=bad).status == 401


def test_a_flood_of_boxes_is_refused(world: World) -> None:
    _capture(world)
    boxes = [{"class_id": PLATE, "box": SAME[1]["box"]}] * 13
    assert call(world, "PUT", "/api/edge/events/evt-1/review", {"annotations": boxes}).status == 422


# --- how near the vehicle was ---


@pytest.mark.parametrize("near", [True, False, None])
def test_whether_the_vehicle_was_near_enough_is_kept_with_the_check(
    world: World, near: bool | None
) -> None:
    _capture(world)
    response = _review(world, plate_text="56880", near_enough=near)
    assert response.status == 200
    assert response.body["review"]["near_enough"] is near
    assert _stored(world).review is not None
    assert _stored(world).review.near_enough is near  # type: ignore[union-attr]


def test_how_near_it_was_is_not_asked_of_something_that_is_not_a_front(world: World) -> None:
    _capture(world)
    response = call(
        world, "PUT", "/api/edge/events/evt-1/review", {"front": False, "near_enough": True}
    )
    assert response.status == 422


# --- what a not-front shows ---


@pytest.mark.parametrize("kind", ["rear", "side", "no_vehicle"])
def test_what_a_not_front_shows_is_kept_with_the_check(world: World, kind: str) -> None:
    _capture(world)
    response = call(
        world, "PUT", "/api/edge/events/evt-1/review", {"front": False, "not_front_kind": kind}
    )
    assert response.status == 200
    assert response.body["review"]["outcome"] == "not_front"
    assert response.body["review"]["not_front_kind"] == kind


def test_a_not_front_without_a_kind_is_still_accepted_for_bulk_and_older_checks(
    world: World,
) -> None:
    _capture(world)
    response = call(world, "PUT", "/api/edge/events/evt-1/review", {"front": False})
    assert response.status == 200
    assert response.body["review"]["not_front_kind"] is None


def test_a_front_cannot_say_it_is_a_rear(world: World) -> None:
    _capture(world)
    assert _review(world, plate_text="56880", not_front_kind="rear").status == 422


def test_an_unknown_kind_is_refused(world: World) -> None:
    _capture(world)
    response = call(
        world, "PUT", "/api/edge/events/evt-1/review", {"front": False, "not_front_kind": "boat"}
    )
    assert response.status == 422


def test_a_checked_image_remembers_its_capture_and_what_the_person_said(world: World) -> None:
    image_id = _capture(world, settings_version=5)
    _review(world, plate_text="56880", near_enough=True)
    record = _image(world, image_id)
    assert (record.event_id, record.captured_at) == ("evt-1", "2026-12-04T19:59:30Z")
    assert (record.front_area, record.settings_version, record.near_enough) == (0.3, 5, True)
    assert (record.not_front_kind, record.exam) == (None, False)


def test_a_not_front_image_remembers_what_it_showed_and_undo_forgets_the_answers(
    world: World,
) -> None:
    image_id = _capture(world)
    call(world, "PUT", "/api/edge/events/evt-1/review", {"front": False, "not_front_kind": "rear"})
    assert _image(world, image_id).not_front_kind is NotFrontKind.REAR
    call(world, "DELETE", "/api/edge/events/evt-1/review")
    record = _image(world, image_id)
    assert (record.not_front_kind, record.near_enough) == (None, None)
    assert record.event_id == "evt-1"  # where it came from stays true


def test_undoing_a_decision_on_an_exam_image_is_refused_and_it_stays_in_the_exam(
    world: World,
) -> None:
    image_id = _capture(world)
    _review(world, plate_text="56880", near_enough=True)
    record = _image(world, image_id)
    record.exam = True
    world.records.save(record)
    assert call(world, "DELETE", "/api/edge/events/evt-1/review").status == 409
    assert _image(world, image_id).exam is True
