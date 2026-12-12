"""A pilot: a release pinned to one gate that may carry a front finder that passed the exam."""

from typing import Any

import pytest
from anpr_core.fakes import (
    FakeUrlSigner,
    MemoryModelRepository,
    MemoryObjectStore,
    MemoryReleaseRepository,
)
from anpr_core.front_exam import FrontExamResult
from anpr_core.models import ModelRecord, ModelStatus
from anpr_core.releases import BUNDLE_TASKS
from anpr_hub.http import HttpError
from anpr_hub.releases_api import ReleaseService
from hub_support import World, build_hub


def api(world: World, *args: Any, **kwargs: Any) -> Any:
    return world.call(*args, **kwargs)


@pytest.fixture
def world() -> World:
    return build_hub()


def _result(*, passed: bool) -> FrontExamResult:
    return FrontExamResult(
        false_fronts=30,
        fixed=25,
        still_accepted=5,
        newly_accepted=0,
        p_value=0.0,
        near_fronts=170,
        lost=0,
        loss_upper_bound=0.017,
        champion_reproduces=1.0,
        rejected_set=40,
        rejected_set_newly_accepted=0,
        decidable=True,
        passed=passed,
        fleet_ready=False,
        still_accepted_upper_bound=0.3,
        reasons=[] if passed else ["too few fixed"],
    )


def _model(
    world: World,
    task: str,
    name: str,
    status: ModelStatus = ModelStatus.CHAMPION,
    exam: FrontExamResult | None = None,
) -> str:
    model_id = f"{task}-{name}"
    uri = f"gs://hub/models/{task}/{model_id}/best.pt"
    world.store.write_bytes(uri, f"weights of {model_id}".encode())
    world.models.save(
        ModelRecord(
            id=model_id,
            task=task,
            parent_id=None,
            dataset_version=None,
            weights_uri=uri,
            created_at="t",
            status=status,
            front_exam=exam,
        )
    )
    return model_id


def _bundle(world: World, front: str | None = None) -> dict[str, str]:
    models = {task: _model(world, task, "a") for task in BUNDLE_TASKS}
    if front:
        models["truck_front"] = front
    return models


def _device(world: World, device_id: str) -> str:
    return str(
        api(world, "POST", "/api/edge/devices", {"id": device_id, "gate": "G"}).body["token"]
    )


def _release(world: World, version: str, models: dict[str, str], **extra: Any) -> Any:
    body = {"version": version, "models": models, **extra}
    created = api(world, "POST", "/api/releases", body)
    if created.status == 201:
        assert api(world, "POST", f"/api/releases/{version}/release").status == 200
    return created


def _offered(world: World, token: str) -> str | None:
    offer = api(world, "GET", "/api/edge/release", token=token).body["release"]
    return None if offer is None else str(offer["version"])


def test_a_passing_candidate_front_finder_can_pilot_on_one_gate(world: World) -> None:
    _device(world, "pilot")
    candidate = _model(world, "truck_front", "new", ModelStatus.CANDIDATE, _result(passed=True))
    created = _release(world, "1.0.0", _bundle(world, candidate), pinned_to=["pilot"])
    assert created.status == 201
    assert created.body["pinned_to"] == ["pilot"]
    assert created.body["is_current"] is False


@pytest.mark.parametrize("exam", [None, _result(passed=False)])
def test_a_candidate_without_a_passing_exam_cannot_pilot(
    world: World, exam: FrontExamResult | None
) -> None:
    _device(world, "pilot")
    candidate = _model(world, "truck_front", "new", ModelStatus.CANDIDATE, exam)
    refused = _release(world, "1.0.0", _bundle(world, candidate), pinned_to=["pilot"])
    assert refused.status == 409
    assert "front exam" in refused.body["error"]


def test_a_passing_candidate_still_cannot_go_to_every_gate(world: World) -> None:
    candidate = _model(world, "truck_front", "new", ModelStatus.CANDIDATE, _result(passed=True))
    refused = _release(world, "1.0.0", _bundle(world, candidate))
    assert refused.status == 409
    assert "only a chosen model" in refused.body["error"]


def test_a_pilot_may_not_carry_a_candidate_for_another_model(world: World) -> None:
    _device(world, "pilot")
    models = _bundle(world)
    models["plate"] = _model(world, "plate", "new", ModelStatus.CANDIDATE, _result(passed=True))
    assert _release(world, "1.0.0", models, pinned_to=["pilot"]).status == 409


def test_a_pilot_on_a_gate_the_hub_does_not_know_is_refused(world: World) -> None:
    refused = _release(world, "1.0.0", _bundle(world), pinned_to=["typo"])
    assert refused.status == 409
    assert "not a gate" in refused.body["error"]
    assert api(world, "GET", "/api/releases").body["items"] == []


def test_a_pilot_cannot_be_checked_when_the_hub_has_no_list_of_gates() -> None:
    service = ReleaseService(
        releases=MemoryReleaseRepository(),
        models=MemoryModelRepository(),
        store=MemoryObjectStore(),
        download_signer=FakeUrlSigner(),
        clock=lambda: "t",
    )
    with pytest.raises(HttpError) as error:
        service._check_pin(["pilot"])
    assert error.value.status == 409


def test_a_pilot_pins_to_one_gate_at_most(world: World) -> None:
    assert _release(world, "1.0.0", _bundle(world), pinned_to=["a", "b"]).status == 422


def test_only_the_pilot_gate_is_offered_the_pilot_and_the_rest_keep_the_fleet_release(
    world: World,
) -> None:
    pilot, other = _device(world, "pilot"), _device(world, "other")
    _release(world, "1.0.0", _bundle(world))
    candidate = _model(world, "truck_front", "new", ModelStatus.CANDIDATE, _result(passed=True))
    assert _release(world, "1.1.0", _bundle(world, candidate), pinned_to=["pilot"]).status == 201
    assert (_offered(world, pilot), _offered(world, other)) == ("1.1.0", "1.0.0")
    current = [
        r["version"] for r in api(world, "GET", "/api/releases").body["items"] if r["is_current"]
    ]
    assert current == ["1.0.0"]


def test_withdrawing_the_pilot_sends_its_gate_back_to_the_fleet_release(world: World) -> None:
    pilot = _device(world, "pilot")
    _release(world, "1.0.0", _bundle(world))
    candidate = _model(world, "truck_front", "new", ModelStatus.CANDIDATE, _result(passed=True))
    _release(world, "1.1.0", _bundle(world, candidate), pinned_to=["pilot"])
    assert api(world, "POST", "/api/releases/1.1.0/withdraw").status == 200
    assert _offered(world, pilot) == "1.0.0"


def test_a_pilot_with_no_fleet_release_offers_the_rest_nothing(world: World) -> None:
    pilot, other = _device(world, "pilot"), _device(world, "other")
    candidate = _model(world, "truck_front", "new", ModelStatus.CANDIDATE, _result(passed=True))
    _release(world, "1.0.0", _bundle(world, candidate), pinned_to=["pilot"])
    assert (_offered(world, pilot), _offered(world, other)) == ("1.0.0", None)


def test_the_heartbeat_names_the_gates_own_release(world: World) -> None:
    pilot, other = _device(world, "pilot"), _device(world, "other")
    _release(world, "1.0.0", _bundle(world))
    candidate = _model(world, "truck_front", "new", ModelStatus.CANDIDATE, _result(passed=True))
    _release(world, "1.1.0", _bundle(world, candidate), pinned_to=["pilot"])
    beat = {"software_version": "1.0.0", "release_version": "1.0.0", "update_status": "x"}
    told = [
        api(world, "POST", "/api/edge/heartbeat", beat, token=t).body["release"]
        for t in (pilot, other)
    ]
    assert told == ["1.1.0", "1.0.0"]
    shown = {d["id"]: d["up_to_date"] for d in api(world, "GET", "/api/edge/devices").body["items"]}
    assert shown == {"pilot": False, "other": True}


def test_a_candidate_that_was_retired_before_the_press_is_refused(world: World) -> None:
    _device(world, "pilot")
    candidate = _model(world, "truck_front", "new", ModelStatus.CANDIDATE, _result(passed=True))
    created = api(
        world,
        "POST",
        "/api/releases",
        {"version": "1.0.0", "models": _bundle(world, candidate), "pinned_to": ["pilot"]},
    )
    assert created.status == 201
    record = world.models.get(candidate)
    assert record is not None
    world.models.save(record.model_copy(update={"status": ModelStatus.RETIRED}))
    assert api(world, "POST", "/api/releases/1.0.0/release").status == 409
