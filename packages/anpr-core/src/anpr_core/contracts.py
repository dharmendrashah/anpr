"""Behaviour every implementation of a port must show. Tests call these with their implementation.

Running the same checks against the in-memory fakes and the Google Cloud adapters is what lets the
logic be tested with fakes and still trust it in the cloud.
"""

from __future__ import annotations

from anpr_core.jobs import JobKind, JobRecord, JobStatus
from anpr_core.models import ModelRecord, ModelStatus
from anpr_core.ports import JobRepository, ModelRepository, ObjectStore, RecordRepository
from anpr_core.records import ImageRecord, ReviewStatus


def check_object_store(store: ObjectStore, prefix: str) -> None:
    """`prefix` is an empty area of the store, for example `gs://bucket/test-1/`."""
    first, second, other = f"{prefix}b/2.jpg", f"{prefix}b/1.jpg", f"{prefix}c/3.jpg"
    store.write_bytes(first, b"two")
    store.write_bytes(second, b"one")
    store.write_bytes(other, b"three")
    assert store.read_bytes(first) == b"two"
    store.write_bytes(first, b"TWO")  # writing again replaces
    assert store.read_bytes(first) == b"TWO"
    assert store.list_uris(f"{prefix}b/") == [second, first]  # sorted, only this folder
    assert store.list_uris(f"{prefix}nothing/") == []
    try:
        store.read_bytes(f"{prefix}missing.jpg")
    except FileNotFoundError:
        return
    raise AssertionError("reading a missing file must raise FileNotFoundError")


def _image(image_id: str, status: ReviewStatus) -> ImageRecord:
    return ImageRecord(
        id=image_id,
        uri=f"gs://b/{image_id}.jpg",
        width=10,
        height=10,
        device="d",
        group=image_id,
        status=status,
    )


def check_record_repository(repo: RecordRepository) -> None:
    """The repository must start empty."""
    assert repo.get("missing") is None
    repo.save(_image("b", ReviewStatus.NEW))
    repo.save(_image("a", ReviewStatus.NEW))
    repo.save(_image("c", ReviewStatus.REVIEWED))
    assert [r.id for r in repo.list()] == ["a", "b", "c"]
    assert [r.id for r in repo.list(ReviewStatus.NEW)] == ["a", "b"]
    stored = repo.get("c")
    assert stored is not None
    assert stored.status is ReviewStatus.REVIEWED
    repo.save(stored.model_copy(update={"golden": True}))  # saving again replaces
    updated = repo.get("c")
    assert updated is not None
    assert updated.golden is True
    assert len(repo.list()) == 3


def check_model_repository(repo: ModelRepository) -> None:
    """The repository must start empty."""

    def model(model_id: str, task: str, created_at: str) -> ModelRecord:
        return ModelRecord(
            id=model_id,
            task=task,
            parent_id=None,
            dataset_version=None,
            weights_uri=f"gs://b/{model_id}.pt",
            created_at=created_at,
        )

    assert repo.get("missing") is None
    repo.save(model("m2", "plate", "2026-12-02T00:00:00Z"))
    repo.save(model("m1", "plate", "2026-12-01T00:00:00Z"))
    repo.save(model("t1", "truck_front", "2026-12-01T00:00:00Z"))
    assert [m.id for m in repo.list("plate")] == ["m1", "m2"]
    assert len(repo.list()) == 3
    first = repo.get("m1")
    assert first is not None
    repo.save(first.model_copy(update={"status": ModelStatus.CHAMPION}))
    champion = repo.get("m1")
    assert champion is not None
    assert champion.status is ModelStatus.CHAMPION


def check_job_repository(repo: JobRepository) -> None:
    """The repository must start empty."""
    assert repo.get("missing") is None
    repo.save(JobRecord(id="old", kind=JobKind.INGEST, created_at="2026-12-01T00:00:00Z"))
    repo.save(
        JobRecord(
            id="new",
            kind=JobKind.TRAIN,
            created_at="2026-12-02T00:00:00Z",
            params={"task": "plate"},
        )
    )
    assert [j.id for j in repo.list()] == ["new", "old"]  # newest first
    job = repo.get("new")
    assert job is not None
    assert job.params == {"task": "plate"}
    repo.save(job.model_copy(update={"status": JobStatus.RUNNING}))
    running = repo.get("new")
    assert running is not None
    assert running.status is JobStatus.RUNNING
