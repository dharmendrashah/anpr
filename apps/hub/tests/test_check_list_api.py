"""One list for gate captures and the pictures that came from no capture."""

from typing import Any

import pytest
from anpr_core.edge import CaptureOutcome, CaptureReview, EdgeDecision, EdgeEvent
from anpr_core.records import ImageRecord, ReviewStatus
from hub_support import World, build_hub

# The hub's clock is 2026-12-04 20:00 UTC.


@pytest.fixture
def world() -> World:
    return build_hub()


def gate(world: World, name: str, at: str, **more: Any) -> None:
    world.events.save(
        EdgeEvent(
            id=name,
            device_id="gate-1",
            gate="WB01",
            camera_id="cam1",
            captured_at=at,
            decision=more.pop("decision", EdgeDecision.HELD),
            digits="1871",
            image_uploaded=True,
            image_uri=f"gs://hub/edge/{name}.jpg",
            **more,
        )
    )


def photo(world: World, name: str, day: str, **more: Any) -> None:
    record = ImageRecord(
        id=name,
        uri=f"gs://hub/images/{day}_101500_{name}.jpg",
        width=10,
        height=10,
        device=more.pop("device", "gate-1"),
        group=name,
        status=more.pop("status", ReviewStatus.PROPOSED),
    )
    world.records.save(record.model_copy(update=more))


def rows(world: World, **query: str) -> list[tuple[str, str]]:
    reply = world.call("GET", "/api/edge/check", query=query)
    assert reply.status == 200, reply.body
    body: Any = reply.body
    return [(r["kind"], r["id"]) for r in body["items"]]


def seed(world: World) -> None:
    gate(world, "g-new", "2026-12-04T18:00:00Z")
    gate(world, "g-old", "2026-12-04T09:00:00Z")
    # 10:15 by the file name, which is Oman time, so 06:15 UTC
    photo(world, "p-mid", "20261204")
    photo(world, "p-old", "20261110")


def test_one_list_has_both_kinds_newest_first(world: World) -> None:
    seed(world)
    assert rows(world) == [
        ("gate", "g-new"),
        ("gate", "g-old"),
        ("picture", "p-mid"),
        ("picture", "p-old"),
    ]


def test_oldest_first_reverses_it(world: World) -> None:
    seed(world)
    assert [i for _, i in rows(world, sort="oldest")] == ["p-old", "p-mid", "g-old", "g-new"]


def test_a_source_keeps_one_kind(world: World) -> None:
    seed(world)
    assert {k for k, _ in rows(world, source="gate")} == {"gate"}
    assert {k for k, _ in rows(world, source="pictures")} == {"picture"}


def test_a_picture_made_from_a_capture_is_listed_once(world: World) -> None:
    gate(world, "g1", "2026-12-04T18:00:00Z")
    photo(world, "p-of-g1", "20261204", event_id="g1")
    assert rows(world) == [("gate", "g1")]


def test_a_period_applies_to_both_and_none_means_a_week_of_captures_and_all_pictures(
    world: World,
) -> None:
    seed(world)
    gate(world, "g-ancient", "2026-11-01T09:00:00Z")
    assert ("gate", "g-ancient") not in rows(world)
    assert ("picture", "p-old") in rows(world)
    assert rows(world, hours="24") == [("gate", "g-new"), ("gate", "g-old"), ("picture", "p-mid")]


def test_the_view_means_the_same_for_both(world: World) -> None:
    seed(world)
    photo(world, "p-done", "20261204", status=ReviewStatus.REVIEWED, plate_text="1871")
    gate(
        world,
        "g-done",
        "2026-12-04T17:00:00Z",
        review=CaptureReview(outcome=CaptureOutcome.RIGHT, checked_at="2026-12-04T19:00:00Z"),
    )
    looking = rows(world, view="needs-look")
    assert not {("picture", "p-done"), ("gate", "g-done")} & set(looking)
    assert {("picture", "p-mid"), ("gate", "g-new")} <= set(looking)
    done = rows(world, view="checked")
    assert set(done) == {("picture", "p-done"), ("gate", "g-done")}


def test_counts_add_the_two_sides(world: World) -> None:
    seed(world)
    body: Any = world.call("GET", "/api/edge/check").body
    assert body["counts"]["needs_look"] == 4
    assert body["counts"]["all"] == 4
    assert body["total"] == 4


def test_a_gate_only_filter_leaves_pictures_out(world: World) -> None:
    seed(world)
    assert {k for k, _ in rows(world, decision="held")} == {"gate"}
    assert {k for k, _ in rows(world, sort="random")} == {"gate"}


def test_a_picture_only_filter_leaves_captures_out(world: World) -> None:
    seed(world)
    assert {k for k, _ in rows(world, queue="proposed")} == {"picture"}


def test_the_two_kinds_of_filter_together_are_refused(world: World) -> None:
    reply = world.call("GET", "/api/edge/check", query={"queue": "proposed", "decision": "held"})
    assert reply.status == 422


@pytest.mark.parametrize(
    "query",
    [
        {"source": "nonsense"},
        {"queue": "nonsense"},
        {"rear": "false"},
        {"limit": "0"},
        {"limit": "51"},
        {"offset": "-1"},
        {"limit": "x"},
        {"source": "gate", "queue": "proposed"},
        {"source": "pictures", "decision": "held"},
        {"view": "nonsense"},
    ],
)
def test_bad_queries_are_refused(world: World, query: dict[str, str]) -> None:
    assert world.call("GET", "/api/edge/check", query=query).status == 422


def test_paging_runs_across_both_kinds(world: World) -> None:
    seed(world)
    first = rows(world, limit="3")
    second = rows(world, limit="3", offset="3")
    assert len(first) == 3
    assert len(second) == 1
    assert first + second == rows(world)


def test_device_and_search_apply_to_both(world: World) -> None:
    seed(world)
    photo(world, "p-b", "20261204", device="gate-2", status=ReviewStatus.REVIEWED, plate_text="999")
    assert ("picture", "p-b") not in rows(world, device="gate-1")
    assert rows(world, device="gate-2") == [("picture", "p-b")]
    assert rows(world, q="999", view="all") == [("picture", "p-b")]


def test_rows_carry_a_picture_link_and_what_the_popup_needs(world: World) -> None:
    seed(world)
    reply: Any = world.call("GET", "/api/edge/check").body
    by_id = {r["id"]: r for r in reply["items"]}
    assert by_id["g-new"]["image_url"]
    assert by_id["p-mid"]["image_url"]
    assert by_id["g-new"]["reasons"] == ["held"]
    assert by_id["p-mid"]["state"] == "needs_look"


def test_an_exam_or_blind_plate_is_never_listed(world: World) -> None:
    photo(world, "p-exam", "20261204", status=ReviewStatus.REVIEWED, exam=True, plate_text="1871")
    reply: Any = world.call("GET", "/api/edge/check", query={"view": "all"}).body
    assert reply["items"][0]["plate"] is None
    assert reply["items"][0]["blind"] is True
    searched: Any = world.call("GET", "/api/edge/check", query={"q": "1871"}).body
    assert searched["total"] == 0


def test_the_audit_view_hides_the_read_of_an_unchecked_capture(world: World) -> None:
    gate(world, "g1", "2026-12-04T18:00:00Z", decision=EdgeDecision.READ)
    reply: Any = world.call("GET", "/api/edge/check", query={"view": "audit"}).body
    assert all(r["plate"] is None for r in reply["items"])


def test_it_needs_a_token(world: World) -> None:
    assert world.call("GET", "/api/edge/check", token=None).status == 401


def test_a_gate_row_carries_the_capture_and_a_picture_row_its_queue(world: World) -> None:
    seed(world)
    reply: Any = world.call("GET", "/api/edge/check").body
    by_id = {r["id"]: r for r in reply["items"]}
    assert by_id["g-new"]["event"]["id"] == "g-new"
    assert by_id["p-mid"]["event"] is None
    assert by_id["p-mid"]["queue"] == "proposed"
    assert by_id["g-new"]["queue"] is None


def test_a_blind_gate_row_carries_no_capture(world: World) -> None:
    gate(world, "g1", "2026-12-04T18:00:00Z", decision=EdgeDecision.READ)
    reply: Any = world.call("GET", "/api/edge/check", query={"view": "audit"}).body
    assert [r["event"] for r in reply["items"]] == [None]
