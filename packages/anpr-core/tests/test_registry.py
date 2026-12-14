import pytest
from anpr_core.fakes import MemoryModelRepository, MemoryObjectStore
from anpr_core.front_exam import ExamItem, FrontExamResult, score_front_exam
from anpr_core.gate import Metrics
from anpr_core.models import ModelRecord, ModelStatus
from anpr_core.ocr import OcrMetrics
from anpr_core.registry import (
    champion_of,
    check_promotion,
    choose_by_person,
    model_id_for,
    promote_if_better,
    put_back_in_use,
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


def test_two_chosen_models_do_not_stop_the_lookup_and_the_one_chosen_last_wins() -> None:
    models, store = MemoryModelRepository(), MemoryObjectStore()
    first = _register(models, store, b"1", status=ModelStatus.CHAMPION)
    second = _register(models, store, b"2", status=ModelStatus.CHAMPION)
    models.save(first.model_copy(update={"promoted_at": "2026-12-02T00:00:00Z"}))
    models.save(second.model_copy(update={"promoted_at": "2026-12-03T00:00:00Z"}))
    chosen = champion_of(models, "plate")
    assert chosen is not None
    assert chosen.id == second.id


def test_a_model_chosen_before_the_time_was_kept_is_ordered_by_when_it_was_made() -> None:
    models, store = MemoryModelRepository(), MemoryObjectStore()
    old = _register(models, store, b"1", status=ModelStatus.CHAMPION)
    models.save(old.model_copy(update={"created_at": "2026-11-01T00:00:00Z"}))
    newer = _register(models, store, b"2", status=ModelStatus.CHAMPION)
    chosen = champion_of(models, "plate")
    assert chosen is not None
    assert chosen.id == newer.id


def test_a_better_candidate_replaces_the_champion_and_retires_it() -> None:
    models, store = MemoryModelRepository(), MemoryObjectStore()
    champion = _register(models, store, b"old", status=ModelStatus.CHAMPION, metrics=_metrics(0.70))
    candidate = _register(models, store, b"new", metrics=_metrics(0.76))
    decision = promote_if_better(models, candidate.id, now=NOW, by="person")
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
    decision = promote_if_better(models, candidate.id, now=NOW, by="person")
    assert not decision.promote
    assert models.get(champion.id) == champion
    assert models.get(candidate.id) == candidate


def test_missing_metrics_block_promotion() -> None:
    models, store = MemoryModelRepository(), MemoryObjectStore()
    _register(models, store, b"old", status=ModelStatus.CHAMPION, metrics=_metrics(0.70))
    candidate = _register(models, store, b"new")  # AI-labelled run: no golden metrics yet
    decision = promote_if_better(models, candidate.id, now=NOW, by="person")
    assert not decision.promote
    assert "golden-set score" in decision.reasons[0]


def test_no_champion_means_nothing_to_compare() -> None:
    models, store = MemoryModelRepository(), MemoryObjectStore()
    candidate = _register(models, store, b"new", metrics=_metrics(0.7))
    assert not promote_if_better(models, candidate.id, now=NOW, by="person").promote


def test_only_candidates_can_be_promoted_and_they_must_exist() -> None:
    models, store = MemoryModelRepository(), MemoryObjectStore()
    champion = _register(models, store, b"old", status=ModelStatus.CHAMPION, metrics=_metrics(0.7))
    models.save(champion.model_copy(update={"status": ModelStatus.RETIRED}))
    with pytest.raises(ValueError, match="put it back in use"):
        promote_if_better(models, champion.id, now=NOW, by="person")
    with pytest.raises(KeyError):
        promote_if_better(models, "missing", now=NOW, by="person")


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


def _front_metrics(front: float, *, rear: float | None = None) -> Metrics:
    classes = {"truck_front": front} | ({"rear_side": rear} if rear is not None else {})
    return Metrics(
        golden_version="g1", images=200, map50=0.9, map50_95=front, per_class_map50_95=classes
    )


def _passed_exam() -> FrontExamResult:
    items = [
        ExamItem(id=f"n{i}", truth="non_front", champion_accepts=True, candidate_accepts=False)
        for i in range(25)
    ]
    items += [
        ExamItem(id=f"f{i}", truth="near_front", champion_accepts=True, candidate_accepts=True)
        for i in range(160)
    ]
    items += [
        ExamItem(
            id=f"r{i}",
            truth="non_front",
            champion_accepts=False,
            candidate_accepts=False,
            source="rejected",
        )
        for i in range(30)
    ]
    result = score_front_exam(items)
    assert result.passed
    return result


def test_the_front_finder_is_chosen_on_the_exam_and_the_shared_kinds_not_a_golden_gain() -> None:
    models, store = MemoryModelRepository(), MemoryObjectStore()
    champion = _register(
        models,
        store,
        b"old",
        status=ModelStatus.CHAMPION,
        metrics=_front_metrics(0.92),
        task=TRUCK_FRONT,
    )
    candidate = _register(
        models, store, b"new", metrics=_front_metrics(0.91, rear=0.0), task=TRUCK_FRONT
    )
    refused = promote_if_better(models, candidate.id, now=NOW, by="person")
    assert not refused.promote
    assert refused.reasons == ("the front exam has not been run on this model",)
    models.save(
        candidate.model_copy(
            update={"front_exam": _passed_exam(), "front_exam_ref": f"front-v1 vs {champion.id}"}
        )
    )
    assert promote_if_better(models, candidate.id, now=NOW, by="person").promote
    chosen = champion_of(models, "truck_front")
    assert chosen is not None
    assert chosen.id == candidate.id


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


def test_promoting_records_when_and_by_whom() -> None:
    models, store = MemoryModelRepository(), MemoryObjectStore()
    _register(models, store, b"old", status=ModelStatus.CHAMPION, metrics=_metrics(0.70))
    candidate = _register(models, store, b"new", metrics=_metrics(0.76))
    promote_if_better(models, candidate.id, now="2026-12-12T09:00:00Z", by="run")
    saved = models.get(candidate.id)
    assert saved is not None
    assert saved.promoted_at == "2026-12-12T09:00:00Z"
    assert saved.promoted_by == "run"


def test_choosing_a_model_that_is_already_chosen_changes_nothing() -> None:
    models, store = MemoryModelRepository(), MemoryObjectStore()
    chosen = _register(models, store, b"c", status=ModelStatus.CHAMPION, metrics=_metrics(0.70))
    decision = promote_if_better(models, chosen.id, now="2026-12-12T09:00:00Z", by="person")
    assert decision.promote
    assert models.get(chosen.id) == chosen


class _CutOffAfterFirstWrite(MemoryModelRepository):
    """Saves once, then fails: the hub went down between the two writes of a promote."""

    def __init__(self) -> None:
        super().__init__()
        self.allowed: int | None = None

    def save(self, record: ModelRecord) -> None:
        if self.allowed is not None:
            if self.allowed == 0:
                raise OSError("connection lost")
            self.allowed -= 1
        super().save(record)


def test_a_promote_cut_off_between_its_two_writes_never_leaves_no_chosen_model() -> None:
    models, store = _CutOffAfterFirstWrite(), MemoryObjectStore()
    _register(models, store, b"old", status=ModelStatus.CHAMPION, metrics=_metrics(0.70))
    candidate = _register(models, store, b"new", metrics=_metrics(0.76))
    models.allowed = 1
    with pytest.raises(OSError, match="connection lost"):
        promote_if_better(models, candidate.id, now=NOW, by="person")
    chosen = champion_of(models, "plate")
    assert chosen is not None
    assert chosen.id == candidate.id  # the new one was written first and wins


def test_running_the_promote_again_finishes_a_cut_off_one() -> None:
    models, store = _CutOffAfterFirstWrite(), MemoryObjectStore()
    old = _register(models, store, b"old", status=ModelStatus.CHAMPION, metrics=_metrics(0.70))
    candidate = _register(models, store, b"new", metrics=_metrics(0.76))
    models.allowed = 1
    with pytest.raises(OSError, match="connection lost"):
        promote_if_better(models, candidate.id, now=NOW, by="person")
    models.allowed = None
    assert promote_if_better(models, candidate.id, now=NOW, by="person").promote
    left = [m.id for m in models.list("plate") if m.status is ModelStatus.CHAMPION]
    assert left == [candidate.id]
    retired = models.get(old.id)
    assert retired is not None
    assert retired.status is ModelStatus.RETIRED


class _RivalWinsTheRace(MemoryModelRepository):
    """Another promote lands just after ours, as when a person and a run act at once."""

    def __init__(self) -> None:
        super().__init__()
        self.rival: ModelRecord | None = None

    def save(self, record: ModelRecord) -> None:
        super().save(record)
        if self.rival is not None and record.status is ModelStatus.CHAMPION:
            rival, self.rival = self.rival, None
            super().save(rival)


def test_a_person_and_a_run_at_once_leave_one_chosen_model_the_one_chosen_last() -> None:
    models, store = _RivalWinsTheRace(), MemoryObjectStore()
    _register(models, store, b"old", status=ModelStatus.CHAMPION, metrics=_metrics(0.70))
    mine = _register(models, store, b"mine", metrics=_metrics(0.76))
    rival = _register(models, store, b"rival", metrics=_metrics(0.77))
    models.rival = rival.model_copy(
        update={
            "status": ModelStatus.CHAMPION,
            "promoted_at": "2026-12-12T09:00:05Z",
            "promoted_by": "run",
        }
    )
    promote_if_better(models, mine.id, now="2026-12-12T09:00:00Z", by="person")
    chosen = [m.id for m in models.list("plate") if m.status is ModelStatus.CHAMPION]
    assert chosen == [rival.id]


def test_a_replaced_model_can_be_put_back_in_use_by_a_person() -> None:
    models, store = MemoryModelRepository(), MemoryObjectStore()
    old = _register(models, store, b"old", status=ModelStatus.RETIRED, metrics=_metrics(0.70))
    current = _register(models, store, b"cur", status=ModelStatus.CHAMPION, metrics=_metrics(0.76))
    put_back_in_use(models, old.id, now="2026-12-12T10:00:00Z")
    back = models.get(old.id)
    assert back is not None
    assert back.status is ModelStatus.CHAMPION
    assert back.promoted_by == "person"
    replaced = models.get(current.id)
    assert replaced is not None
    assert replaced.status is ModelStatus.RETIRED


def test_a_person_can_choose_a_candidate_that_the_gate_would_refuse() -> None:
    models, store = MemoryModelRepository(), MemoryObjectStore()
    current = _register(models, store, b"cur", status=ModelStatus.CHAMPION, metrics=_metrics(0.80))
    worse = _register(models, store, b"worse", metrics=_metrics(0.60))
    assert not check_promotion(worse, current).promote
    choose_by_person(models, worse.id, now=NOW)
    chosen = models.get(worse.id)
    assert chosen is not None
    assert (chosen.status, chosen.promoted_by, chosen.promoted_at) == (
        ModelStatus.CHAMPION,
        "person",
        NOW,
    )
    replaced = models.get(current.id)
    assert replaced is not None
    assert replaced.status is ModelStatus.RETIRED


def test_choosing_the_chosen_model_again_changes_nothing_and_unknown_is_an_error() -> None:
    models, store = MemoryModelRepository(), MemoryObjectStore()
    current = _register(models, store, b"cur", status=ModelStatus.CHAMPION, metrics=_metrics(0.80))
    choose_by_person(models, current.id, now=NOW)
    assert models.get(current.id) == current
    with pytest.raises(KeyError):
        choose_by_person(models, "missing", now=NOW)


def test_only_a_replaced_model_can_be_put_back_and_it_must_exist() -> None:
    models, store = MemoryModelRepository(), MemoryObjectStore()
    candidate = _register(models, store, b"new", metrics=_metrics(0.7))
    with pytest.raises(ValueError, match="not a replaced model"):
        put_back_in_use(models, candidate.id, now=NOW)
    with pytest.raises(KeyError):
        put_back_in_use(models, "missing", now=NOW)
