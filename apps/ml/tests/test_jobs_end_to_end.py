from collections.abc import Callable
from dataclasses import replace
from pathlib import Path

import anpr_ml.handlers as handlers_module
import pytest
from anpr_core.boxes import Box
from anpr_core.gate import Metrics
from anpr_core.jobs import JobKind, JobRecord, JobStatus
from anpr_core.labels import Annotation
from anpr_core.models import ModelStatus
from anpr_core.records import ImageRecord, ReviewStatus
from anpr_core.registry import champion_of
from anpr_core.tasks import TRUCK_FRONT
from anpr_ml.handlers import Services
from anpr_ml.runner import run_job
from pydantic import JsonValue
from support import NOW, PLATE_ID, QUALITY, FakeModel, build_services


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
    services = build_services(tmp_path)
    uri = "gs://hub/images/wb1/2026-12-01/20261201_100000_000000_1111_vehicle.jpg"
    services.store.write_bytes(uri, jpeg(64, 48))
    job_id = _queue(services, JobKind.INGEST, {"prefix": "gs://hub/images/"})
    finished = run_job(job_id, services)
    assert finished.status is JobStatus.SUCCEEDED
    assert finished.result["added"] == 1
    assert finished.started_at == NOW
    assert finished.finished_at == NOW


def test_a_prelabel_job_stores_proposals_for_both_models(tmp_path: Path) -> None:
    services = build_services(tmp_path)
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
    services = build_services(tmp_path, champions=False)
    finished = run_job(_queue(services, JobKind.PRELABEL, {}), services)
    assert finished.status is JobStatus.FAILED
    assert "champion" in finished.message


def test_training_without_a_golden_set_registers_a_candidate_that_cannot_be_promoted(
    tmp_path: Path,
) -> None:
    services = build_services(tmp_path)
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


def test_a_training_job_reports_its_progress_epoch_by_epoch(tmp_path: Path) -> None:
    services = build_services(tmp_path)
    _add_images(services, 40)
    seen: list[tuple[int, int, str]] = []
    original_save = services.jobs.save

    def spy(job: JobRecord) -> None:
        if job.progress is not None:
            seen.append((job.progress.step, job.progress.total, job.progress.stage))
        original_save(job)

    services.jobs.save = spy  # type: ignore[method-assign, assignment]  # test spy on the fake
    params: dict[str, JsonValue] = {"task": "plate", "device": "cpu", "epochs": 4}
    finished = run_job(_queue(services, JobKind.TRAIN, params), services)
    assert finished.status is JobStatus.SUCCEEDED
    assert seen == [(1, 4, "training"), (2, 4, "training"), (3, 4, "training"), (4, 4, "training")]


def test_a_training_job_passes_its_seed_on_and_reports_the_negative_copies(
    tmp_path: Path,
) -> None:
    services = build_services(tmp_path)
    _add_images(services, 40)
    params: dict[str, JsonValue] = {"task": "plate", "device": "cpu", "seed": 7}
    finished = run_job(_queue(services, JobKind.TRAIN, params), services)
    assert finished.status is JobStatus.SUCCEEDED
    assert FakeModel.train_options["seed"] == 7
    assert (finished.result["seed"], finished.result["negative_copies"]) == (7, 0)
    assert finished.result["negative_share"] == 0
    counts = finished.result["counts"]
    assert isinstance(counts, dict)
    assert finished.result["training_size"] == counts["train"]


def test_training_with_a_golden_set_measures_both_models_and_previews_the_gate(
    tmp_path: Path,
) -> None:
    services = build_services(tmp_path)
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


def _train_by_itself(services: Services, task: str = "plate") -> JobRecord:
    params: dict[str, JsonValue] = {"task": task, "device": "cpu", "auto_promote": True}
    return run_job(_queue(services, JobKind.TRAIN, params), services)


def test_a_run_that_clears_the_stricter_bar_is_chosen_by_itself(tmp_path: Path) -> None:
    services = build_services(tmp_path)
    _add_images(services, 400, golden=160)
    finished = _train_by_itself(services)
    assert finished.status is JobStatus.SUCCEEDED
    assert finished.result["auto_promote"] == {"promoted": True, "reasons": []}
    chosen = champion_of(services.models, "plate")
    assert chosen is not None
    assert chosen.id == finished.result["model_id"]
    assert chosen.promoted_by == "run"


def test_a_small_golden_set_is_not_enough_to_choose_by_itself(tmp_path: Path) -> None:
    services = build_services(tmp_path)
    _add_images(services, 400, golden=120)  # enough for a person's button, not for the run
    finished = _train_by_itself(services)
    assert finished.status is JobStatus.SUCCEEDED
    verdict = finished.result["auto_promote"]
    assert isinstance(verdict, dict)
    assert verdict["promoted"] is False
    assert "at least 150" in str(verdict["reasons"])
    chosen = champion_of(services.models, "plate")
    assert chosen is not None
    assert chosen.id != finished.result["model_id"]


def test_a_gain_the_button_accepts_but_the_run_does_not_leaves_the_choice_alone(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setitem(QUALITY, b"trained", 0.607)  # +0.007: above 0.005, below 0.010
    services = build_services(tmp_path)
    _add_images(services, 400, golden=160)
    finished = _train_by_itself(services)
    assert finished.status is JobStatus.SUCCEEDED
    assert finished.result["gate"] == {"promote": True, "reasons": []}  # the button would accept
    verdict = finished.result["auto_promote"]
    assert isinstance(verdict, dict)
    assert verdict["promoted"] is False
    chosen = champion_of(services.models, "plate")
    assert chosen is not None
    assert chosen.id != finished.result["model_id"]


def test_the_front_finder_is_left_for_a_person_even_when_asked(tmp_path: Path) -> None:
    services = build_services(tmp_path)
    _add_images(services, 400, golden=160)
    finished = _train_by_itself(services, "truck_front")
    assert finished.status is JobStatus.SUCCEEDED
    assert finished.result["auto_promote"] == {
        "promoted": False,
        "reasons": ["a person chooses this model"],
    }


def test_the_same_weights_trained_again_stay_chosen_and_the_job_still_succeeds(
    tmp_path: Path,
) -> None:
    services = build_services(tmp_path)
    _add_images(services, 400, golden=160)
    first = _train_by_itself(services)
    services.jobs.save(
        JobRecord(
            id="job2",
            kind=JobKind.TRAIN,
            params={"task": "plate", "device": "cpu", "auto_promote": True},
            created_at=NOW,
        )
    )
    second = run_job("job2", replace(services, work_dir=tmp_path / "second machine"))
    assert second.status is JobStatus.SUCCEEDED
    assert second.result["model_id"] == first.result["model_id"]
    chosen = champion_of(services.models, "plate")
    assert chosen is not None
    assert chosen.id == first.result["model_id"]


def test_a_run_not_asked_to_choose_writes_no_choice(tmp_path: Path) -> None:
    services = build_services(tmp_path)
    _add_images(services, 400, golden=160)
    finished = run_job(
        _queue(services, JobKind.TRAIN, {"task": "plate", "device": "cpu"}), services
    )
    assert "auto_promote" not in finished.result


def test_training_a_task_without_a_champion_fails(tmp_path: Path) -> None:
    services = build_services(tmp_path, champions=False)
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
    services = build_services(tmp_path)
    finished = run_job(_queue(services, JobKind.TRAIN, params), services)
    assert finished.status is JobStatus.FAILED
    assert finished.message


def test_training_with_too_little_data_fails_clearly(tmp_path: Path) -> None:
    services = build_services(tmp_path)
    _add_images(services, 1)
    finished = run_job(_queue(services, JobKind.TRAIN, {"task": TRUCK_FRONT.name}), services)
    assert finished.status is JobStatus.FAILED
    assert "train image" in finished.message


def test_a_job_that_already_ran_is_not_run_again(tmp_path: Path) -> None:
    services = build_services(tmp_path)
    job_id = _queue(services, JobKind.INGEST, {"prefix": "gs://hub/none/"})
    first = run_job(job_id, services)
    again = run_job(job_id, services)
    assert first.status is JobStatus.SUCCEEDED
    assert again == first


def test_an_unknown_job_is_an_error(tmp_path: Path) -> None:
    with pytest.raises(KeyError, match="unknown job"):
        run_job("nope", build_services(tmp_path))


def test_an_unexpected_error_is_recorded_and_raised_again(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def boom(job: JobRecord, services: Services) -> dict[str, JsonValue]:
        raise ZeroDivisionError("bug")

    monkeypatch.setitem(handlers_module.HANDLERS, JobKind.INGEST, boom)
    services = build_services(tmp_path)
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
    services = build_services(tmp_path)
    finished = run_job(_queue(services, JobKind.INGEST, {"prefix": "gs://hub/"}), services)
    assert len(finished.message) == 500


def test_a_front_finder_run_does_not_measure_the_one_class_chosen_model_on_a_new_golden_set(
    tmp_path: Path,
) -> None:
    # The golden file has two classes; the chosen finder knows one. Its old score stays, and the
    # gate says the two were scored on different golden sets.
    services = build_services(tmp_path)
    chosen = champion_of(services.models, "truck_front")
    assert chosen is not None
    old = Metrics(
        golden_version="older",
        images=200,
        map50=0.9,
        map50_95=0.92,
        per_class_map50_95={"truck_front": 0.92},
    )
    services.models.save(chosen.model_copy(update={"metrics": old}))
    _add_images(services, 400, golden=160)
    finished = run_job(
        _queue(services, JobKind.TRAIN, {"task": "truck_front", "device": "cpu"}), services
    )
    assert finished.status is JobStatus.SUCCEEDED
    after = champion_of(services.models, "truck_front")
    assert after is not None
    assert after.metrics == old
    gate = finished.result["gate"]
    assert isinstance(gate, dict)
    assert gate["promote"] is False
    assert "different golden sets" in str(gate["reasons"])
    assert "front exam has not been run" in str(gate["reasons"])
