import hashlib
from typing import Any

import pytest
from anpr_core.models import ModelRecord, ModelStatus
from anpr_core.releases import BUNDLE_TASKS, ReleaseStatus
from hub_support import TOKEN, World, build_hub


def api(world: World, *args: Any, **kwargs: Any) -> Any:
    return world.call(*args, **kwargs)


@pytest.fixture
def world() -> World:
    return build_hub()


def _model(world: World, task: str, name: str, status: ModelStatus = ModelStatus.CHAMPION) -> str:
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
        )
    )
    return model_id


def _champions(world: World, name: str = "a") -> dict[str, str]:
    return {task: _model(world, task, name) for task in BUNDLE_TASKS}


def _draft(
    world: World, version: str = "1.0.0", models: dict[str, str] | None = None, **extra: Any
) -> Any:
    body = {"version": version, "notes": "first", "models": models or _champions(world), **extra}
    return api(world, "POST", "/api/releases", body)


def _device(world: World) -> str:
    return str(
        api(world, "POST", "/api/edge/devices", {"id": "gate-01", "gate": "G"}).body["token"]
    )


# --- putting a release together ----------------------------------------------------------------


def test_a_draft_records_each_models_checksum_and_size(world: World) -> None:
    models = _champions(world)
    response = _draft(world, models=models)
    assert response.status == 201
    body = response.body
    assert (body["version"], body["status"], body["is_current"]) == ("1.0.0", "draft", False)
    plate = body["models"]["plate"]
    weights = f"weights of {models['plate']}".encode()
    assert plate["sha256"] == hashlib.sha256(weights).hexdigest()
    assert plate["size_bytes"] == len(weights)
    assert plate["status"] == "champion"
    assert "weights_uri" not in str(body)  # the storage path is not shown


def test_a_release_must_name_exactly_the_bundles_tasks(world: World) -> None:
    models = _champions(world)
    for broken in (
        {k: v for k, v in models.items() if k != "plate"},
        {**models, "surprise": "x-1"},
    ):
        assert _draft(world, models=broken).status == 422
    assert world.releases.list() == []


@pytest.mark.parametrize("version", ["1.0", "v1.0.0", "1.0.0-rc1", "1.0.0.0", "", "../1.0.0"])
def test_a_version_must_be_three_numbers(world: World, version: str) -> None:
    assert _draft(world, version=version).status == 422


def test_a_model_must_exist_and_be_of_the_right_task(world: World) -> None:
    models = _champions(world)
    assert _draft(world, models={**models, "plate": "plate-ghost"}).status == 404
    assert _draft(world, models={**models, "plate": models["truck_front"]}).status == 422


@pytest.mark.parametrize("status", [ModelStatus.CANDIDATE, ModelStatus.RETIRED])
def test_only_a_champion_can_be_released(world: World, status: ModelStatus) -> None:
    models = _champions(world)
    models["plate_digits"] = _model(world, "plate_digits", "weak", status)
    refused = _draft(world, models=models)
    assert refused.status == 409
    assert "only a chosen model can be released" in refused.body["error"]
    advice = "Put it back in use" if status is ModelStatus.RETIRED else "Promote it"
    assert advice in refused.body["error"]
    assert ("was replaced" in refused.body["error"]) is (status is ModelStatus.RETIRED)


def test_a_model_whose_file_has_gone_cannot_be_released(world: World) -> None:
    models = _champions(world)
    del world.store.files[f"gs://hub/models/plate/{models['plate']}/best.pt"]
    refused = _draft(world, models=models)
    assert refused.status == 409
    assert "missing from storage" in refused.body["error"]


def test_a_new_version_must_be_higher_than_every_earlier_one(world: World) -> None:
    assert _draft(world, "1.2.0").status == 201
    for version in ("1.2.0", "1.1.9", "1.0.0"):
        assert _draft(world, version).status == 409
    assert (
        _draft(world, "1.10.0").status == 201
    )  # 1.10 is higher than 1.2, though it sorts lower as text
    assert _draft(world, "1.9.0").status == 409


def test_only_the_dashboard_token_can_manage_releases(world: World) -> None:
    device = _device(world)
    for token in (None, "wrong", device):
        assert api(world, "GET", "/api/releases", token=token).status == 401
        assert api(world, "POST", "/api/releases", {}, token=token).status == 401
        assert api(world, "POST", "/api/releases/1.0.0/release", token=token).status == 401
        assert api(world, "POST", "/api/releases/1.0.0/withdraw", token=token).status == 401


# --- releasing and withdrawing -----------------------------------------------------------------


def test_releasing_a_draft_makes_it_the_current_release(world: World) -> None:
    _draft(world)
    response = api(world, "POST", "/api/releases/1.0.0/release")
    assert response.status == 200
    assert (response.body["status"], response.body["is_current"]) == ("released", True)
    assert response.body["released_at"] is not None
    listed = api(world, "GET", "/api/releases").body["items"]
    assert [(r["version"], r["is_current"]) for r in listed] == [("1.0.0", True)]


def test_a_release_can_only_be_released_once_and_only_from_a_draft(world: World) -> None:
    _draft(world)
    api(world, "POST", "/api/releases/1.0.0/release")
    assert api(world, "POST", "/api/releases/1.0.0/release").status == 409
    assert api(world, "POST", "/api/releases/9.9.9/release").status == 404


def test_a_draft_goes_stale_when_a_newer_champion_replaces_one_of_its_models(world: World) -> None:
    models = _champions(world)
    _draft(world, models=models)
    old = world.models.get(models["plate"])
    assert old is not None
    world.models.save(old.model_copy(update={"status": ModelStatus.RETIRED}))
    refused = api(world, "POST", "/api/releases/1.0.0/release")
    assert refused.status == 409
    assert "was replaced" in refused.body["error"]
    stored = world.releases.get("1.0.0")
    assert stored is not None
    assert stored.status is ReleaseStatus.DRAFT


def test_the_newest_release_is_current_and_withdrawing_it_restores_the_previous(
    world: World,
) -> None:
    _draft(world, "1.0.0")
    api(world, "POST", "/api/releases/1.0.0/release")
    world.now = "2026-12-05T21:00:00Z"
    _draft(world, "1.1.0", models=_champions(world, "b"))
    api(world, "POST", "/api/releases/1.1.0/release")
    current = [
        r["version"] for r in api(world, "GET", "/api/releases").body["items"] if r["is_current"]
    ]
    assert current == ["1.1.0"]
    withdrawn = api(world, "POST", "/api/releases/1.1.0/withdraw")
    assert withdrawn.status == 200
    assert withdrawn.body["status"] == "withdrawn"
    current = [
        r["version"] for r in api(world, "GET", "/api/releases").body["items"] if r["is_current"]
    ]
    assert current == ["1.0.0"]
    assert api(world, "POST", "/api/releases/1.1.0/withdraw").status == 409
    assert api(world, "POST", "/api/releases/7.7.7/withdraw").status == 404


def test_a_draft_can_be_withdrawn_before_it_is_ever_released(world: World) -> None:
    _draft(world)
    assert api(world, "POST", "/api/releases/1.0.0/withdraw").status == 200
    assert api(world, "POST", "/api/releases/1.0.0/release").status == 409


def test_a_listed_model_shows_when_it_has_since_been_retired(world: World) -> None:
    models = _champions(world)
    _draft(world, models=models)
    old = world.models.get(models["plate"])
    assert old is not None
    world.models.save(old.model_copy(update={"status": ModelStatus.RETIRED}))
    shown = api(world, "GET", "/api/releases").body["items"][0]["models"]["plate"]
    assert shown["status"] == "retired"
    world.models.save(old.model_copy(update={"id": "x"}))
    del world.models._models[models["plate"]]
    gone = api(world, "GET", "/api/releases").body["items"][0]["models"]["plate"]
    assert gone["status"] is None


# --- the offer to a gate device ----------------------------------------------------------------


def test_a_device_is_offered_nothing_until_something_is_released(world: World) -> None:
    token = _device(world)
    assert api(world, "GET", "/api/edge/release", token=token).body == {"release": None}
    _draft(world)
    assert api(world, "GET", "/api/edge/release", token=token).body == {
        "release": None
    }  # a draft is not offered


def test_a_device_is_offered_signed_links_and_checksums_but_never_storage_paths(
    world: World,
) -> None:
    token = _device(world)
    models = _champions(world)
    _draft(world, models=models)
    api(world, "POST", "/api/releases/1.0.0/release")
    offer = api(world, "GET", "/api/edge/release", token=token).body["release"]
    assert (offer["version"], offer["notes"]) == ("1.0.0", "first")
    assert set(offer["models"]) == set(BUNDLE_TASKS)
    plate = offer["models"]["plate"]
    assert plate["url"] == f"https://signed.example/hub/models/plate/{models['plate']}/best.pt"
    assert plate["sha256"] == hashlib.sha256(f"weights of {models['plate']}".encode()).hexdigest()
    assert plate["model_id"] == models["plate"]
    assert "gs://" not in str(offer)


def test_the_offer_needs_a_device_login_and_a_withdrawn_release_is_not_offered(
    world: World,
) -> None:
    token = _device(world)
    for bad in (None, "wrong", TOKEN):
        assert api(world, "GET", "/api/edge/release", token=bad).status == 401
    _draft(world)
    api(world, "POST", "/api/releases/1.0.0/release")
    api(world, "POST", "/api/releases/1.0.0/withdraw")
    assert api(world, "GET", "/api/edge/release", token=token).body == {"release": None}


# --- devices and the release ---------------------------------------------------------------------


def test_the_heartbeat_names_the_release_to_run_and_the_dashboard_shows_who_is_behind(
    world: World,
) -> None:
    token = _device(world)
    beat = {
        "software_version": "1.0.0",
        "release_version": "1.0.0",
        "update_status": "running 1.0.0",
    }
    assert api(world, "POST", "/api/edge/heartbeat", beat, token=token).body["release"] is None
    shown = api(world, "GET", "/api/edge/devices").body["items"][0]
    assert shown["up_to_date"] is None  # nothing released yet
    assert (shown["release_version"], shown["update_status"]) == ("1.0.0", "running 1.0.0")
    _draft(world, "1.1.0")
    api(world, "POST", "/api/releases/1.1.0/release")
    told = api(world, "POST", "/api/edge/heartbeat", beat, token=token).body["release"]
    assert told == "1.1.0"
    assert api(world, "GET", "/api/edge/devices").body["items"][0]["up_to_date"] is False
    beat["release_version"] = "1.1.0"
    api(world, "POST", "/api/edge/heartbeat", beat, token=token)
    assert api(world, "GET", "/api/edge/devices").body["items"][0]["up_to_date"] is True


def test_an_event_remembers_which_release_judged_it(world: World) -> None:
    token = _device(world)
    event = {
        "id": "e1",
        "camera_id": "c",
        "captured_at": "2026-12-04T19:59:00Z",
        "decision": "no_plate",
        "release_version": "1.2.3",
    }
    assert api(world, "POST", "/api/edge/events", event, token=token).status == 201
    assert api(world, "GET", "/api/edge/events").body["items"][0]["release_version"] == "1.2.3"
    long = {**event, "id": "e2", "release_version": "1" * 40}
    assert api(world, "POST", "/api/edge/events", long, token=token).status == 422
