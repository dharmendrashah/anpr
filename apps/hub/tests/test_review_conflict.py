"""The save refuses when someone else changed the image since the page loaded it (409)."""

from anpr_core.records import ImageRecord, ReviewStatus
from hub_support import World, build_hub

FRONT = {"class_id": 1, "box": {"cx": 0.5, "cy": 0.4, "w": 0.5, "h": 0.6}}
SEEN = "2026-12-01T00:00:00Z"


def image(image_id: str, **changes: object) -> ImageRecord:
    record = ImageRecord(
        id=image_id,
        uri=f"gs://hub/images/{image_id}.jpg",
        width=100,
        height=50,
        device="d",
        group=image_id,
        status=ReviewStatus.PROPOSED,
    )
    return record.model_copy(update=changes)


def world_with(**changes: object) -> World:
    world = build_hub()
    world.records.save(image("a", **changes))
    return world


def put(world: World, **extra: object) -> int:
    body = {"annotations": [FRONT], "plate_text": "1871", **extra}
    return world.call("PUT", "/api/images/a/review", body).status


def stored(world: World) -> ImageRecord:
    record = world.records.get("a")
    assert record is not None
    return record


def test_a_save_without_the_field_is_not_checked() -> None:
    world = world_with(status=ReviewStatus.REVIEWED, reviewed_at=SEEN)
    assert put(world) == 200


def test_null_means_never_reviewed() -> None:
    assert put(world_with(), expected_reviewed_at=None) == 200
    assert put(world_with(reviewed_at=SEEN), expected_reviewed_at=None) == 409


def test_the_same_time_passes_and_another_time_is_refused() -> None:
    assert put(world_with(reviewed_at=SEEN), expected_reviewed_at=SEEN) == 200
    assert put(world_with(reviewed_at=SEEN), expected_reviewed_at="2026-11-30T00:00:00Z") == 409


def test_a_refused_save_changes_nothing() -> None:
    world = world_with(reviewed_at=SEEN, plate_text="OLD")
    assert put(world, expected_reviewed_at="2026-11-30T00:00:00Z") == 409
    assert stored(world).plate_text == "OLD"
    assert stored(world).reviewed_at == SEEN


def test_the_refusal_says_what_happened() -> None:
    world = world_with(reviewed_at=SEEN)
    body = {"annotations": [FRONT], "plate_text": "1", "expected_reviewed_at": "x"}
    response = world.call("PUT", "/api/images/a/review", body)
    assert response.status == 409
    assert "changed by someone else" in str(response.body)


def test_a_save_returns_the_time_the_next_save_expects() -> None:
    world = world_with()
    first = world.call("PUT", "/api/images/a/review", {"annotations": [FRONT], "plate_text": "1"})
    seen = first.body["reviewed_at"]  # type: ignore[index]
    assert seen is not None
    assert put(world, expected_reviewed_at=seen) == 200  # Back, then save again


def test_send_back_gives_a_new_time_and_the_old_one_no_longer_matches() -> None:
    world = world_with()
    first = world.call("PUT", "/api/images/a/review", {"annotations": [FRONT], "plate_text": "1"})
    seen = first.body["reviewed_at"]  # type: ignore[index]
    world.now = "2030-01-01T00:00:00Z"
    sent_back = world.call("PUT", "/api/images/a/reopen")
    assert sent_back.status == 200
    new_seen = sent_back.body["reviewed_at"]  # type: ignore[index]
    assert new_seen != seen
    assert put(world, expected_reviewed_at=seen) == 409
    assert put(world, expected_reviewed_at=new_seen) == 200  # Send back, then re-edit


def test_a_change_from_the_capture_side_is_caught() -> None:
    world = world_with(reviewed_at=SEEN)
    changed = stored(world)
    changed.reviewed_at = "2026-12-02T00:00:00Z"  # what `_apply_review` and `_undo_review` write
    world.records.save(changed)
    assert put(world, expected_reviewed_at=SEEN) == 409
