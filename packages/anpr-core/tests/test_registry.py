import pytest
from anpr_core.fakes import MemoryModelRepository, MemoryObjectStore
from anpr_core.gate import Metrics
from anpr_core.models import ModelRecord, ModelStatus
from anpr_core.ocr import OcrMetrics
from anpr_core.registry import (
    champion_of,
    check_promotion,
    model_id_for,
    promote_if_better,
    register_model,
)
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
    assert "golden-set score" in decision.reasons[0]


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


def _record(task: str, status: ModelStatus, **changes: object) -> ModelRecord:
    base = ModelRecord(
        id=f"{task}-{status.value}",
        task=task,
        parent_id=None,
        dataset_version=None,
        weights_uri="gs://hub/w.pt",
        created_at=NOW,
        status=status,
    )
    return base.model_copy(update=changes)


def test_check_promotion_for_a_detector_matches_what_promote_would_do() -> None:
    champion = _record("plate", ModelStatus.CHAMPION, metrics=_metrics(0.70))
    better = _record("plate", ModelStatus.CANDIDATE, metrics=_metrics(0.76))
    worse = _record("plate", ModelStatus.CANDIDATE, metrics=_metrics(0.65))
    assert check_promotion(better, champion).promote
    refused = check_promotion(worse, champion)
    assert not refused.promote
    assert "gain" in refused.reasons[0]


def test_check_promotion_says_when_there_is_no_champion_or_no_metrics() -> None:
    candidate = _record("plate", ModelStatus.CANDIDATE, metrics=_metrics(0.7))
    assert check_promotion(candidate, None).reasons == (
        "there is no chosen model to compare against",
    )
    champion = _record("plate", ModelStatus.CHAMPION, metrics=_metrics(0.7))
    bare = _record("plate", ModelStatus.CANDIDATE)
    assert check_promotion(bare, champion).reasons == ("both models need a golden-set score",)


def _ocr(exact: float, images: int = 80) -> OcrMetrics:
    return OcrMetrics(
        golden_version="g1",
        images=images,
        exact=exact,
        digits_exact=exact,
        letters_exact=exact,
        char_accuracy=exact,
        by_blur={},
        sure_reads=0,
        sure_exact=0.0,
    )


def test_check_promotion_for_the_first_reader_needs_enough_plates_and_a_fair_score() -> None:
    first = _record("plate_ocr", ModelStatus.CANDIDATE, ocr=_ocr(0.65))
    assert check_promotion(first, None).promote
    small = _record("plate_ocr", ModelStatus.CANDIDATE, ocr=_ocr(0.65, images=10))
    assert "at least 50" in check_promotion(small, None).reasons[0]
    assert (
        "golden-set score"
        in check_promotion(_record("plate_ocr", ModelStatus.CANDIDATE), None).reasons[0]
    )


def test_check_promotion_changes_nothing() -> None:
    models, store = MemoryModelRepository(), MemoryObjectStore()
    _register(models, store, b"old", status=ModelStatus.CHAMPION, metrics=_metrics(0.70))
    candidate = _register(models, store, b"new", metrics=_metrics(0.76))
    check_promotion(candidate, champion_of(models, "plate"))
    assert models.get(candidate.id) == candidate
