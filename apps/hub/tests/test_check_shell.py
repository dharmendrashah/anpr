"""What the /check page reads: the capture's image flags, a light single read, and the sort."""

from typing import Any

import pytest
from anpr_core.records import ImageRecord, ReviewStatus, image_id_for
from hub_support import World, build_hub
from test_capture_tools import _bulk, _gate, _send


@pytest.fixture
def world() -> World:
    return build_hub()


def _body(world: World, method: str, path: str, **kwargs: Any) -> Any:
    return world.call(method, path, **kwargs).body


def _image(world: World, event_id: str) -> ImageRecord:
    event = world.events.get(event_id)
    assert event is not None
    assert event.image_uri is not None
    record = world.records.get(image_id_for(event.image_uri))
    assert record is not None
    return record


def test_a_capture_with_no_image_yet_has_no_image_id_and_is_not_in_a_set(world: World) -> None:
    token = _gate(world, "gate-r")
    _send(world, token, "a")
    view = _body(world, "GET", "/api/edge/events/a", query={"neighbours": "0"})
    assert (view["image_id"], view["exam"], view["golden"]) == (None, False, False)


def test_the_event_views_carry_the_image_id_and_the_exam_and_golden_flags(world: World) -> None:
    token = _gate(world, "gate-r")
    _send(world, token, "a", at="2026-12-04T19:50:00Z")
    _send(world, token, "b", at="2026-12-04T19:51:00Z")
    assert _bulk(world, ["a", "b"]).body["done"] == 2
    exam, golden = _image(world, "a"), _image(world, "b")
    exam.exam = True
    golden.golden = True
    world.records.save(exam)
    world.records.save(golden)
    items = {
        e["id"]: e for e in _body(world, "GET", "/api/edge/events", query={"view": "all"})["items"]
    }
    assert (items["a"]["image_id"], items["a"]["exam"], items["a"]["golden"]) == (
        exam.id,
        True,
        False,
    )
    assert (items["b"]["image_id"], items["b"]["exam"], items["b"]["golden"]) == (
        golden.id,
        False,
        True,
    )
    one = _body(world, "GET", "/api/edge/events/a")
    assert (one["image_id"], one["exam"]) == (exam.id, True)


def test_a_light_read_returns_no_neighbours_and_does_not_build_the_list(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    token = _gate(world, "gate-r")
    _send(world, token, "a")
    _send(world, token, "b", at="2026-12-04T19:50:00Z")

    def refuse(*_: Any, **__: Any) -> None:
        raise AssertionError("the list must not be read")

    monkeypatch.setattr(world.events, "list_between", refuse)
    reply = world.call("GET", "/api/edge/events/a", query={"neighbours": "0", "hours": "bad"})
    assert reply.status == 200
    body: Any = reply.body
    assert (body["previous_id"], body["next_id"], body["position"], body["of"]) == (
        None,
        None,
        None,
        0,
    )
    assert body["twin_of"] is None


def test_a_light_read_of_an_unknown_capture_is_404(world: World) -> None:
    assert world.call("GET", "/api/edge/events/nope", query={"neighbours": "0"}).status == 404


def _record(world: World, name: str, **changes: Any) -> str:
    record = ImageRecord(
        id=f"img-{name}",
        uri=f"gs://hub/images/{name}.jpg",
        width=100,
        height=50,
        device="d",
        group=name,
        status=ReviewStatus.REVIEWED,
    ).model_copy(update=changes)
    world.records.save(record)
    return record.id


def test_the_image_list_sorts_by_picture_time_and_passes_the_sort_to_the_neighbours(
    world: World,
) -> None:
    old = _record(world, "20260101_100000_x_1")
    mid = _record(world, "20260201_100000_x_2")
    new = _record(world, "20260301_100000_x_3")
    query = {"status": "reviewed", "sort": "newest"}
    listed = _body(world, "GET", "/api/images", query=query)
    assert [i["id"] for i in listed["items"]] == [new, mid, old]
    oldest = _body(world, "GET", "/api/images", query={**query, "sort": "oldest"})
    assert [i["id"] for i in oldest["items"]] == [old, mid, new]
    around = _body(world, "GET", f"/api/images/{mid}", query=query)
    assert (around["previous_id"], around["next_id"]) == (new, old)
    around = _body(world, "GET", f"/api/images/{mid}", query={**query, "sort": "oldest"})
    assert (around["previous_id"], around["next_id"]) == (old, new)


def test_an_unknown_sort_on_the_image_list_is_422(world: World) -> None:
    assert world.call("GET", "/api/images", query={"sort": "random"}).status == 422
