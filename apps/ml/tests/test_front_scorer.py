import json

import pytest
from anpr_core.boxes import Box
from anpr_core.fakes import MemoryModelRepository, MemoryObjectStore
from anpr_core.front_exam import ExamItem, FrontExamResult, score_front_exam
from anpr_core.front_rules import TRUCK_FRONT
from anpr_core.labels import Annotation
from anpr_core.models import ModelRecord, ModelStatus
from anpr_core.records import ImageRecord, ReviewStatus
from anpr_ml.front_scorer import (
    FrozenExamError,
    freeze_exam,
    load_or_freeze_exam,
    record_front_exam,
    score_front_detectors,
)

BIG = Annotation(class_id=TRUCK_FRONT, box=Box(cx=0.5, cy=0.5, w=0.5, h=0.5), confidence=0.9)


class ByName:
    """A detector that finds a front in the images whose bytes it was told about."""

    def __init__(self, *fronts: str) -> None:
        self._fronts = {name.encode() for name in fronts}

    def detect(self, image: bytes) -> list[Annotation]:
        return [BIG] if image in self._fronts else []


def _rec(
    name: str,
    *,
    exam: bool = False,
    background: bool = False,
    near: bool | None = None,
) -> ImageRecord:
    return ImageRecord(
        id=name,
        uri=f"gs://b/{name}.jpg",
        width=10,
        height=10,
        device="d",
        group=name,
        status=ReviewStatus.REVIEWED,
        exam=exam,
        background=background,
        near_enough=near,
    )


def _store(records: list[ImageRecord]) -> MemoryObjectStore:
    return MemoryObjectStore({r.uri: r.id.encode() for r in records})


def test_the_exam_is_the_flagged_images_until_a_list_is_stored_and_then_the_list_stands() -> None:
    records = [_rec("a", exam=True), _rec("b", exam=True), _rec("c")]
    assert freeze_exam(records, None) == ["a", "b"]
    records.append(_rec("d", exam=True))
    assert freeze_exam(records, ["a", "b"]) == ["a", "b"]


def test_a_frozen_exam_image_that_lost_its_flag_stops_the_run() -> None:
    with pytest.raises(FrozenExamError, match="a is on the frozen exam"):
        freeze_exam([_rec("a")], ["a"])
    with pytest.raises(FrozenExamError, match="gone is on the frozen exam"):
        freeze_exam([], ["gone"])


def test_each_exam_image_is_asked_of_both_detectors_and_the_rejected_set_is_separate() -> None:
    records = [
        _rec("rear1", exam=True, background=True),
        _rec("rear2", exam=True, background=True),
        _rec("front1", exam=True, near=True),
        _rec("unsure", exam=True, near=False),
        _rec("old_rear", background=True),
        _rec("champion_false_front", background=True),
        _rec("plain"),
    ]
    champion = ByName("rear1", "rear2", "front1", "champion_false_front")
    candidate = ByName("rear2", "front1", "old_rear")
    run = score_front_detectors(
        records, freeze_exam(records, None), _store(records), champion, candidate
    )
    result = run.result
    assert (result.false_fronts, result.fixed, result.still_accepted) == (2, 1, 1)
    assert (result.near_fronts, result.lost) == (1, 0)
    assert (result.rejected_set, result.rejected_set_newly_accepted) == (1, 1)
    assert result.champion_reproduces == 1.0
    assert run.ignored == ["unsure"]
    assert run.exam_images == 3


def test_images_flagged_after_the_freeze_are_reported_and_not_scored() -> None:
    records = [_rec("a", exam=True, background=True), _rec("late", exam=True, background=True)]
    run = score_front_detectors(records, ["a"], _store(records), ByName("a", "late"), ByName())
    assert run.added_since_freeze == ["late"]
    assert run.result.false_fronts == 1


def test_the_first_run_writes_the_frozen_list_and_later_runs_read_it_back() -> None:
    records = [_rec("a", exam=True)]
    store = MemoryObjectStore()
    assert load_or_freeze_exam(records, store, "gs://b/exam.json") == (["a"], True)
    assert json.loads(store.read_bytes("gs://b/exam.json")) == ["a"]
    records.append(_rec("b", exam=True))
    assert load_or_freeze_exam(records, store, "gs://b/exam.json") == (["a"], False)


def _model_repo(
    task: str = "truck_front", status: ModelStatus = ModelStatus.CANDIDATE
) -> MemoryModelRepository:
    models = MemoryModelRepository()
    models.save(
        ModelRecord(
            id="m1",
            task=task,
            parent_id=None,
            dataset_version=None,
            weights_uri="gs://b/m1.pt",
            created_at="t",
            status=status,
        )
    )
    return models


def _scored() -> FrontExamResult:
    return score_front_exam(
        [ExamItem(id="a", truth="non_front", champion_accepts=True, candidate_accepts=False)]
    )


def test_the_exam_score_is_kept_on_the_candidates_model_record() -> None:
    models = _model_repo()
    kept = record_front_exam(models, "m1", _scored(), "front-v1 vs truck_front-old")
    assert kept.front_exam == _scored()
    stored = models.get("m1")
    assert stored is not None
    assert stored.front_exam_ref == "front-v1 vs truck_front-old"


@pytest.mark.parametrize(
    ("task", "status"), [("plate", ModelStatus.CANDIDATE), ("truck_front", ModelStatus.CHAMPION)]
)
def test_only_a_front_finder_candidate_takes_an_exam_score(task: str, status: ModelStatus) -> None:
    with pytest.raises(ValueError, match="not a truck_front candidate"):
        record_front_exam(_model_repo(task, status), "m1", _scored(), "x")


def test_an_unknown_model_cannot_take_an_exam_score() -> None:
    with pytest.raises(KeyError, match="unknown model"):
        record_front_exam(MemoryModelRepository(), "nope", _scored(), "x")
