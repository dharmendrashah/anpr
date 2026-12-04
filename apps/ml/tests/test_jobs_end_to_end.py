from collections.abc import Callable
from pathlib import Path

import anpr_ml.handlers as handlers_module
import pytest
from anpr_core.boxes import Box
from anpr_core.fakes import (
    MemoryJobRepository,
    MemoryModelRepository,
    MemoryObjectStore,
    MemoryRecordRepository,
)
from anpr_core.jobs import JobKind, JobRecord, JobStatus
from anpr_core.labels import Annotation
from anpr_core.models import ModelStatus
from anpr_core.ports import Detector
from anpr_core.records import ImageRecord, ReviewStatus
from anpr_core.tasks import HUB_CLASSES, TASKS, TRUCK_FRONT, Task
from anpr_ml.handlers import Services
from anpr_ml.registry import champion_of, register_model
from anpr_ml.runner import run_job
from pydantic import JsonValue

NOW = "2026-12-04T20:00:00Z"
PLATE_ID = HUB_CLASSES.id_of("plate")


# The quality the fake model reports, by the weights it was loaded from.
QUALITY = {b"champion": 0.60, b"trained": 0.70}


class _Vector:
    def __init__(self, values: list[float]) -> None:
        self._values = values

    def tolist(self) -> list[float]:
        return self._values


class _BoxMetrics:
    def __init__(self, quality: float) -> None:
        self.map50 = min(1.0, quality + 0.2)
        self.map = quality
        self.maps = _Vector([quality])


class _ValResult:
    def __init__(self, quality: float) -> None:
        self.box = _BoxMetrics(quality)


class FakeModel:
    def __init__(self, weights: bytes) -> None:
        self._weights = weights

    def train(self, **options: object) -> object:
        best = Path(str(options["project"])) / "run" / "weights" / "best.pt"
        best.parent.mkdir(parents=True, exist_ok=True)
        best.write_bytes(b"trained")
        return object()

    def val(self, **options: object) -> _ValResult:
        return _ValResult(QUALITY[self._weights])


class StubDetector:
    def __init__(self, class_id: int) -> None:
        self._class_id = class_id

    def detect(self, image: bytes) -> list[Annotation]:
        box = Box(cx=0.5, cy=0.5, w=0.2, h=0.1)
        return [Annotation(class_id=self._class_id, box=box, confidence=0.7, origin="ai")]


def _services(tmp_path: Path, *, champions: bool = True) -> Services:
    store = MemoryObjectStore()
    models = MemoryModelRepository()
    if champions:
        for task in TASKS.values():
            register_model(
                models,
                store,
                task=task,
                weights=b"champion",
                models_prefix="gs://hub/models",
                created_at=NOW,
                status=ModelStatus.CHAMPION,
            )

    def make_detector(task: Task, weights: Path, imgsz: int, device: str) -> Detector:
        return StubDetector(HUB_CLASSES.id_of(task.class_name))

    def load_model(path: Path) -> FakeModel:
        return FakeModel(path.read_bytes())

    return Services(
        store=store,
        records=MemoryRecordRepository(),
        models=models,
        jobs=MemoryJobRepository(),
        clock=lambda: NOW,
        work_dir=tmp_path / "work",
        models_prefix="gs://hub/models",
        make_detector=make_detector,
        load_model=load_model,
    )


def _add_images(services: Services, n: int, *, golden: int = 0) -> None:
    for k in range(n):
        uri = f"gs://hub/images/d/2026-12-01/20261201_10{k:04d}_000000_{k}_vehicle.jpg"
        services.store.write_bytes(uri, f"image-{k}".encode())
        services.records.save(
            ImageRecord(
                id=f"i{k:03d}",
                uri=uri,
                width=100,
                height=100,
                device="d",
                group=f"g{k}",
                status=ReviewStatus.REVIEWED,
                golden=k < golden,
                annotations=[Annotation(class_id=PLATE_ID, box=Box(cx=0.5, cy=0.5, w=0.2, h=0.1))],
            )
        )


def _queue(services: Services, kind: JobKind, params: dict[str, JsonValue] | None = None) -> str:
    job = JobRecord(id="job1", kind=kind, params=params or {}, created_at=NOW)
    services.jobs.save(job)
    return job.id


def test_an_ingest_job_adds_new_images(tmp_path: Path, jpeg: Callable[[int, int], bytes]) -> None:
    services = _services(tmp_path)
    uri = "gs://hub/images/wb1/2026-12-01/20261201_100000_000000_1111_vehicle.jpg"
    services.store.write_bytes(uri, jpeg(64, 48))
    job_id = _queue(services, JobKind.INGEST, {"prefix": "gs://hub/images/"})
    finished = run_job(job_id, services)
    assert finished.status is JobStatus.SUCCEEDED
    assert finished.result["added"] == 1
    assert finished.started_at == NOW
    assert finished.finished_at == NOW


def test_a_prelabel_job_stores_proposals_for_both_models(tmp_path: Path) -> None:
    services = _services(tmp_path)
    for k in range(3):
        uri = f"gs://hub/images/d/2026-12-01/x{k}_vehicle.jpg"
        services.store.write_bytes(uri, b"img")
        services.records.save(
            ImageRecord(id=f"n{k}", uri=uri, width=10, height=10, device="d", group=f"g{k}")
        )
    job_id = _queue(services, JobKind.PRELABEL, {})
    finished = run_job(job_id, services)
    assert finished.status is JobStatus.SUCCEEDED
    assert finished.result["proposed"] == 3
    record = services.records.get("n0")
    assert record is not None
    assert {a.class_id for a in record.proposals} == {0, 1}  # a plate box and a truck-front box
    assert record.status is ReviewStatus.PROPOSED


def test_a_prelabel_job_without_champions_fails_with_a_clear_message(tmp_path: Path) -> None:
    services = _services(tmp_path, champions=False)
    finished = run_job(_queue(services, JobKind.PRELABEL, {}), services)
    assert finished.status is JobStatus.FAILED
    assert "champion" in finished.message


def test_training_without_a_golden_set_registers_a_candidate_that_cannot_be_promoted(
    tmp_path: Path,
) -> None:
    services = _services(tmp_path)
    _add_images(services, 40)
    finished = run_job(
        _queue(services, JobKind.TRAIN, {"task": "plate", "device": "cpu"}), services
    )
    assert finished.status is JobStatus.SUCCEEDED
    assert finished.result["map50_95"] is None
    assert finished.result["gate"] == {"promote": False, "reasons": ["no golden set yet"]}
    champion = champion_of(services.models, "plate")
    candidate = services.models.get(str(finished.result["model_id"]))
    assert champion is not None
    assert candidate is not None
    assert candidate.parent_id == champion.id
    assert candidate.status is ModelStatus.CANDIDATE
    assert services.store.read_bytes(candidate.weights_uri) == b"trained"


def test_training_with_a_golden_set_measures_both_models_and_previews_the_gate(
    tmp_path: Path,
) -> None:
    services = _services(tmp_path)
    _add_images(services, 400, golden=120)
    finished = run_job(
        _queue(services, JobKind.TRAIN, {"task": "plate", "device": "cpu"}), services
    )
    assert finished.status is JobStatus.SUCCEEDED
    assert finished.result["map50_95"] == pytest.approx(0.70)
    assert finished.result["gate"] == {"promote": True, "reasons": []}
    champion = champion_of(services.models, "plate")
    assert champion is not None
    assert champion.metrics is not None  # the old champion was measured on the same golden set
    assert champion.metrics.map50_95 == pytest.approx(0.60)
    assert champion.status is ModelStatus.CHAMPION  # training never promotes by itself


def test_training_a_task_without_a_champion_fails(tmp_path: Path) -> None:
    services = _services(tmp_path, champions=False)
    _add_images(services, 40)
    finished = run_job(_queue(services, JobKind.TRAIN, {"task": "plate"}), services)
    assert finished.status is JobStatus.FAILED
    assert "no champion" in finished.message


@pytest.mark.parametrize(
    "params",
    [{}, {"task": "bus"}, {"task": "plate", "epochs": 0}, {"task": "plate", "oops": 1}],
)
def test_bad_training_settings_fail_the_job_instead_of_crashing(
    tmp_path: Path, params: dict[str, JsonValue]
) -> None:
    services = _services(tmp_path)
    finished = run_job(_queue(services, JobKind.TRAIN, params), services)
    assert finished.status is JobStatus.FAILED
    assert finished.message


def test_training_with_too_little_data_fails_clearly(tmp_path: Path) -> None:
    services = _services(tmp_path)
    _add_images(services, 1)
    finished = run_job(_queue(services, JobKind.TRAIN, {"task": TRUCK_FRONT.name}), services)
    assert finished.status is JobStatus.FAILED
    assert "train image" in finished.message


def test_a_job_that_already_ran_is_not_run_again(tmp_path: Path) -> None:
    services = _services(tmp_path)
    job_id = _queue(services, JobKind.INGEST, {"prefix": "gs://hub/none/"})
    first = run_job(job_id, services)
    again = run_job(job_id, services)
    assert first.status is JobStatus.SUCCEEDED
    assert again == first


def test_an_unknown_job_is_an_error(tmp_path: Path) -> None:
    with pytest.raises(KeyError, match="unknown job"):
        run_job("nope", _services(tmp_path))


def test_an_unexpected_error_is_recorded_and_raised_again(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def boom(job: JobRecord, services: Services) -> dict[str, JsonValue]:
        raise ZeroDivisionError("bug")

    monkeypatch.setitem(handlers_module.HANDLERS, JobKind.INGEST, boom)
    services = _services(tmp_path)
    job_id = _queue(services, JobKind.INGEST, {"prefix": "gs://hub/"})
    with pytest.raises(ZeroDivisionError):
        run_job(job_id, services)
    saved = services.jobs.get(job_id)
    assert saved is not None
    assert saved.status is JobStatus.FAILED
    assert "ZeroDivisionError" in saved.message


def test_long_failure_messages_are_shortened(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def long_error(job: JobRecord, services: Services) -> dict[str, JsonValue]:
        raise ValueError("x" * 5000)

    monkeypatch.setitem(handlers_module.HANDLERS, JobKind.INGEST, long_error)
    services = _services(tmp_path)
    finished = run_job(_queue(services, JobKind.INGEST, {"prefix": "gs://hub/"}), services)
    assert len(finished.message) == 500
