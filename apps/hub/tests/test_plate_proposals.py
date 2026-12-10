import io
from typing import Any

import pytest
from anpr_core.edge import ProposedRead
from hub_support import World, build_hub
from PIL import Image

PLATE = {"class_id": 0, "box": {"cx": 0.5, "cy": 0.55, "w": 0.1, "h": 0.04}}
FRONT = {"class_id": 1, "box": {"cx": 0.5, "cy": 0.4, "w": 0.4, "h": 0.4}}


@pytest.fixture
def world() -> World:
    return build_hub()


def _jpeg() -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", (640, 480), (10, 20, 30)).save(buffer, format="JPEG")
    return buffer.getvalue()


def _device_token(world: World) -> str:
    """A working token for gate-01: the device is registered once, later calls get a new secret."""
    if world.devices.get("gate-01") is None:
        created = world.call("POST", "/api/edge/devices", {"id": "gate-01", "gate": "WB01 in"})
    else:
        created = world.call("POST", "/api/edge/devices/gate-01/token")
    return str(created.body["token"])  # type: ignore[index]


def _capture(
    world: World,
    event_id: str = "evt-1",
    *,
    uploaded: bool = True,
    boxes: list[dict[str, Any]] | None = None,
    at: str = "2026-12-04T19:59:30Z",
) -> None:
    token = _device_token(world)
    event = {
        "id": event_id,
        "camera_id": "cam-1",
        "captured_at": at,
        "decision": "read",
        "digits": "1871",
        "detections": [FRONT, PLATE] if boxes is None else boxes,
    }
    posted = world.call("POST", "/api/edge/events", event, token=token)
    assert posted.status == 201
    if uploaded:
        world.store.write_bytes(str(posted.body["event"]["image_uri"]), _jpeg())  # type: ignore[index]
        assert world.call("POST", f"/api/edge/events/{event_id}/confirm", token=token).status == 200


def _propose(world: World, event_id: str = "evt-1") -> Any:
    return world.call("POST", f"/api/edge/events/{event_id}/proposal")


def test_a_capture_gets_the_vision_models_read_stored_on_it(world: World) -> None:
    _capture(world)
    response = _propose(world)
    assert response.status == 200, response.body
    proposal = response.body["proposal"]
    assert (proposal["digits"], proposal["letters"], proposal["confidence"]) == ("1871", "WA", 0.9)
    assert (proposal["model"], proposal["proposed_at"]) == ("fake-vision", "2026-12-04T20:00:00Z")
    stored = world.events.get("evt-1")
    assert stored is not None
    assert stored.proposal is not None
    assert stored.proposal.digits == "1871"


def test_the_model_is_shown_the_plate_cut_out_not_the_whole_frame(world: World) -> None:
    _capture(world)
    _propose(world)
    sent = Image.open(io.BytesIO(world.proposer.asked[0]))
    assert sent.size == (768, 256)


def test_a_suggestion_is_never_a_label(world: World) -> None:
    _capture(world)
    _propose(world)
    stored = world.events.get("evt-1")
    assert stored is not None
    assert stored.review is None
    assert world.records.list() == []


def test_asking_again_replaces_the_suggestion(world: World) -> None:
    _capture(world)
    _propose(world)
    world.proposer.read = ProposedRead(digits="1877", readable=True, confidence=0.5)
    assert _propose(world).body["proposal"]["digits"] == "1877"


def test_an_unreadable_answer_is_kept_as_unreadable(world: World) -> None:
    _capture(world)
    world.proposer.read = ProposedRead(readable=False, confidence=0.0)
    proposal = _propose(world).body["proposal"]
    assert (proposal["readable"], proposal["digits"]) == (False, None)


@pytest.mark.parametrize(
    ("kwargs", "status", "words"),
    [
        ({"uploaded": False}, 409, "not arrived"),
        ({"boxes": [FRONT]}, 409, "no plate box"),
        (
            {"boxes": [{"class_id": 0, "box": {"cx": 0.5, "cy": 0.5, "w": 0.001, "h": 0.001}}]},
            409,
            "too small",
        ),
    ],
)
def test_a_capture_that_cannot_be_cut_is_refused_with_the_reason(
    world: World, kwargs: dict[str, Any], status: int, words: str
) -> None:
    _capture(world, **kwargs)
    response = _propose(world)
    assert response.status == status
    assert words in str(response.body)
    assert world.proposer.asked == []


def test_a_missing_picture_in_storage_is_a_conflict_not_a_crash(world: World) -> None:
    _capture(world)
    world.store.files.clear()
    assert _propose(world).status == 409


def test_an_unknown_capture_is_not_found(world: World) -> None:
    assert _propose(world, "nope").status == 404


def test_a_failing_model_is_a_bad_gateway_and_stores_nothing(world: World) -> None:
    _capture(world)
    world.proposer.fail = True
    assert _propose(world).status == 502
    stored = world.events.get("evt-1")
    assert stored is not None
    assert stored.proposal is None


def test_a_hub_without_a_vision_model_says_so() -> None:
    world = build_hub(with_proposer=False)
    _capture(world)
    assert _propose(world).status == 501


def test_only_the_admin_can_ask(world: World) -> None:
    _capture(world)
    assert (
        world.call("POST", "/api/edge/events/evt-1/proposal", token=_device_token(world)).status
        == 401
    )
    assert world.call("POST", "/api/edge/events/evt-1/proposal", token=None).status == 401


def test_a_check_made_while_the_model_was_thinking_is_not_lost(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    _capture(world)
    answer = world.proposer.propose

    def while_thinking(plate_png: bytes) -> ProposedRead:
        reviewed = world.call(
            "PUT",
            "/api/edge/events/evt-1/review",
            {"annotations": [FRONT, PLATE], "plate_text": "1871"},
        )
        assert reviewed.status == 200
        return answer(plate_png)

    monkeypatch.setattr(world.proposer, "propose", while_thinking)
    response = _propose(world)
    assert response.status == 200
    assert response.body["review"]["plate"] == "1871"
    assert response.body["proposal"]["digits"] == "1871"


# --- the batch ---


def _batch(world: World, body: Any = None) -> Any:
    return world.call("POST", "/api/edge/proposals", body)


def test_the_batch_reads_the_newest_captures_first_and_says_how_many_are_left(world: World) -> None:
    for n in range(4):
        _capture(world, f"evt-{n}", at=f"2026-12-04T1{n}:00:00Z")
    result = _batch(world, {"limit": 2}).body
    assert result == {"proposed": 2, "failed": 0, "left": 2}
    got = {n for n in range(4) if (e := world.events.get(f"evt-{n}")) and e.proposal}
    assert got == {2, 3}


def test_the_batch_skips_what_is_already_read_checked_or_cannot_be_cut(world: World) -> None:
    _capture(world, "read")
    _capture(world, "checked", at="2026-12-04T19:00:00Z")
    _capture(world, "no-picture", uploaded=False)
    _capture(world, "no-plate", boxes=[FRONT])
    _propose(world, "read")
    world.call(
        "PUT",
        "/api/edge/events/checked/review",
        {"annotations": [FRONT, PLATE], "plate_text": "1871"},
    )
    assert _batch(world).body == {"proposed": 0, "failed": 0, "left": 0}


def test_the_batch_counts_failures_and_tries_them_again_next_time(world: World) -> None:
    _capture(world)
    world.proposer.fail = True
    assert _batch(world).body == {"proposed": 0, "failed": 1, "left": 0}
    world.proposer.fail = False
    assert _batch(world).body == {"proposed": 1, "failed": 0, "left": 0}


def test_the_batch_ignores_captures_older_than_two_weeks(world: World) -> None:
    _capture(world, at="2026-11-01T10:00:00Z")
    assert _batch(world).body == {"proposed": 0, "failed": 0, "left": 0}


@pytest.mark.parametrize("body", [{"limit": 0}, {"limit": 31}, {"limit": "x"}, {"more": 1}])
def test_a_bad_batch_size_is_refused(world: World, body: Any) -> None:
    assert _batch(world, body).status == 422
