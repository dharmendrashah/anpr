"""GET /api/edge/analytics: daily counts in Oman time, filters, twins, limits."""

from typing import Any

import anpr_hub.analytics_api as analytics_api
import pytest
from anpr_core.edge import (
    EdgeDecision,
    EdgeDevice,
    EdgeEvent,
    Verification,
    VerificationStatus,
)
from hub_support import World, build_hub

# The hub's clock is 2026-12-04 20:00 UTC, which is 00:00 on 5 December in Oman.
S = VerificationStatus


@pytest.fixture
def world() -> World:
    return build_hub()


def save(
    world: World,
    event_id: str,
    at: str,
    *,
    status: VerificationStatus | None = None,
    camera: str = "cam1",
    device: str = "gate-1",
    gate: str = "WB01",
    digits: str | None = "1871",
    decision: EdgeDecision = EdgeDecision.READ,
    **more: Any,
) -> None:
    world.events.save(
        EdgeEvent(
            id=event_id,
            device_id=device,
            gate=gate,
            camera_id=camera,
            captured_at=at,
            decision=decision,
            digits=digits if decision is EdgeDecision.READ else None,
            verification=None if status is None else Verification(status=status),
            **more,
        )
    )


def device(world: World, device_id: str, gate: str, cameras: list[str], seen: str | None) -> None:
    world.devices.save(
        EdgeDevice(
            id=device_id,
            gate=gate,
            created_at="2026-12-01T00:00:00Z",
            token_hash="x",
            last_seen_at=seen,
            camera_status=dict.fromkeys(cameras, "ok"),
        )
    )


def get(world: World, **query: str) -> Any:
    reply = world.call("GET", "/api/edge/analytics", query=query)
    assert reply.status == 200, reply.body
    return reply.body


def refused(world: World, **query: str) -> str:
    reply = world.call("GET", "/api/edge/analytics", query=query)
    assert reply.status == 422, reply.body
    return str(reply.body)


def test_it_needs_the_admin_token(world: World) -> None:
    assert world.call("GET", "/api/edge/analytics", token=None).status == 401
    assert world.call("GET", "/api/edge/analytics", token="wrong").status in (401, 403)


def test_the_default_is_seven_complete_days_plus_today_with_an_empty_slot_for_quiet_days(
    world: World,
) -> None:
    save(world, "a", "2026-12-04T10:00:00Z", status=S.VERIFIED)
    body = get(world)
    days = [b["start"] for b in body["buckets"]]
    assert days == [f"2026-11-{d}" for d in (28, 29, 30)] + [f"2026-12-0{d}" for d in range(1, 6)]
    assert len(days) == 8
    by_start = {b["start"]: b for b in body["buckets"]}
    assert by_start["2026-12-04"]["confirmed"] == 1
    assert by_start["2026-12-03"]["seen"] == 0
    assert by_start["2026-12-05"]["partial"] is True
    assert by_start["2026-12-04"]["partial"] is False
    assert body["zone"] == "Asia/Muscat"
    assert body["grain"] == "day"


def test_days_are_oman_days_at_the_edges(world: World) -> None:
    save(world, "late", "2026-12-04T19:59:59Z", digits="1")  # Oman 4 Dec
    save(world, "next", "2026-12-04T20:00:00Z", digits="2")  # Oman 5 Dec
    body = get(world, range="7d")
    by_start = {b["start"]: b["seen"] for b in body["buckets"]}
    assert by_start["2026-12-04"] == 1
    assert by_start["2026-12-05"] == 1
    assert body["totals"]["seen"] == 2


def test_totals_equal_the_sum_of_the_buckets(world: World) -> None:
    for n, status in enumerate([S.VERIFIED, S.VERIFIED, S.NOT_FOUND, S.REJECTED, S.ERROR, None]):
        save(world, f"e{n}", f"2026-12-0{1 + n % 3}T10:00:00Z", status=status, digits=str(n))
    save(world, "h", "2026-12-02T11:00:00Z", decision=EdgeDecision.HELD)
    save(world, "n", "2026-12-02T12:00:00Z", decision=EdgeDecision.NO_PLATE)
    body = get(world, range="7d")
    for field in body["totals"]:
        assert body["totals"][field] == sum(b[field] for b in body["buckets"]), field
    assert body["totals"]["seen"] == 8


def test_from_and_to_are_inclusive_oman_dates(world: World) -> None:
    save(world, "a", "2026-12-02T10:00:00Z")
    save(world, "b", "2026-12-03T10:00:00Z", digits="2")
    body = get(world, **{"from": "2026-12-02", "to": "2026-12-03"})
    assert [b["start"] for b in body["buckets"]] == ["2026-12-02", "2026-12-03"]
    assert body["totals"]["seen"] == 2
    assert (body["first_day"], body["last_day"]) == ("2026-12-02", "2026-12-03")


def test_from_alone_runs_to_today_and_range_wins_over_dates(world: World) -> None:
    assert get(world, **{"from": "2026-12-03"})["last_day"] == "2026-12-05"
    body = get(world, range="30d", **{"from": "2026-12-04", "to": "2026-12-04"})
    assert len(body["buckets"]) == 31


def test_up_to_ninety_complete_days_plus_today_are_one_bar_each(world: World) -> None:
    body = get(world, range="90d")
    assert (body["grain"], len(body["buckets"])) == ("day", 91)
    body = get(world, **{"from": "2026-09-06", "to": "2026-12-05"})
    assert (body["grain"], len(body["buckets"])) == ("day", 91)


def test_a_longer_range_is_counted_by_week_with_monday_first(world: World) -> None:
    save(world, "mon", "2026-11-29T20:00:00Z")  # Oman Mon 30 Nov
    save(world, "sun", "2026-11-29T19:59:59Z", digits="2")  # Oman Sun 29 Nov
    body = get(world, **{"from": "2026-09-05", "to": "2026-12-05"})
    assert body["grain"] == "week"
    starts = [b["start"] for b in body["buckets"]]
    assert starts[0] == "2026-09-05"  # a Saturday: the first week is cut short
    assert starts[1] == "2026-09-07"
    assert starts[-1] == "2026-11-30"
    by_start = {b["start"]: b for b in body["buckets"]}
    assert by_start["2026-11-30"]["seen"] == 1
    assert by_start["2026-11-23"]["seen"] == 1
    assert by_start["2026-11-30"]["end"] == "2026-12-05"
    assert by_start["2026-09-05"]["partial"] is True
    assert by_start["2026-11-30"]["partial"] is True  # it holds today
    assert by_start["2026-09-07"]["partial"] is False
    assert body["totals"]["seen"] == sum(b["seen"] for b in body["buckets"]) == 2


def test_a_range_beyond_two_years_is_counted_by_month(world: World) -> None:
    save(world, "a", "2026-11-20T10:00:00Z")
    body = get(world, **{"from": "2024-12-01", "to": "2026-12-05"})
    assert body["grain"] == "month"
    by_start = {b["start"]: b for b in body["buckets"]}
    assert by_start["2026-11-01"]["seen"] == 1
    assert (by_start["2026-11-01"]["end"], by_start["2026-11-01"]["partial"]) == (
        "2026-11-30",
        False,
    )
    assert (by_start["2026-12-01"]["end"], by_start["2026-12-01"]["partial"]) == (
        "2026-12-05",
        True,
    )


def test_a_month_bucket_equals_the_sum_of_its_days(world: World) -> None:
    for n in range(1, 6):
        save(world, f"e{n}", f"2026-11-{10 + n}T10:00:00Z", digits=str(n), status=S.VERIFIED)
    months = get(world, **{"from": "2024-12-01", "to": "2026-12-05"})
    days = get(world, **{"from": "2026-11-01", "to": "2026-11-30"})
    nov = next(b for b in months["buckets"] if b["start"] == "2026-11-01")
    for field in days["totals"]:
        assert nov[field] == days["totals"][field], field


def test_all_starts_at_the_first_capture(world: World) -> None:
    save(world, "old", "2026-11-20T10:00:00Z")
    body = get(world, range="all")
    assert body["first_day"] == "2026-11-20"
    assert body["buckets"][-1]["start"] == "2026-12-05"


def test_all_over_a_long_history_switches_to_weeks(world: World) -> None:
    save(world, "old", "2026-02-02T10:00:00Z")  # a Monday
    body = get(world, range="all")
    assert (body["grain"], body["first_day"]) == ("week", "2026-02-02")


def test_all_with_no_captures_is_just_today(world: World) -> None:
    body = get(world, range="all")
    assert [b["start"] for b in body["buckets"]] == ["2026-12-05"]


@pytest.mark.parametrize(
    "query",
    [
        {"range": "year"},
        {"to": "2026-12-01"},
        {"from": "2026-12-03", "to": "2026-12-01"},
        {"from": "yesterday"},
        {"from": "2010-01-01"},  # over ten years
        {"split": "colour"},
        {"backend": "problem"},
        {"backend": "skipped"},
        {"backend": "none"},
        {"twins": "maybe"},
        {"version": "two"},
    ],
)
def test_bad_requests_are_refused(world: World, query: dict[str, str]) -> None:
    refused(world, **query)


def test_backend_narrows_to_read_vehicles_with_that_answer(world: World) -> None:
    save(world, "ok", "2026-12-04T10:00:00Z", status=S.VERIFIED, digits="1")
    save(world, "nf", "2026-12-04T10:01:00Z", status=S.NOT_FOUND, digits="2")
    save(world, "held", "2026-12-04T10:02:00Z", decision=EdgeDecision.HELD)
    body = get(world, backend="found")
    assert body["totals"]["seen"] == 1
    assert body["totals"]["confirmed"] == 1
    assert get(world, backend="unasked")["totals"]["seen"] == 0


def test_gate_camera_version_and_release_narrow_the_counts(world: World) -> None:
    save(
        world, "a", "2026-12-04T10:00:00Z", digits="1", settings_version=1, release_version="1.2.0"
    )
    save(
        world, "b", "2026-12-04T10:01:00Z", digits="2", settings_version=2, release_version="1.3.0"
    )
    save(
        world, "c", "2026-12-04T10:02:00Z", digits="3", camera="cam2", device="gate-2", gate="WB02"
    )
    assert get(world, gate="gate-1")["totals"]["seen"] == 2
    assert get(world, gate="gate-1", camera="cam1")["totals"]["seen"] == 2
    assert get(world, camera="cam2")["totals"]["seen"] == 1
    assert get(world, version="2")["totals"]["seen"] == 1
    assert get(world, version="none")["totals"]["seen"] == 1
    assert get(world, release="1.3.0")["totals"]["seen"] == 1
    assert get(world, release="none")["totals"]["seen"] == 1


def test_twins_are_hidden_by_default_and_counted_on_request(world: World) -> None:
    save(world, "first", "2026-12-04T10:00:00Z", camera="cam1")
    save(world, "twin", "2026-12-04T10:00:30Z", camera="cam2")  # same plate, other camera, 30 s on
    assert get(world)["totals"]["seen"] == 1
    assert get(world, twins="show")["totals"]["seen"] == 2


def test_the_day_strip_counts_today_and_yesterday_with_the_same_filters(world: World) -> None:
    save(world, "y", "2026-12-04T10:00:00Z", digits="1", status=S.VERIFIED)
    save(world, "t1", "2026-12-04T20:30:00Z", digits="2")
    save(world, "t2", "2026-12-04T21:30:00Z", digits="3", status=S.VERIFIED)
    save(world, "other", "2026-12-04T21:00:00Z", digits="4", device="gate-2", gate="WB02")
    body = get(world, gate="gate-1", range="30d")
    assert body["today"]["today"]["seen"] == 2
    assert body["today"]["today"]["confirmed"] == 1
    assert body["today"]["yesterday"]["seen"] == 1
    assert body["today"]["now"] == "2026-12-04T20:00:00Z"
    assert body["strip_unavailable"] is False


def test_the_strip_ignores_the_range_but_not_the_filters(world: World) -> None:
    save(world, "t", "2026-12-04T20:30:00Z")
    assert get(world, range="30d")["today"]["today"]["seen"] == 1
    assert get(world, **{"from": "2026-11-01", "to": "2026-11-02"})["today"]["today"]["seen"] == 1


def test_cameras_come_from_the_device_and_the_captures_with_their_last_capture(
    world: World,
) -> None:
    device(world, "gate-1", "WB01", ["cam1", "cam2"], "2026-12-04T19:59:00Z")
    device(world, "gate-2", "WB02", ["cam1"], None)
    save(world, "a", "2026-12-04T10:00:00Z")
    save(world, "b", "2026-12-04T12:00:00Z", digits="9")
    save(world, "z", "2026-12-04T09:00:00Z", digits="8", camera="cam3")  # not configured, seen
    save(world, "old", "2026-11-01T09:00:00Z", digits="7", device="gate-2", gate="WB02")
    rows = {(c["device_id"], c["camera_id"]): c for c in get(world)["cameras"]}
    assert set(rows) == {
        ("gate-1", "cam1"),
        ("gate-1", "cam2"),
        ("gate-1", "cam3"),
        ("gate-2", "cam1"),
    }
    assert rows[("gate-1", "cam1")]["last_capture_at"] == "2026-12-04T12:00:00Z"
    assert rows[("gate-1", "cam2")]["last_capture_at"] is None
    assert rows[("gate-1", "cam1")]["online"] is True
    assert rows[("gate-2", "cam1")]["online"] is False
    assert rows[("gate-2", "cam1")]["last_capture_at"] is None  # older than the strip's week


def test_the_cameras_list_follows_the_gate_and_camera_filters(world: World) -> None:
    device(world, "gate-1", "WB01", ["cam1", "cam2"], None)
    device(world, "gate-2", "WB02", ["cam1"], None)
    assert [c["camera_id"] for c in get(world, gate="gate-1", camera="cam2")["cameras"]] == ["cam2"]
    assert {c["device_id"] for c in get(world, gate="gate-2")["cameras"]} == {"gate-2"}


def test_a_camera_whose_captures_are_all_twins_still_shows_its_last_capture(world: World) -> None:
    device(world, "gate-1", "WB01", ["cam1", "cam2"], None)
    save(world, "first", "2026-12-04T10:00:00Z", camera="cam1")
    save(world, "twin", "2026-12-04T10:00:30Z", camera="cam2")
    rows = {c["camera_id"]: c for c in get(world)["cameras"]}
    assert rows["cam2"]["last_capture_at"] == "2026-12-04T10:00:30Z"


def test_a_range_with_too_many_captures_is_refused_with_a_message(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(analytics_api, "EVENT_CAP", 2)
    monkeypatch.setattr("anpr_hub.edge_api.EVENT_CAP", 2)
    for n in range(3):
        save(world, f"e{n}", f"2026-12-04T10:0{n}:00Z", digits=str(n))
    assert "choose fewer days" in refused(world)
    assert world.call("GET", "/api/edge/events", query={"view": "all"}).status == 422


def test_the_strip_gives_up_alone_when_only_the_week_is_too_big(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    # 4 old captures fit in the main read of two days; the week holds more than the cap
    for n in range(3):
        save(world, f"w{n}", f"2026-11-30T10:0{n}:00Z", digits=str(n))
    save(world, "t", "2026-12-04T10:00:00Z", digits="9")
    monkeypatch.setattr(analytics_api, "EVENT_CAP", 2)
    body = get(world, **{"from": "2026-12-04", "to": "2026-12-04"})
    assert body["strip_unavailable"] is True
    assert body["totals"]["seen"] == 1
    assert body["cameras"] == []


def test_the_list_accepts_a_window_the_old_limit_refused(world: World) -> None:
    save(world, "a", "2026-12-04T10:00:00Z")
    reply = world.call("GET", "/api/edge/events", query={"view": "all", "hours": "24000"})
    assert reply.status == 200
    assert world.call("GET", "/api/edge/events", query={"hours": "90000"}).status == 422


def test_the_stats_page_keeps_its_ninety_day_limit(world: World) -> None:
    assert world.call("GET", "/api/edge/stats", query={"hours": "2160"}).status == 200
    assert world.call("GET", "/api/edge/stats", query={"hours": "2161"}).status == 422


def _mixed(world: World) -> None:
    device(world, "gate-1", "WB01", ["cam1", "cam2"], None)
    device(world, "gate-2", "WB02", ["cam1"], None)
    save(
        world,
        "a",
        "2026-12-04T10:00:00Z",
        status=S.VERIFIED,
        settings_version=2,
        release_version="1.3.0",
    )
    save(
        world,
        "b",
        "2026-12-04T10:05:00Z",
        status=S.VERIFIED,
        digits="2",
        settings_version=2,
        release_version="1.3.0",
    )
    save(
        world,
        "c",
        "2026-12-04T10:10:00Z",
        status=S.NOT_FOUND,
        digits="3",
        camera="cam2",
        settings_version=1,
    )
    save(
        world,
        "d",
        "2026-12-04T10:15:00Z",
        digits="4",
        device="gate-2",
        gate="WB02",
        release_version="1.2.0",
    )
    save(
        world, "h", "2026-12-04T10:20:00Z", decision=EdgeDecision.HELD, device="gate-2", gate="WB02"
    )


def _groups(world: World, split: str, **query: str) -> dict[str, Any]:
    body = get(world, split=split, **query)
    return {g["label"]: g for g in body["groups"]}


def test_without_a_split_there_are_no_groups(world: World) -> None:
    _mixed(world)
    assert get(world)["groups"] == []
    assert get(world, split="none")["groups"] == []


def test_split_by_gate_ranks_by_plates_read_and_says_how_to_open_each(world: World) -> None:
    _mixed(world)
    body = get(world, split="gate")
    assert [g["label"] for g in body["groups"]] == ["WB01", "WB02"]
    first, second = body["groups"]
    assert (first["read"], first["confirmed"], first["not_found"]) == (3, 2, 1)
    assert (second["seen"], second["read"], second["held"], second["unasked"]) == (2, 1, 1, 1)
    assert first["filter"] == {"gate": "gate-1"}
    assert body["totals"]["seen"] == sum(g["seen"] for g in body["groups"])


def test_split_by_camera_names_gate_and_camera(world: World) -> None:
    _mixed(world)
    groups = _groups(world, "camera")
    assert set(groups) == {"WB01 / cam1", "WB01 / cam2", "WB02 / cam1"}
    assert groups["WB01 / cam2"]["filter"] == {"gate": "gate-1", "camera": "cam2"}
    assert groups["WB01 / cam2"]["key"] == "gate-1/cam2"


def test_split_by_version_keeps_each_cameras_versions_apart_and_collects_the_unknown(
    world: World,
) -> None:
    _mixed(world)
    groups = _groups(world, "version")
    assert set(groups) == {"WB01 / cam1 v2", "WB01 / cam2 v1", "Unknown"}
    assert groups["WB01 / cam1 v2"]["filter"] == {
        "gate": "gate-1",
        "camera": "cam1",
        "version": "2",
    }
    assert groups["Unknown"]["filter"] == {"version": "none"}
    assert groups["Unknown"]["seen"] == 2


def test_split_by_release_collects_the_unknown(world: World) -> None:
    _mixed(world)
    groups = _groups(world, "release")
    assert set(groups) == {"1.3.0", "1.2.0", "Unknown"}
    assert groups["1.3.0"]["read"] == 2
    assert groups["Unknown"]["filter"] == {"release": "none"}


def test_a_split_respects_the_other_filters(world: World) -> None:
    _mixed(world)
    groups = _groups(world, "gate", backend="found")
    assert set(groups) == {"WB01"}
    assert groups["WB01"]["seen"] == 2


def test_a_split_works_over_weeks_too(world: World) -> None:
    _mixed(world)
    body = get(world, split="gate", **{"from": "2026-09-05", "to": "2026-12-05"})
    assert body["grain"] == "week"
    assert [g["label"] for g in body["groups"]] == ["WB01", "WB02"]


def test_a_gate_the_hub_does_not_know_is_labelled_with_its_id(world: World) -> None:
    save(world, "x", "2026-12-04T10:00:00Z", device="gate-gone")
    assert set(_groups(world, "gate")) == {"gate-gone"}
