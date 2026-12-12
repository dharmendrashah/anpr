"""Training starts by itself once enough checked pictures wait, and never twice at once."""

from datetime import timedelta
from typing import Any

import pytest
from anpr_core.auto_train import AutoTrainRule
from anpr_core.jobs import JobKind, JobRecord, JobStatus
from anpr_core.records import ImageRecord, ReviewStatus
from anpr_gcp.compute import LaunchError
from hub_support import World, build_hub
from test_api import REVIEW_BODY as BODY

RULE = AutoTrainRule(min_waiting=3, cooldown=timedelta(hours=24))


def _checked(name: str, **changes: object) -> ImageRecord:
    record = ImageRecord(
        id=name,
        uri=f"gs://hub/images/{name}.jpg",
        width=100,
        height=50,
        device="d",
        group=name,
        status=ReviewStatus.PROPOSED,
    )
    return record.model_copy(update=changes)


def _seed(world: World, count: int) -> None:
    for number in range(count):
        world.records.save(_checked(f"p{number}"))


def _review(world: World, name: str) -> int:
    return world.call("PUT", f"/api/images/{name}/review", BODY).status


def world_body(hub: World) -> Any:
    return hub.call("GET", "/api/edge/training-tally").body


def _train_jobs(world: World) -> list[JobRecord]:
    return [j for j in world.jobs.list() if j.kind is JobKind.TRAIN]


@pytest.fixture
def world() -> World:
    return build_hub(auto_train=RULE)


def test_nothing_starts_below_the_threshold(world: World) -> None:
    _seed(world, 3)
    assert _review(world, "p0") == 200
    assert _review(world, "p1") == 200
    assert _train_jobs(world) == []


def test_the_review_that_reaches_the_threshold_starts_both_finders(world: World) -> None:
    _seed(world, 3)
    for name in ("p0", "p1", "p2"):
        assert _review(world, name) == 200
        world.mono += 1000
    tasks = sorted(str(j.params["task"]) for j in _train_jobs(world))
    assert tasks == ["plate", "truck_front"]
    assert all("by itself" in j.message for j in _train_jobs(world))
    assert len(world.launched) == 3  # the two finders and the digit reader


def test_the_digit_reader_starts_with_the_finders_and_never_chooses_itself() -> None:
    hub = build_hub(auto_train=RULE, auto_promote=True)
    _start_both(hub)
    digits = [j for j in hub.jobs.list() if j.kind is JobKind.TRAIN_DIGITS]
    assert len(digits) == 1
    assert "by itself" in digits[0].message
    assert "auto_promote" not in digits[0].params


def test_a_running_digit_reader_run_is_not_started_twice(world: World) -> None:
    world.jobs.save(
        JobRecord(
            id="digits",
            kind=JobKind.TRAIN_DIGITS,
            status=JobStatus.RUNNING,
            created_at=world.now,
            started_at=world.now,
        )
    )
    _seed(world, 3)
    for name in ("p0", "p1", "p2"):
        assert _review(world, name) == 200
        world.mono += 1000
    assert [j for j in world.jobs.list() if j.kind is JobKind.TRAIN_DIGITS] == [
        world.jobs.get("digits")
    ]
    assert len(_train_jobs(world)) == 2


def test_a_second_start_waits_for_the_cooldown(world: World) -> None:
    _seed(world, 9)
    for name in ("p0", "p1", "p2"):
        _review(world, name)
        world.mono += 1000
    assert len(_train_jobs(world)) == 2
    for job in world.jobs.list():
        world.jobs.save(job.model_copy(update={"status": JobStatus.SUCCEEDED}))
    world.now = "2026-12-04T21:00:00Z"
    for name in ("p3", "p4", "p5"):
        _review(world, name)
        world.mono += 1000
    assert len(_train_jobs(world)) == 2  # one hour on: inside the cooldown
    world.now = "2026-12-05T21:00:00Z"
    for name in ("p6", "p7", "p8"):
        _review(world, name)
        world.mono += 1000
    assert len(_train_jobs(world)) == 4


def test_a_digit_reader_run_neither_resets_the_waiting_count_nor_starts_the_cooldown(
    world: World,
) -> None:
    _seed(world, 3)
    world.jobs.save(
        JobRecord(
            id="digits",
            kind=JobKind.TRAIN_DIGITS,
            status=JobStatus.SUCCEEDED,
            created_at="2026-12-04T20:00:00Z",
            started_at="2026-12-04T20:00:00Z",
        )
    )
    world.now = "2026-12-04T20:30:00Z"
    for name in ("p0", "p1", "p2"):
        _review(world, name)
        world.mono += 1000
    assert len(_train_jobs(world)) == 2


def test_it_is_checked_at_most_every_five_minutes(world: World) -> None:
    _seed(world, 3)
    _review(world, "p0")
    _review(world, "p1")
    _review(world, "p2")
    assert _train_jobs(world) == []  # the third review came inside the window
    world.mono += 301
    world.call("PUT", "/api/images/p0/review", BODY)
    assert len(_train_jobs(world)) == 2


def test_golden_and_exam_pictures_do_not_count(world: World) -> None:
    _seed(world, 2)
    for name, kind in (("g", "golden"), ("e", "exam")):
        world.records.save(
            _checked(name, status=ReviewStatus.REVIEWED, reviewed_at=world.now, **{kind: True})
        )
    _review(world, "p0")
    _review(world, "p1")
    assert _train_jobs(world) == []


def test_a_failed_review_never_starts_anything(world: World) -> None:
    _seed(world, 3)
    assert world.call("PUT", "/api/images/nope/review", BODY).status == 404
    assert _train_jobs(world) == []


def test_a_launch_failure_does_not_fail_the_review(world: World) -> None:
    _seed(world, 3)
    world.launch_error = LaunchError("no spot capacity")
    for name in ("p0", "p1", "p2"):
        assert _review(world, name) == 200
        world.mono += 1000


def test_without_a_rule_nothing_starts() -> None:
    plain = build_hub()
    _seed(plain, 5)
    for number in range(5):
        _review(plain, f"p{number}")
        plain.mono += 1000
    assert _train_jobs(plain) == []


def test_the_tally_tells_the_dashboard_the_rule_in_use(world: World) -> None:
    def shown(hub: World) -> object:
        return world_body(hub)["auto_train_min"]

    assert shown(world) == 3
    assert shown(build_hub()) is None
    assert shown(build_hub(auto_train=AutoTrainRule(0, timedelta(0)))) is None


def _first_job_params(world: World) -> dict[str, Any]:
    return dict(_train_jobs(world)[0].params)


def _start_both(hub: World) -> None:
    _seed(hub, 3)
    for name in ("p0", "p1", "p2"):
        assert _review(hub, name) == 200
        hub.mono += 1000


def test_a_run_the_hub_starts_asks_to_choose_itself_only_when_the_switch_is_on() -> None:
    on = build_hub(auto_train=RULE, auto_promote=True)
    off = build_hub(auto_train=RULE)
    _start_both(on)
    _start_both(off)
    plate_on = next(j for j in _train_jobs(on) if j.params["task"] == "plate")
    plate_off = next(j for j in _train_jobs(off) if j.params["task"] == "plate")
    assert plate_on.params["auto_promote"] is True
    assert "auto_promote" not in plate_off.params  # an older worker never sees the field


def test_the_front_finder_never_chooses_itself_even_with_the_switch_on() -> None:
    hub = build_hub(auto_train=RULE, auto_promote=True)
    _start_both(hub)
    front = next(j for j in _train_jobs(hub) if j.params["task"] == "truck_front")
    assert "auto_promote" not in front.params


def test_a_person_cannot_switch_it_on_for_one_run(world: World) -> None:
    body = {"kind": "train", "params": {"task": "plate", "auto_promote": True}}
    assert world.call("POST", "/api/jobs", body).status == 201
    assert "auto_promote" not in _first_job_params(world)


def test_a_person_started_run_follows_the_switch() -> None:
    hub = build_hub(auto_promote=True)
    assert (
        hub.call("POST", "/api/jobs", {"kind": "train", "params": {"task": "plate"}}).status == 201
    )
    assert _first_job_params(hub)["auto_promote"] is True
