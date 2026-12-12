"""The summary of what the backend passed, over every capture in the period."""

from typing import Any

import pytest
from anpr_core.edge import (
    EdgeDecision,
    EdgeEvent,
    Timings,
    Verification,
    VerificationStatus,
)
from hub_support import World, build_hub

# The hub's clock is 2026-12-04 20:00 UTC.


@pytest.fixture
def world() -> World:
    return build_hub()


def capture(
    world: World,
    name: str,
    at: str,
    status: VerificationStatus | None = VerificationStatus.VERIFIED,
    match: str = "ALL_DIGITS",
    device: str = "gate-1",
) -> None:
    world.events.save(
        EdgeEvent(
            id=name,
            device_id=device,
            gate="WB01",
            camera_id="cam1",
            captured_at=at,
            decision=EdgeDecision.READ,
            digits="1871",
            models={"plate": "p1"},
            timings=Timings(plate_ms=10, total_ms=100),
            verification=None
            if status is None
            else Verification(status=status, match_type=match, matched_value="1871"),
        )
    )


def summary(world: World, **query: str) -> dict[str, Any]:
    reply = world.call("GET", "/api/edge/passed", query=query)
    assert reply.status == 200, reply.body
    body: Any = reply.body
    assert isinstance(body, dict)
    return body


def test_it_counts_passes_and_the_captures_they_are_measured_against(world: World) -> None:
    capture(world, "a", "2026-12-04T18:00:00Z")
    capture(world, "b", "2026-12-04T17:00:00Z", match="FIRST_3_DIGITS")
    capture(world, "c", "2026-12-04T16:00:00Z", status=VerificationStatus.NOT_FOUND)
    capture(world, "d", "2026-12-04T15:00:00Z", status=None)
    got = summary(world)
    assert (got["captures"], got["answered"], got["exact"], got["partial"], got["no_answer"]) == (
        4,
        3,
        1,
        1,
        1,
    )
    assert got["models"][0]["task"] == "plate"
    assert got["steps"]["plate"]["n"] == 2


def test_no_period_means_a_week_like_the_list(world: World) -> None:
    capture(world, "new", "2026-12-04T18:00:00Z")
    capture(world, "week-old", "2026-11-30T18:00:00Z")
    capture(world, "too-old", "2026-11-20T18:00:00Z")
    assert summary(world)["captures"] == 2
    assert summary(world, hours="24")["captures"] == 1


def test_it_agrees_with_the_list_on_how_many_passed(world: World) -> None:
    capture(world, "a", "2026-12-04T18:00:00Z")
    capture(world, "b", "2026-12-04T17:00:00Z", match="LAST_3_DIGITS")
    capture(world, "c", "2026-12-04T16:00:00Z", status=VerificationStatus.REJECTED)
    got = summary(world)
    listed = world.call("GET", "/api/edge/check", query={"source": "gate", "backend": "found"})
    body: Any = listed.body
    assert body["total"] == got["exact"] + got["partial"]


def test_the_device_filter_applies_and_the_backend_filter_is_ignored(world: World) -> None:
    capture(world, "a", "2026-12-04T18:00:00Z", device="gate-1")
    capture(
        world, "b", "2026-12-04T17:00:00Z", device="gate-2", status=VerificationStatus.NOT_FOUND
    )
    assert summary(world, device="gate-2")["captures"] == 1
    assert summary(world, backend="found")["captures"] == 2


def test_an_empty_period_answers_with_zeros(world: World) -> None:
    got = summary(world)
    assert (got["captures"], got["models"]) == (0, [])
    assert got["steps"]["whole"] == {"n": 0, "median_ms": None, "p95_ms": None}


@pytest.mark.parametrize(
    "query",
    [
        {"hours": "x"},
        {"hours": "0"},
        {"from": "2026-13-01"},
        {"from": "2026-12-05", "to": "2026-12-01"},
    ],
)
def test_bad_periods_are_refused(world: World, query: dict[str, str]) -> None:
    assert world.call("GET", "/api/edge/passed", query=query).status == 422


def test_only_an_admin_may_read_it(world: World) -> None:
    assert world.call("GET", "/api/edge/passed", token="nope").status in (401, 403)
