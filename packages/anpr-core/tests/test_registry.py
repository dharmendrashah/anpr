import pytest
from anpr_core.fakes import MemoryModelRepository, MemoryObjectStore
from anpr_core.gate import Metrics
from anpr_core.models import ModelRecord, ModelStatus
from anpr_core.registry import champion_of, model_id_for, promote_if_better, register_model
from anpr_core.tasks import PLATE, TRUCK_FRONT, Task

PREFIX = "gs://hub/models/"
NOW = "2026-12-04T12:00:00Z"


def _metrics(map50_95: float, plate: float | None = None) -> Metrics:
    return Metrics(
        golden_version="g1",
        images=200,
        map50=0.9,
        map50_95=map50_95,
        per_class_map50_95={"plate": plate if plate is not None else map50_95},
    )


def _register(
    models: MemoryModelRepository,
    store: MemoryObjectStore,
    weights: bytes,
    *,
    status: ModelStatus = ModelStatus.CANDIDATE,
    metrics: Metrics | None = None,
    task: Task = PLATE,
) -> ModelRecord:
    return register_model(
        models,
        store,
        task=task,
        weights=weights,
        models_prefix=PREFIX,
        created_at=NOW,
        status=status,
        metrics=metrics,
    )


def test_registering_stores_the_weights_and_the_record() -> None:
    models, store = MemoryModelRepository(), MemoryObjectStore()
    record = _register(models, store, b"abc")
    assert record.id == model_id_for(PLATE, b"abc")
    assert record.weights_uri == f"gs://hub/models/plate/{record.id}/best.pt"
    assert store.read_bytes(record.weights_uri) == b"abc"
    assert models.get(record.id) == record
    assert record.status is ModelStatus.CANDIDATE


def test_registering_the_same_weights_twice_changes_nothing() -> None:
    models, store = MemoryModelRepository(), MemoryObjectStore()
    first = _register(models, store, b"abc")
    second = _register(models, store, b"abc", status=ModelStatus.CHAMPION)
    assert second == first
    assert len(models.list()) == 1


def test_ids_depend_on_the_weights_and_the_task() -> None:
    assert model_id_for(PLATE, b"a") != model_id_for(PLATE, b"b")
    assert model_id_for(PLATE, b"a") != model_id_for(TRUCK_FRONT, b"a")


def test_champion_lookup() -> None:
    models, store = MemoryModelRepository(), MemoryObjectStore()
    assert champion_of(models, "plate") is None
    champion = _register(models, store, b"c", status=ModelStatus.CHAMPION)
    _register(models, store, b"x")
    assert champion_of(models, "plate") == champion


def test_two_champions_is_an_error() -> None:
    models, store = MemoryModelRepository(), MemoryObjectStore()
    _register(models, store, b"1", status=ModelStatus.CHAMPION)
    _register(models, store, b"2", status=ModelStatus.CHAMPION)
    with pytest.raises(RuntimeError, match="2 champions"):
        champion_of(models, "plate")


def test_a_better_candidate_replaces_the_champion_and_retires_it() -> None:
    models, store = MemoryModelRepository(), MemoryObjectStore()
    champion = _register(models, store, b"old", status=ModelStatus.CHAMPION, metrics=_metrics(0.70))
    candidate = _register(models, store, b"new", metrics=_metrics(0.76))
    decision = promote_if_better(models, candidate.id)
    assert decision.promote
    saved_candidate, saved_champion = models.get(candidate.id), models.get(champion.id)
    assert saved_candidate is not None
    assert saved_champion is not None
    assert saved_candidate.status is ModelStatus.CHAMPION
    assert saved_champion.status is ModelStatus.RETIRED


def test_a_worse_candidate_changes_nothing() -> None:
    models, store = MemoryModelRepository(), MemoryObjectStore()
    champion = _register(models, store, b"old", status=ModelStatus.CHAMPION, metrics=_metrics(0.70))
    candidate = _register(models, store, b"new", metrics=_metrics(0.65))
    decision = promote_if_better(models, candidate.id)
    assert not decision.promote
    assert models.get(champion.id) == champion
    assert models.get(candidate.id) == candidate


def test_missing_metrics_block_promotion() -> None:
    models, store = MemoryModelRepository(), MemoryObjectStore()
    _register(models, store, b"old", status=ModelStatus.CHAMPION, metrics=_metrics(0.70))
    candidate = _register(models, store, b"new")  # AI-labelled run: no golden metrics yet
    decision = promote_if_better(models, candidate.id)
    assert not decision.promote
    assert "metrics" in decision.reasons[0]


def test_no_champion_means_nothing_to_compare() -> None:
    models, store = MemoryModelRepository(), MemoryObjectStore()
    candidate = _register(models, store, b"new", metrics=_metrics(0.7))
    assert not promote_if_better(models, candidate.id).promote


def test_only_candidates_can_be_promoted_and_they_must_exist() -> None:
    models, store = MemoryModelRepository(), MemoryObjectStore()
    champion = _register(models, store, b"old", status=ModelStatus.CHAMPION, metrics=_metrics(0.7))
    with pytest.raises(ValueError, match="not a candidate"):
        promote_if_better(models, champion.id)
    with pytest.raises(KeyError):
        promote_if_better(models, "missing")
