"""Behaviour every implementation of a port must show. Tests call these with their implementation.

Running the same checks against the in-memory fakes and the Google Cloud adapters is what lets the
logic be tested with fakes and still trust it in the cloud.
"""

from __future__ import annotations

from datetime import datetime, timezone

from anpr_core.agent import AgentRecord, AgentReport
from anpr_core.camera_control import CameraControl
from anpr_core.commands import Command
from anpr_core.edge import EdgeDecision, EdgeDevice, EdgeEvent
from anpr_core.errors import TooManyEvents
from anpr_core.jobs import JobKind, JobRecord, JobStatus
from anpr_core.models import ModelRecord, ModelStatus
from anpr_core.ports import (
    AgentRecordRepository,
    CameraControlRepository,
    CommandRepository,
    EdgeDeviceRepository,
    EdgeEventRepository,
    JobRepository,
    ModelRepository,
    ObjectStore,
    RecordRepository,
    ReleaseRepository,
    SoftwareVersionRepository,
    UpdateTargetRepository,
)
from anpr_core.records import ImageRecord, ReviewStatus
from anpr_core.releases import BUNDLE_TASKS, Release, ReleasedModel, ReleaseStatus
from anpr_core.software import SoftwareVersion, UpdateTarget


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


def check_edge_device_repository(repo: EdgeDeviceRepository) -> None:
    """The repository must start empty."""
    assert repo.get("missing") is None
    assert repo.get_by_token_hash("nothing") is None
    for name, digest in (("b-gate", "hash-b"), ("a-gate", "hash-a")):
        repo.save(EdgeDevice(id=name, gate=name.upper(), created_at="t", token_hash=digest))
    assert [d.id for d in repo.list()] == ["a-gate", "b-gate"]
    found = repo.get_by_token_hash("hash-b")
    assert found is not None
    assert found.id == "b-gate"
    repo.save(found.model_copy(update={"last_seen_at": "2026-12-09T10:00:00Z", "queue_depth": 3}))
    updated = repo.get("b-gate")
    assert updated is not None
    assert (updated.last_seen_at, updated.queue_depth) == ("2026-12-09T10:00:00Z", 3)
    assert len(repo.list()) == 2  # saving again replaces


def check_agent_record_repository(repo: AgentRecordRepository) -> None:
    """The repository must start empty."""
    assert repo.get("gate") is None
    assert repo.list() == []
    for device in ("gate-b", "gate-a"):
        report = AgentReport(agent_version="0.1.0", sent_at="2026-12-11T10:00:00Z")
        repo.save(
            AgentRecord(
                id=device, received_at="2026-12-11T10:00:00Z", clock_offset_s=0.0, report=report
            )
        )
    assert [r.id for r in repo.list()] == ["gate-a", "gate-b"]
    stored = repo.get("gate-a")
    assert stored is not None
    newer = stored.model_copy(update={"seen_ip": "10.0.0.7"})
    repo.save(newer)
    again = repo.get("gate-a")
    assert again is not None
    assert again.seen_ip == "10.0.0.7"
    assert len(repo.list()) == 2  # saving again replaces


def check_software_version_repository(repo: SoftwareVersionRepository) -> None:
    """The repository must start empty."""
    assert repo.get("1.7.0") is None
    assert repo.list() == []
    for version in ("1.10.0", "1.7.0", "1.9.2"):
        repo.save(SoftwareVersion(version=version, published_at="2026-12-11T10:00:00Z"))
    assert [v.version for v in repo.list()] == ["1.7.0", "1.9.2", "1.10.0"]  # by number, not text
    stored = repo.get("1.7.0")
    assert stored is not None
    repo.save(stored.model_copy(update={"stable_since": "2026-12-12T10:00:00Z"}))
    again = repo.get("1.7.0")
    assert again is not None
    assert again.stable_since == "2026-12-12T10:00:00Z"
    assert len(repo.list()) == 3  # saving again replaces


def check_update_target_repository(repo: UpdateTargetRepository) -> None:
    """The repository must start empty."""
    assert repo.get("gate-a") is None
    assert repo.list() == []
    for device in ("gate-b", "gate-a"):
        repo.save(UpdateTarget(id=device, target="1.7.0", updated_at="2026-12-11T10:00:00Z"))
    assert [t.id for t in repo.list()] == ["gate-a", "gate-b"]
    stored = repo.get("gate-a")
    assert stored is not None
    repo.save(stored.model_copy(update={"target": None, "follow_stable": True}))
    again = repo.get("gate-a")
    assert again is not None
    assert (again.target, again.follow_stable) == (None, True)
    assert len(repo.list()) == 2  # saving again replaces


def check_command_repository(repo: CommandRepository) -> None:
    """The repository must start empty."""
    assert repo.get("c1") is None
    assert repo.list_for_device("gate-a", 10) == []
    for number, device in ((2, "gate-a"), (1, "gate-a"), (3, "gate-b"), (4, "gate-a")):
        repo.save(
            Command(
                id=f"c{number}",
                device_id=device,
                kind="run",
                text="df -h",
                created_at=f"2026-12-11T10:00:0{number}Z",
            )
        )
    assert [c.id for c in repo.list_for_device("gate-a", 10)] == ["c4", "c2", "c1"]
    assert [c.id for c in repo.list_for_device("gate-a", 2)] == ["c4", "c2"]
    stored = repo.get("c2")
    assert stored is not None
    repo.save(stored.model_copy(update={"status": "done", "exit_code": 0, "output": "ok"}))
    again = repo.get("c2")
    assert again is not None
    assert (again.status, again.exit_code, again.output) == ("done", 0, "ok")
    assert len(repo.list_for_device("gate-a", 10)) == 3  # saving again replaces


def check_camera_control_repository(repo: CameraControlRepository) -> None:
    """The repository must start empty."""
    assert repo.get("gate", "missing") is None
    assert repo.list() == []
    for device, camera in (("gate-b", "left"), ("gate-a", "right"), ("gate-a", "left")):
        repo.save(CameraControl(device_id=device, camera_id=camera))
    assert [c.id for c in repo.list()] == ["gate-a__left", "gate-a__right", "gate-b__left"]
    assert [c.camera_id for c in repo.list_for_device("gate-a")] == ["left", "right"]
    assert repo.list_for_device("nobody") == []
    stored = repo.get("gate-a", "left")
    assert stored is not None
    repo.save(stored.model_copy(update={"reachable": False, "last_error": "no answer"}))
    again = repo.get("gate-a", "left")
    assert again is not None
    assert again.last_error == "no answer"
    assert len(repo.list()) == 3  # saving again replaces


def _event(event_id: str, captured_at: str) -> EdgeEvent:
    return EdgeEvent(
        id=event_id,
        device_id="d",
        gate="G1",
        camera_id="cam",
        captured_at=captured_at,
        decision=EdgeDecision.READ,
        digits="1871",
        ocr_confidence=0.95,
    )


def check_edge_event_repository(repo: EdgeEventRepository) -> None:
    """The repository must start empty."""
    assert repo.get("missing") is None
    assert repo.list_since("2000-01-01T00:00:00Z") == []
    repo.save(_event("old", "2026-12-01T10:00:00Z"))
    repo.save(_event("new", "2026-12-09T10:00:00Z"))
    repo.save(_event("mid", "2026-12-05T10:00:00Z"))
    assert [e.id for e in repo.list_since("2026-12-04T00:00:00Z")] == ["new", "mid"]  # newest first
    assert len(repo.list_since("2026-01-01T00:00:00Z")) == 3
    stored = repo.get("mid")
    assert stored is not None
    repo.save(stored.model_copy(update={"image_uploaded": True}))  # saving again replaces
    again = repo.get("mid")
    assert again is not None
    assert again.image_uploaded is True
    assert len(repo.list_since("2026-01-01T00:00:00Z")) == 3
    check_edge_event_window(repo)


def check_edge_event_window(repo: EdgeEventRepository) -> None:
    """`list_between` cuts on the moment, even when a gate's clock carries an offset."""
    repo.save(_event("offset", "2026-12-05T14:00:00+04:00"))  # 10:00 UTC, the same moment as "mid"
    start = datetime(2026, 12, 5, 10, tzinfo=timezone.utc)
    end = datetime(2026, 12, 9, 10, tzinfo=timezone.utc)
    assert [e.id for e in repo.list_between(start, end)] == ["offset", "mid"]  # end is open
    assert [e.id for e in repo.list_between(start, None)] == ["new", "offset", "mid"]
    assert [e.id for e in repo.list_between(None, start)] == ["old"]
    assert len(repo.list_between(None, None)) == 4
    assert len(repo.list_between(None, None, limit=4)) == 4  # exactly the limit is allowed
    try:
        repo.list_between(None, None, limit=3)
    except TooManyEvents:
        pass
    else:
        raise AssertionError("one event more than the limit must raise TooManyEvents")


def _release(version: str) -> Release:
    models = {
        task: ReleasedModel(
            model_id=f"{task}-abc", weights_uri=f"gs://b/{task}.pt", sha256="a" * 64, size_bytes=10
        )
        for task in BUNDLE_TASKS
    }
    return Release(version=version, models=models, created_at="2026-12-09T10:00:00Z")


def check_release_repository(repo: ReleaseRepository) -> None:
    """The repository must start empty."""
    assert repo.get("1.0.0") is None
    assert repo.list() == []
    for version in ("1.2.0", "1.10.0", "1.9.0"):
        repo.save(_release(version))
    # newest first, by version number: 1.10.0 is newer than 1.9.0
    assert [r.version for r in repo.list()] == ["1.10.0", "1.9.0", "1.2.0"]
    found = repo.get("1.9.0")
    assert found is not None
    assert set(found.models) == set(BUNDLE_TASKS)
    repo.save(
        found.model_copy(update={"status": ReleaseStatus.RELEASED, "released_at": "2026-12-09"})
    )
    again = repo.get("1.9.0")
    assert again is not None
    assert again.status is ReleaseStatus.RELEASED
    assert len(repo.list()) == 3  # saving again replaces
