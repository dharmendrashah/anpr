from collections.abc import Callable
from pathlib import Path

import pytest
from anpr_core.gate import Metrics
from anpr_core.jobs import JobKind, JobRecord, JobStatus
from anpr_core.models import ModelStatus
from anpr_core.ocr import DIGITS_TASK
from anpr_core.registry import champion_of, register_model, register_ocr_model
from anpr_core.tasks import PLATE
from anpr_ml.handlers import Services
from anpr_ml.runner import run_job
from pydantic import JsonValue
from support import NOW, FakeDigits, build_services
from test_jobs_end_to_end import _add_images
from test_ocr_job import _add, _typed


def _queue(services: Services, params: dict[str, JsonValue]) -> str:
    services.jobs.save(JobRecord(id="job1", kind=JobKind.RESCORE, params=params, created_at=NOW))
    return "job1"


def _digit_services(tmp_path: Path, jpeg: Callable[[int, int], bytes]) -> Services:
    """A chosen digit reader, a newer candidate, and eight golden plates."""
    services = build_services(tmp_path)
    for weights, status in (
        (b"champion-digits", ModelStatus.CHAMPION),
        (b"digits:candidate", ModelStatus.CANDIDATE),
    ):
        register_ocr_model(
            services.models,
            services.store,
            weights=weights,
            models_prefix="gs://hub/models",
            created_at=NOW,
            status=status,
            task_name=DIGITS_TASK,
        )
    _add(services, jpeg, _typed(40, golden=8))
    fake = services.digits
    assert isinstance(fake, FakeDigits)
    golden = [r for r in services.records.list() if r.golden]
    for record in golden[:6]:
        fake.answers[record.id] = str(record.plate_text)[:4]  # the candidate reads six of eight
    for record in golden[:4]:
        fake.chosen_answers[record.id] = str(record.plate_text)[:4]  # the chosen one reads four
    return services


def test_every_digit_reader_version_is_measured_again_on_the_same_golden_plates(
    tmp_path: Path, jpeg: Callable[[int, int], bytes]
) -> None:
    services = _digit_services(tmp_path, jpeg)
    finished = run_job(_queue(services, {"task": DIGITS_TASK, "device": "cpu"}), services)
    assert finished.status is JobStatus.SUCCEEDED
    scores = {m.status: m.ocr for m in services.models.list(DIGITS_TASK)}
    chosen, candidate = scores[ModelStatus.CHAMPION], scores[ModelStatus.CANDIDATE]
    assert chosen is not None
    assert candidate is not None
    assert (chosen.exact, candidate.exact) == (0.5, 0.75)
    assert chosen.golden_version == candidate.golden_version == finished.result["golden_version"]
    assert chosen.images == candidate.images == finished.result["images"] == 8
    assert len(finished.result["rescored"]) == 2  # type: ignore[arg-type]


def test_only_the_asked_versions_are_measured_and_no_choice_changes(
    tmp_path: Path, jpeg: Callable[[int, int], bytes]
) -> None:
    services = _digit_services(tmp_path, jpeg)
    asked = [m.id for m in services.models.list(DIGITS_TASK) if m.status is ModelStatus.CANDIDATE]
    candidate_id = asked[0]
    finished = run_job(
        _queue(services, {"task": DIGITS_TASK, "model_ids": list(asked), "device": "cpu"}), services
    )
    assert finished.result["rescored"] == asked
    chosen = champion_of(services.models, DIGITS_TASK)
    assert chosen is not None
    assert chosen.ocr is None  # not asked, so left alone
    after = services.models.get(candidate_id)
    assert after is not None
    assert after.ocr is not None
    assert after.status is ModelStatus.CANDIDATE


def test_a_choice_made_while_the_job_ran_is_kept(
    tmp_path: Path, jpeg: Callable[[int, int], bytes]
) -> None:
    services = _digit_services(tmp_path, jpeg)
    fake = services.digits
    assert isinstance(fake, FakeDigits)
    candidate = next(
        m for m in services.models.list(DIGITS_TASK) if m.status is ModelStatus.CANDIDATE
    )
    original = fake.read

    def read_then_get_chosen(weights: Path, files: object, device: str) -> object:
        services.models.save(candidate.model_copy(update={"status": ModelStatus.RETIRED}))
        return original(weights, files, device)  # type: ignore[arg-type]

    fake.read = read_then_get_chosen  # type: ignore[method-assign, assignment]  # test spy on the fake
    run_job(
        _queue(services, {"task": DIGITS_TASK, "model_ids": [candidate.id], "device": "cpu"}),
        services,
    )
    after = services.models.get(candidate.id)
    assert after is not None
    assert after.status is ModelStatus.RETIRED
    assert after.ocr is not None


def test_a_finder_is_measured_again_on_the_golden_set_as_it_is_now(tmp_path: Path) -> None:
    services = build_services(tmp_path)
    register_model(
        services.models,
        services.store,
        task=PLATE,
        weights=b"trained",
        models_prefix="gs://hub/models",
        created_at=NOW,
    )
    _add_images(services, 400, golden=120)
    finished = run_job(_queue(services, {"task": "plate", "device": "cpu"}), services)
    assert finished.status is JobStatus.SUCCEEDED
    by_quality = {m.metrics.map50_95: m for m in services.models.list("plate") if m.metrics}
    assert sorted(by_quality) == pytest.approx([0.60, 0.70])
    versions = {m.metrics.golden_version for m in by_quality.values() if m.metrics}
    assert versions == {finished.result["golden_version"]}
    assert by_quality[0.60].status is ModelStatus.CHAMPION  # measuring never changes the choice
    assert finished.result["images"] == 120


def test_a_finder_with_fewer_kinds_than_the_golden_set_is_left_as_it_was(tmp_path: Path) -> None:
    services = build_services(tmp_path)
    chosen = champion_of(services.models, "truck_front")
    assert chosen is not None
    old = Metrics(
        golden_version="older", images=50, map50=0.9, map50_95=0.9, per_class_map50_95={"x": 0.9}
    )
    services.models.save(chosen.model_copy(update={"metrics": old}))
    _add_images(services, 400, golden=120)
    finished = run_job(_queue(services, {"task": "truck_front", "device": "cpu"}), services)
    assert finished.status is JobStatus.SUCCEEDED
    assert finished.result["rescored"] == []
    assert finished.result["skipped"] == {
        chosen.id: "it finds fewer kinds than the golden set holds"
    }
    after = champion_of(services.models, "truck_front")
    assert after is not None
    assert after.metrics == old


def test_it_fails_with_a_reason_when_there_is_no_golden_set(
    tmp_path: Path, jpeg: Callable[[int, int], bytes]
) -> None:
    services = build_services(tmp_path)
    _add_images(services, 40)
    finished = run_job(_queue(services, {"task": "plate", "device": "cpu"}), services)
    assert finished.status is JobStatus.FAILED
    assert "no golden set" in finished.message


def test_it_fails_with_a_reason_when_the_asked_version_does_not_exist(tmp_path: Path) -> None:
    services = build_services(tmp_path)
    finished = run_job(
        _queue(services, {"task": "plate", "model_ids": ["ghost"], "device": "cpu"}), services
    )
    assert finished.status is JobStatus.FAILED
    assert "no version" in finished.message
