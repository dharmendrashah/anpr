import pytest
from anpr_core.fakes import MemoryModelRepository, MemoryObjectStore, MemoryRecordRepository
from anpr_core.models import ModelRecord, ModelStatus
from anpr_core.records import ImageRecord, ReviewStatus
from anpr_core.tasks import HUB_CLASSES, PLATE, TASKS, TRUCK_FRONT, get_task


def _record(image_id: str, status: ReviewStatus = ReviewStatus.NEW) -> ImageRecord:
    return ImageRecord(
        id=image_id,
        uri=f"gs://b/{image_id}.jpg",
        width=10,
        height=10,
        device="d",
        group="g",
        status=status,
    )


def _model(model_id: str, task: str, created_at: str) -> ModelRecord:
    return ModelRecord(
        id=model_id,
        task=task,
        parent_id=None,
        dataset_version=None,
        weights_uri=f"gs://b/{model_id}.pt",
        created_at=created_at,
    )


def test_every_task_detects_a_class_the_hub_knows() -> None:
    for task in TASKS.values():
        assert task.class_name in HUB_CLASSES.names


def test_new_classes_are_appended_so_stored_ids_keep_their_meaning() -> None:
    assert HUB_CLASSES.names[:2] == ("plate", "truck_front")
    assert HUB_CLASSES.id_of("rear_side") == 2


def test_the_front_finder_also_learns_rear_side_and_the_plate_finder_only_plates() -> None:
    assert TRUCK_FRONT.class_names == ("truck_front", "rear_side")
    assert TRUCK_FRONT.model_classes == {0: 1, 1: 2}  # model id -> hub id
    assert PLATE.model_classes == {0: 0}


def test_tasks_use_the_input_sizes_of_the_production_models() -> None:
    assert (PLATE.imgsz, TRUCK_FRONT.imgsz) == (640, 960)


def test_unknown_task_names_the_known_ones() -> None:
    assert get_task("plate") is PLATE
    with pytest.raises(KeyError, match="truck_front"):
        get_task("bus")


def test_object_store_round_trip_and_overwrite() -> None:
    store = MemoryObjectStore()
    store.write_bytes("gs://b/a", b"1")
    store.write_bytes("gs://b/a", b"2")
    assert store.read_bytes("gs://b/a") == b"2"


def test_object_store_reports_missing_files() -> None:
    with pytest.raises(FileNotFoundError):
        MemoryObjectStore().read_bytes("gs://b/none")


def test_object_store_lists_by_prefix_in_order() -> None:
    store = MemoryObjectStore({"gs://b/x/2": b"", "gs://b/x/1": b"", "gs://b/y/1": b""})
    assert store.list_uris("gs://b/x/") == ["gs://b/x/1", "gs://b/x/2"]
    assert store.list_uris("gs://b/none") == []


def test_record_repository_returns_copies() -> None:
    repo = MemoryRecordRepository()
    repo.save(_record("a"))
    fetched = repo.get("a")
    assert fetched is not None
    fetched.status = ReviewStatus.REVIEWED
    stored = repo.get("a")
    assert stored is not None
    assert stored.status is ReviewStatus.NEW


def test_record_repository_filters_by_status_and_sorts() -> None:
    repo = MemoryRecordRepository()
    for image_id, status in [
        ("b", ReviewStatus.NEW),
        ("a", ReviewStatus.NEW),
        ("c", ReviewStatus.REVIEWED),
    ]:
        repo.save(_record(image_id, status))
    assert [r.id for r in repo.list(ReviewStatus.NEW)] == ["a", "b"]
    assert [r.id for r in repo.list()] == ["a", "b", "c"]
    assert repo.get("missing") is None


def test_model_repository_lists_by_task_oldest_first() -> None:
    repo = MemoryModelRepository()
    repo.save(_model("m2", "plate", "2026-12-02T00:00:00Z"))
    repo.save(_model("m1", "plate", "2026-12-01T00:00:00Z"))
    repo.save(_model("t1", "truck_front", "2026-12-01T00:00:00Z"))
    assert [m.id for m in repo.list("plate")] == ["m1", "m2"]
    assert len(repo.list()) == 3
    assert repo.get("nope") is None


def test_new_models_start_as_candidates() -> None:
    assert _model("m", "plate", "2026-12-01T00:00:00Z").status is ModelStatus.CANDIDATE


def test_new_records_have_no_audit_pending() -> None:
    assert _record("a").audit_pending is False
