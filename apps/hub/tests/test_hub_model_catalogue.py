from typing import Any

import pytest
from anpr_core.gate import Metrics
from anpr_core.models import ModelRecord, ModelStatus
from anpr_core.releases import BUNDLE_TASKS
from hub_support import World, build_hub


@pytest.fixture
def world() -> World:
    return build_hub()


def _save(
    world: World,
    task: str,
    name: str,
    status: ModelStatus = ModelStatus.CHAMPION,
    *,
    score: float | None = None,
    created_at: str = "2026-12-01",
) -> str:
    model_id = f"{task}-{name}"
    uri = f"gs://hub/models/{task}/{model_id}/best.pt"
    world.store.write_bytes(uri, model_id.encode())
    metrics = (
        None
        if score is None
        else Metrics(
            golden_version="g1",
            images=200,
            map50=0.95,
            map50_95=score,
            per_class_map50_95={"plate": score},
        )
    )
    world.models.save(
        ModelRecord(
            id=model_id,
            task=task,
            parent_id=None,
            dataset_version=None,
            weights_uri=uri,
            created_at=created_at,
            status=status,
            metrics=metrics,
        )
    )
    return model_id


def _release(world: World, version: str, models: dict[str, str]) -> None:
    body = {"version": version, "notes": "", "models": models}
    assert world.call("POST", "/api/releases", body).status == 201
    assert world.call("POST", f"/api/releases/{version}/release").status == 200


def _types(world: World) -> dict[str, Any]:
    response = world.call("GET", "/api/model-types")
    assert response.status == 200
    return {item["task"]: item for item in response.body["items"]}  # type: ignore[index]


def test_the_four_model_types_come_in_pipeline_order_with_one_name_each(world: World) -> None:
    items = world.call("GET", "/api/model-types").body["items"]  # type: ignore[index]
    assert [i["task"] for i in items] == ["truck_front", "plate", "plate_digits", "plate_ocr"]
    assert [i["label"] for i in items] == [
        "Vehicle front finder",
        "Plate finder",
        "Digit reader",
        "Digit and letter reader",
    ]
    assert all(i["chosen"] is None and i["on_gates"] is None for i in items)


def test_the_digit_reader_is_not_trained_here_and_the_trial_is_not_in_a_release(
    world: World,
) -> None:
    types = _types(world)
    assert types["plate_digits"]["trained_here"] is True
    assert types["plate_digits"]["train_job"] == "train_digits"
    assert types["plate_digits"]["auto_promote"] is False
    assert types["plate_digits"]["in_bundle"] is True
    assert types["plate_ocr"]["trained_here"] is True
    assert types["plate_ocr"]["in_bundle"] is False
    assert types["plate"]["train_job"] == "train"
    assert types["plate"]["auto_train"] is True
    assert types["plate_ocr"]["auto_train"] is False
    assert types["plate"]["auto_promote"] is False  # the switch is off
    assert types["plate_ocr"]["train_job"] == "train_ocr"


def test_models_are_listed_with_their_number_and_the_releases_that_hold_them(
    world: World,
) -> None:
    older = _save(world, "plate", "a", ModelStatus.RETIRED, created_at="2026-12-01")
    newer = _save(world, "plate", "b", created_at="2026-12-02")
    others = {t: _save(world, t, "a") for t in BUNDLE_TASKS if t != "plate"}
    _release(world, "1.0.0", {**others, "plate": newer})
    items = {i["id"]: i for i in world.call("GET", "/api/models").body["items"]}  # type: ignore[index]
    assert items[older]["version"] == 1
    assert items[older]["released_in"] == []
    assert items[newer]["version"] == 2
    assert items[newer]["released_in"] == ["1.0.0"]
    only_plate = world.call("GET", "/api/models", query={"task": "plate"}).body["items"]  # type: ignore[index]
    assert {i["id"] for i in only_plate} == {older, newer}


def test_a_model_chosen_after_the_release_is_flagged_as_not_on_the_gates(world: World) -> None:
    old = _save(world, "plate", "a", created_at="2026-12-01")
    others = {t: _save(world, t, "a") for t in BUNDLE_TASKS if t != "plate"}
    _release(world, "1.2.0", {**others, "plate": old})
    assert _types(world)["plate"]["chosen_not_released"] is False
    world.models.save(
        world.models.get(old).model_copy(update={"status": ModelStatus.RETIRED})  # type: ignore[union-attr]
    )
    new = _save(world, "plate", "b", created_at="2026-12-05")
    plate = _types(world)["plate"]
    assert plate["chosen"]["id"] == new
    assert plate["chosen"]["version"] == 2
    assert plate["chosen_not_released"] is True
    assert plate["on_gates"] == {"release": "1.2.0", "model_id": old, "model_version": 1}


def test_a_type_with_nothing_chosen_is_not_flagged(world: World) -> None:
    assert _types(world)["plate"]["chosen_not_released"] is False
    assert _types(world)["plate_ocr"]["chosen_not_released"] is False


def test_the_trial_reader_is_never_on_the_gates(world: World) -> None:
    _save(world, "plate_ocr", "a")
    ocr = _types(world)["plate_ocr"]
    assert ocr["chosen"] is not None
    assert ocr["on_gates"] is None
    assert ocr["chosen_not_released"] is False


def test_the_ready_candidate_is_the_newest_one_that_beats_the_chosen_model(world: World) -> None:
    _save(world, "plate", "base", score=0.55, created_at="2026-12-01")
    worse = _save(
        world, "plate", "worse", ModelStatus.CANDIDATE, score=0.50, created_at="2026-12-03"
    )
    better = _save(
        world, "plate", "better", ModelStatus.CANDIDATE, score=0.60, created_at="2026-12-02"
    )
    plate = _types(world)["plate"]
    assert plate["newest_candidate"]["id"] == worse
    assert plate["ready_candidate"]["id"] == better
    assert plate["ready_candidate"]["promotion"]["promoted"] is True


def test_two_chosen_models_do_not_take_the_page_down(world: World) -> None:
    _save(world, "plate", "a", created_at="2026-12-01")
    newer = _save(world, "plate", "b", created_at="2026-12-02")
    assert _types(world)["plate"]["chosen"]["id"] == newer
    assert world.call("GET", "/api/models").status == 200


def test_compare_answers_in_words_with_the_numbers_side_by_side(world: World) -> None:
    base = _save(world, "plate", "a", score=0.554)
    other = _save(world, "plate", "b", ModelStatus.CANDIDATE, score=0.575)
    response = world.call("GET", "/api/models/compare", query={"a": other, "b": base})
    assert response.status == 200
    body: Any = response.body
    assert body["passes"] is True
    assert body["headline"] == "Better by 0.021 finder score. No class got worse."
    assert body["measures"][0]["label"] == "Score"


def test_compare_needs_two_known_models_of_one_type(world: World) -> None:
    plate = _save(world, "plate", "a", score=0.5)
    front = _save(world, "truck_front", "a", score=0.5)
    call = world.call
    assert call("GET", "/api/models/compare", query={}).status == 422
    assert call("GET", "/api/models/compare", query={"a": plate, "b": "no-such"}).status == 404
    assert call("GET", "/api/models/compare", query={"a": "bad id!", "b": plate}).status == 422
    assert call("GET", "/api/models/compare", query={"a": plate, "b": front}).status == 422


def test_the_new_routes_need_the_token(world: World) -> None:
    for path in ("/api/model-types", "/api/models/compare", "/api/models"):
        assert world.call("GET", path, token=None).status == 401


def test_a_promote_by_a_person_is_stamped_with_the_time_and_the_person(world: World) -> None:
    _save(world, "plate", "old", score=0.55)
    new = _save(world, "plate", "new", ModelStatus.CANDIDATE, score=0.60, created_at="2026-12-02")
    assert world.call("POST", f"/api/models/{new}/promote").status == 200
    saved = world.models.get(new)
    assert saved is not None
    assert saved.promoted_by == "person"
    assert saved.promoted_at == world.now


def test_a_run_of_the_same_model_stops_a_promote_until_it_is_over(world: World) -> None:
    _save(world, "plate", "old", score=0.55)
    new = _save(world, "plate", "new", ModelStatus.CANDIDATE, score=0.60, created_at="2026-12-02")
    assert (
        world.call("POST", "/api/jobs", {"kind": "train", "params": {"task": "plate"}}).status
        == 201
    )
    blocked = world.call("POST", f"/api/models/{new}/promote")
    assert blocked.status == 409
    assert "plate finder run is still going" in blocked.body["error"]  # type: ignore[index]
    saved = world.models.get(new)
    assert saved is not None
    assert saved.status is ModelStatus.CANDIDATE


def test_a_run_of_another_model_does_not_stop_a_promote(world: World) -> None:
    _save(world, "plate", "old", score=0.55)
    new = _save(world, "plate", "new", ModelStatus.CANDIDATE, score=0.60, created_at="2026-12-02")
    front = {"kind": "train", "params": {"task": "truck_front"}}
    assert world.call("POST", "/api/jobs", front).status == 201
    assert world.call("POST", f"/api/models/{new}/promote").status == 200


def test_a_replaced_model_can_be_put_back_in_use(world: World) -> None:
    old = _save(world, "plate", "old", ModelStatus.RETIRED, created_at="2026-12-01")
    current = _save(world, "plate", "cur", created_at="2026-12-02")
    assert world.call("POST", f"/api/models/{old}/put-back").status == 200
    assert world.models.get(old).status is ModelStatus.CHAMPION  # type: ignore[union-attr]
    assert world.models.get(current).status is ModelStatus.RETIRED  # type: ignore[union-attr]
    assert world.models.get(old).promoted_by == "person"  # type: ignore[union-attr]


def test_putting_back_needs_a_replaced_model_and_no_run_going(world: World) -> None:
    chosen = _save(world, "plate", "cur")
    old = _save(world, "plate", "old", ModelStatus.RETIRED, created_at="2026-11-01")
    call = world.call
    assert call("POST", f"/api/models/{chosen}/put-back").status == 409
    assert call("POST", "/api/models/ghost/put-back").status == 404
    assert call("POST", "/api/jobs", {"kind": "train", "params": {"task": "plate"}}).status == 201
    assert call("POST", f"/api/models/{old}/put-back").status == 409


def test_a_person_can_choose_a_version_the_gate_would_refuse(world: World) -> None:
    current = _save(world, "plate", "cur", score=0.80)
    worse = _save(
        world, "plate", "worse", ModelStatus.CANDIDATE, score=0.55, created_at="2026-12-02"
    )
    refused = world.call("POST", f"/api/models/{worse}/promote")
    assert refused.body["promoted"] is False  # type: ignore[index]
    assert world.call("POST", f"/api/models/{worse}/choose").status == 200
    assert world.models.get(worse).status is ModelStatus.CHAMPION  # type: ignore[union-attr]
    assert world.models.get(worse).promoted_by == "person"  # type: ignore[union-attr]
    assert world.models.get(current).status is ModelStatus.RETIRED  # type: ignore[union-attr]


def test_choosing_waits_while_a_run_or_a_new_measure_is_going(world: World) -> None:
    _save(world, "plate", "cur")
    new = _save(world, "plate", "new", ModelStatus.CANDIDATE, created_at="2026-12-02")
    call = world.call
    assert call("POST", "/api/models/ghost/choose").status == 404
    assert call("POST", "/api/jobs", {"kind": "rescore", "params": {"task": "plate"}}).status == 201
    blocked = call("POST", f"/api/models/{new}/choose")
    assert blocked.status == 409
    assert "measured again" in blocked.body["error"]  # type: ignore[index]


def test_a_new_measure_can_only_ask_for_a_gated_model_and_its_own_versions(world: World) -> None:
    mine = _save(world, "plate", "mine")
    other = _save(world, "truck_front", "other")
    call = world.call
    for params in (
        {"task": "plate_ocr"},
        {"task": "nonsense"},
        {"task": "plate", "model_ids": [other]},
        {},
    ):
        assert call("POST", "/api/jobs", {"kind": "rescore", "params": params}).status == 422
    ok = {"kind": "rescore", "params": {"task": "plate", "model_ids": [mine]}}
    assert call("POST", "/api/jobs", ok).status == 201
    assert call("POST", "/api/jobs", ok).status == 409  # one at a time


def test_choose_needs_the_token(world: World) -> None:
    assert world.call("POST", "/api/models/x/choose", token=None).status == 401


def test_put_back_needs_the_token(world: World) -> None:
    assert world.call("POST", "/api/models/x/put-back", token=None).status == 401


def test_compare_without_a_chosen_model_judges_the_first_one(world: World) -> None:
    reader = _save(world, "plate_ocr", "a", ModelStatus.CANDIDATE)
    response = world.call("GET", "/api/models/compare", query={"a": reader})
    assert response.status == 200
    assert response.body["headline"] == "No golden-set score. Cannot be compared."  # type: ignore[index]


def test_with_the_switch_on_only_the_plate_finder_reports_choosing_itself() -> None:
    world = build_hub(auto_promote=True)
    types = _types(world)
    assert {task: item["auto_promote"] for task, item in types.items()} == {
        "truck_front": False,
        "plate": True,
        "plate_digits": False,
        "plate_ocr": False,
    }
