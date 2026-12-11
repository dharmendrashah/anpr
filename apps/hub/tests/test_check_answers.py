"""One answer, two doors: the gate list and the training pictures must write the same thing."""

from dataclasses import replace
from typing import Any

import pytest
from anpr_core.edge import CaptureOutcome
from anpr_core.records import ImageRecord, ReviewStatus
from anpr_hub.api import Hub
from hub_support import World, build_hub
from test_capture_review import DEVICE_BOXES, SAME, _capture, _image, _stored

REAR_BOX = {"class_id": 2, "box": {"cx": 0.3, "cy": 0.3, "w": 0.2, "h": 0.2}}


@pytest.fixture
def world() -> World:
    return build_hub()


def _body(world: World, method: str, path: str, body: object | None = None) -> Any:
    return world.call(method, path, body).body


def _picture(world: World, event_id: str = "evt-1", **changes: Any) -> str:
    """A capture and the training image the importer made from its picture, not yet checked."""
    image_id = _capture(world, event_id)
    event = _stored(world, event_id)
    assert event.image_uri is not None
    record = ImageRecord(
        id=image_id,
        uri=event.image_uri,
        width=640,
        height=480,
        device="gate-01",
        group="g",
        status=ReviewStatus.PROPOSED,
        event_id=event_id,
        **changes,
    )
    world.records.save(record)
    return image_id


def _save(world: World, image_id: str, **body: Any) -> Any:
    return world.call("PUT", f"/api/images/{image_id}/review", {"annotations": SAME, **body})


def _without_edge(world: World) -> None:
    world.hub = Hub(
        replace(
            world.hub._deps,
            edge=None,
            releases=None,
            video=None,
            cameras=None,
            agent=None,
            software=None,
            command_service=None,
        )
    )  # a hub with no captures


ANSWERS: dict[str, dict[str, Any]] = {
    "typed": {"plate_text": "56880", "near_enough": True},
    "corrected": {"plate_text": "56881", "near_enough": False},
    "unreadable": {"plate_unreadable": True, "near_enough": True},
    "rear": {"front": False, "annotations": [], "not_front_kind": "rear"},
    "side": {"front": False, "annotations": [], "not_front_kind": "side"},
    "nothing": {"front": False, "annotations": [], "not_front_kind": "no_vehicle"},
}


def _on_gate_door(world: World, event_id: str, answer: dict[str, Any]) -> Any:
    return world.call("PUT", f"/api/edge/events/{event_id}/review", {"annotations": SAME, **answer})


def _on_pictures_door(world: World, image_id: str, answer: dict[str, Any]) -> Any:
    body = {k: v for k, v in answer.items() if k != "front"}
    return _save(world, image_id, **body)


def _written(world: World, image_id: str, event_id: str) -> tuple[dict[str, Any], dict[str, Any]]:
    image = _image(world, image_id).model_dump()
    review = _stored(world, event_id).review
    assert review is not None
    kept = (
        "status",
        "plate_text",
        "plate_unreadable",
        "background",
        "near_enough",
        "not_front_kind",
        "golden",
    )
    seen = {key: image[key] for key in kept}
    seen["boxes"] = sorted((a["class_id"], a["origin"]) for a in image["annotations"])
    said = review.model_dump()
    return seen, {k: v for k, v in said.items() if k not in ("checked_at", "image_id", "via")}


@pytest.mark.parametrize("name", list(ANSWERS))
def test_each_answer_writes_the_same_image_and_the_same_review_on_both_doors(name: str) -> None:
    gate, pictures = build_hub(), build_hub()
    gate_image = _capture(gate)
    pictures_image = _picture(pictures)
    answer = ANSWERS[name]
    assert _on_gate_door(gate, "evt-1", answer).status == 200
    assert _on_pictures_door(pictures, pictures_image, answer).status == 200
    assert _written(gate, gate_image, "evt-1") == _written(pictures, pictures_image, "evt-1")
    assert _stored(gate).review.via == "gate"  # type: ignore[union-attr]  # saved just above
    assert _stored(pictures).review.via == "pictures"  # type: ignore[union-attr]


def test_boxes_left_as_the_device_drew_them_are_a_right_read_from_the_pictures_door(
    world: World,
) -> None:
    image_id = _picture(world)
    assert _save(world, image_id, plate_text="56880", near_enough=True).status == 200
    review = _stored(world).review
    assert review is not None
    assert review.outcome is CaptureOutcome.RIGHT
    assert [(a.class_id, a.origin) for a in _image(world, image_id).annotations] == [
        (1, "human"),
        (0, "human"),
    ]


def test_a_moved_box_or_other_digits_from_the_pictures_door_is_corrected(world: World) -> None:
    image_id = _picture(world)
    moved = [dict(SAME[0], box={"cx": 0.6, "cy": 0.4, "w": 0.4, "h": 0.4}), SAME[1]]
    assert _save(world, image_id, annotations=moved, plate_text="56880").status == 200
    review = _stored(world).review
    assert review is not None
    assert review.outcome is CaptureOutcome.CORRECTED


def test_a_not_front_from_the_pictures_door_needs_no_boxes_plate_or_distance(world: World) -> None:
    image_id = _picture(world)
    reply = _save(world, image_id, annotations=[], not_front_kind="side")
    assert reply.status == 200
    record = _image(world, image_id)
    assert (record.background, record.not_front_kind, record.annotations) == (True, "side", [])
    review = _stored(world).review
    assert review is not None
    assert (review.outcome, review.not_front_kind) == (CaptureOutcome.NOT_FRONT, "side")


def test_a_not_front_from_the_pictures_door_keeps_the_rear_boxes_that_were_drawn(
    world: World,
) -> None:
    image_id = _picture(world)
    assert _save(world, image_id, annotations=[REAR_BOX], not_front_kind="rear").status == 200
    assert [a.class_id for a in _image(world, image_id).annotations] == [2]


def test_a_lone_rear_box_without_a_kind_is_still_a_not_front_as_before(world: World) -> None:
    image_id = _picture(world)
    assert _save(world, image_id, annotations=[REAR_BOX]).status == 200
    assert _image(world, image_id).background is True
    review = _stored(world).review
    assert review is not None
    assert (review.outcome, review.not_front_kind) == (CaptureOutcome.NOT_FRONT, None)


def test_a_save_that_leaves_out_the_distance_clears_an_older_answer(world: World) -> None:
    image_id = _picture(world, near_enough=True)
    assert _save(world, image_id, plate_text="56880").status == 200
    assert _image(world, image_id).near_enough is None


def test_too_many_boxes_and_a_rear_on_a_front_are_refused_from_the_pictures_door(
    world: World,
) -> None:
    image_id = _picture(world)
    many = [*SAME, *([dict(SAME[1])] * 12)]
    assert _save(world, image_id, annotations=many, plate_text="1").status == 422
    over_front = [*SAME, {"class_id": 2, "box": DEVICE_BOXES[0]["box"]}]
    assert _save(world, image_id, annotations=over_front, plate_text="1").status == 422
    assert _stored(world).review is None
    assert _image(world, image_id).status is ReviewStatus.PROPOSED


def test_a_kind_with_a_plate_or_a_front_box_is_refused_from_the_pictures_door(world: World) -> None:
    image_id = _picture(world)
    assert (
        _save(world, image_id, annotations=[], not_front_kind="rear", plate_text="1").status == 422
    )
    assert _save(world, image_id, not_front_kind="rear").status == 422
    assert _stored(world).review is None


def test_reject_is_refused_for_a_picture_that_came_from_a_capture_and_changes_nothing(
    world: World,
) -> None:
    image_id = _picture(world)
    reply = world.call(
        "PUT", f"/api/images/{image_id}/review", {"annotations": [], "unusable": True}
    )
    assert reply.status == 409
    assert _image(world, image_id).status is ReviewStatus.PROPOSED
    assert _stored(world).review is None


def test_reject_still_works_for_a_picture_with_no_capture_and_when_the_hub_keeps_no_captures(
    world: World,
) -> None:
    world.records.save(
        ImageRecord(id="x", uri="gs://hub/x.jpg", width=10, height=10, device="d", group="g")
    )
    assert (
        world.call("PUT", "/api/images/x/review", {"annotations": [], "unusable": True}).status
        == 200
    )
    image_id = _picture(world)
    _without_edge(world)
    reply = world.call(
        "PUT", f"/api/images/{image_id}/review", {"annotations": [], "unusable": True}
    )
    assert reply.status == 200
    assert _image(world, image_id).status is ReviewStatus.UNUSABLE


def test_a_picture_with_a_dangling_capture_id_saves_to_the_image_only(world: World) -> None:
    world.records.save(
        ImageRecord(
            id="y",
            uri="gs://hub/y.jpg",
            width=10,
            height=10,
            device="d",
            group="g",
            event_id="gone",
        )
    )
    assert _save(world, "y", plate_text="56880").status == 200
    assert _image(world, "y").status is ReviewStatus.REVIEWED


def test_with_no_capture_service_a_save_and_a_send_back_touch_the_image_only(world: World) -> None:
    image_id = _picture(world)
    _without_edge(world)
    assert _save(world, image_id, plate_text="56880").status == 200
    assert _stored(world).review is None
    assert world.call("PUT", f"/api/images/{image_id}/reopen").status == 200
    assert _image(world, image_id).status is ReviewStatus.PROPOSED


def test_an_exam_picture_is_refused_from_the_pictures_door_and_its_capture_is_untouched(
    world: World,
) -> None:
    image_id = _picture(world, exam=True)
    assert _save(world, image_id, plate_text="56880").status == 409
    assert _stored(world).review is None


def test_a_stale_save_leaves_the_capture_untouched(world: World) -> None:
    image_id = _picture(world, reviewed_at="2026-12-01T00:00:00Z")
    stale = _save(world, image_id, plate_text="56880", expected_reviewed_at="2026-11-30T00:00:00Z")
    assert stale.status == 409
    assert _stored(world).review is None


def test_a_failed_image_write_is_repeated_safely(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    image_id = _picture(world)
    real = world.records.save
    state = {"fail": True}

    def flaky(record: ImageRecord) -> None:
        if state["fail"]:
            state["fail"] = False
            raise OSError("store down")
        real(record)

    monkeypatch.setattr(world.records, "save", flaky)
    with pytest.raises(OSError, match="store down"):
        _save(world, image_id, plate_text="56880", expected_reviewed_at=None)
    assert _stored(world).review is not None  # the capture was written first
    assert _image(world, image_id).status is ReviewStatus.PROPOSED
    assert _save(world, image_id, plate_text="56880", expected_reviewed_at=None).status == 200
    assert _image(world, image_id).status is ReviewStatus.REVIEWED


def test_send_back_clears_the_capture_review_and_keeps_the_pictures_answers(world: World) -> None:
    image_id = _picture(world)
    assert _save(world, image_id, plate_text="56880", near_enough=True).status == 200
    assert _stored(world).review is not None
    assert world.call("PUT", f"/api/images/{image_id}/reopen").status == 200
    assert _stored(world).review is None
    record = _image(world, image_id)
    assert (record.status, record.plate_text, record.near_enough) == (
        ReviewStatus.PROPOSED,
        "56880",
        True,
    )
    assert record.annotations == []


def test_send_back_on_an_exam_picture_is_refused_and_leaves_the_capture(world: World) -> None:
    image_id = _picture(world)
    assert _save(world, image_id, plate_text="56880").status == 200
    record = _image(world, image_id)
    record.exam = True
    world.records.save(record)
    assert world.call("PUT", f"/api/images/{image_id}/reopen").status == 409
    assert _stored(world).review is not None


def test_a_capture_whose_picture_has_not_arrived_cannot_be_checked_from_the_pictures_door(
    world: World,
) -> None:
    image_id = _capture(world, uploaded=False)
    event = _stored(world)
    world.records.save(
        ImageRecord(
            id=image_id,
            uri="gs://hub/z.jpg",
            width=10,
            height=10,
            device="d",
            group="g",
            event_id=event.id,
        )
    )
    assert _save(world, image_id, plate_text="56880").status == 409
