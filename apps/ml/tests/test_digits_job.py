from collections.abc import Callable
from pathlib import Path

from anpr_core.jobs import JobKind, JobRecord, JobStatus
from anpr_core.models import ModelStatus
from anpr_core.ocr import DIGITS_TASK
from anpr_core.records import ImageRecord
from anpr_core.registry import champion_of, register_ocr_model
from anpr_ml.handlers import Services
from anpr_ml.runner import run_job
from pydantic import JsonValue
from support import NOW, FakeDigits, build_services
from test_ocr_job import _add, _backend_read, _device_named, _plate_record, _typed


def _with_chosen_reader(tmp_path: Path) -> Services:
    services = build_services(tmp_path)
    register_ocr_model(
        services.models,
        services.store,
        weights=b"champion-digits",
        models_prefix="gs://hub/models",
        created_at=NOW,
        status=ModelStatus.CHAMPION,
        task_name=DIGITS_TASK,
    )
    return services


def _queue(services: Services, params: dict[str, JsonValue] | None = None) -> str:
    services.jobs.save(
        JobRecord(id="job1", kind=JobKind.TRAIN_DIGITS, params=params or {}, created_at=NOW)
    )
    return "job1"


def _fake(services: Services) -> FakeDigits:
    assert isinstance(services.digits, FakeDigits)
    return services.digits


def _digits(record: ImageRecord) -> str:
    return str(record.plate_text)[:4]


def test_it_trains_measures_both_readers_on_the_golden_digits_and_registers_a_candidate(
    tmp_path: Path, jpeg: Callable[[int, int], bytes]
) -> None:
    services = _with_chosen_reader(tmp_path)
    _add(services, jpeg, _typed(40, golden=8))
    golden = [r for r in services.records.list() if r.golden]
    for record in golden[:6]:
        _fake(services).answers[record.id] = _digits(record)  # the new one reads six of eight
    for record in golden[:4]:
        _fake(services).chosen_answers[record.id] = _digits(record)  # the old one reads four

    finished = run_job(_queue(services, {"epochs": 2, "device": "cpu"}), services)

    assert finished.status is JobStatus.SUCCEEDED
    assert finished.result["exact"] == 0.75
    assert finished.result["chosen_exact"] == 0.5
    candidate = services.models.get(str(finished.result["model_id"]))
    assert candidate is not None
    assert (candidate.task, candidate.status) == (DIGITS_TASK, ModelStatus.CANDIDATE)
    chosen = champion_of(services.models, DIGITS_TASK)
    assert chosen is not None
    assert candidate.parent_id == chosen.id
    assert candidate.ocr is not None
    assert chosen.ocr is not None
    assert candidate.ocr.golden_version == chosen.ocr.golden_version  # measured on the same plates
    assert (candidate.ocr.images, candidate.ocr.exact) == (8, 0.75)
    assert candidate.ocr.digits_exact == 0.75


def test_the_run_never_takes_the_chosen_reader_out_of_use(
    tmp_path: Path, jpeg: Callable[[int, int], bytes]
) -> None:
    services = _with_chosen_reader(tmp_path)
    _add(services, jpeg, _typed(40, golden=8))
    for record in [r for r in services.records.list() if r.golden]:
        _fake(services).answers[record.id] = _digits(record)  # far better than the chosen one
    before = champion_of(services.models, DIGITS_TASK)
    finished = run_job(_queue(services, {"epochs": 1, "device": "cpu"}), services)
    assert finished.status is JobStatus.SUCCEEDED
    after = champion_of(services.models, DIGITS_TASK)
    assert before is not None
    assert after is not None
    assert after.id == before.id


def test_it_starts_from_the_chosen_reader_and_passes_the_settings_on(
    tmp_path: Path, jpeg: Callable[[int, int], bytes]
) -> None:
    services = _with_chosen_reader(tmp_path)
    _add(services, jpeg, _typed(30, golden=5))
    run_job(
        _queue(
            services,
            {"epochs": 4, "batch": 16, "learning_rate": 1e-4, "augmentation": 0.4, "seed": 3},
        ),
        services,
    )
    asked = _fake(services).asked
    assert asked is not None
    assert (asked.epochs, asked.batch, asked.learning_rate, asked.augmentation, asked.seed) == (
        4,
        16,
        1e-4,
        0.4,
        3,
    )
    assert _fake(services).started_from == b"champion-digits"


def test_golden_plates_and_plates_that_share_their_digits_are_never_trained_on(
    tmp_path: Path, jpeg: Callable[[int, int], bytes]
) -> None:
    services = _with_chosen_reader(tmp_path)
    records = _typed(30, golden=5)
    records.append(_plate_record("again", records[0].plate_text))  # another photo of a golden plate
    _add(services, jpeg, records)
    run_job(_queue(services, {"epochs": 1, "device": "cpu"}), services)
    seen = set(_fake(services).typed_on) | set(_fake(services).extra_on)
    golden_ids = {r.id for r in services.records.list() if r.golden}
    assert seen
    assert not seen & golden_ids
    assert "again" not in seen


def test_only_plates_with_three_to_five_digits_are_used(
    tmp_path: Path, jpeg: Callable[[int, int], bytes]
) -> None:
    services = _with_chosen_reader(tmp_path)
    odd = [
        _plate_record("two", "12AK"),
        _plate_record("six", "123456AK"),
        _plate_record("letters", "AK"),
    ]
    _add(services, jpeg, [*_typed(30, golden=5), *odd])
    run_job(_queue(services, {"epochs": 1, "device": "cpu"}), services)
    used = set(_fake(services).typed_on)
    assert used
    assert not used & {"two", "six", "letters"}


def test_a_device_read_is_a_label_only_when_the_chosen_reader_agrees_and_is_sure(
    tmp_path: Path, jpeg: Callable[[int, int], bytes]
) -> None:
    services = _with_chosen_reader(tmp_path)
    _add(
        services,
        jpeg,
        [
            *_typed(30, golden=5),
            _device_named("agree", "4471TH"),
            _device_named("differ", "5528"),
        ],
    )
    _fake(services).chosen_answers.update({"agree": "4471", "differ": "5529"})
    run_job(_queue(services, {"epochs": 1, "device": "cpu"}), services)
    assert _fake(services).extra_on == ["agree"]


def test_an_unsure_chosen_reader_gives_no_extra_plates(
    tmp_path: Path, jpeg: Callable[[int, int], bytes]
) -> None:
    services = _with_chosen_reader(tmp_path)
    _add(services, jpeg, [*_typed(30, golden=5), _device_named("agree", "4471")])
    _fake(services).chosen_answers["agree"] = "4471"
    _fake(services).confidence = 0.89
    run_job(_queue(services, {"epochs": 1, "device": "cpu"}), services)
    assert _fake(services).extra_on == []


def test_backend_confirmed_plates_join_the_extra_plates_and_a_zero_share_leaves_them_out(
    tmp_path: Path, jpeg: Callable[[int, int], bytes]
) -> None:
    services = _with_chosen_reader(tmp_path)
    _add(services, jpeg, [*_typed(30, golden=5), _backend_read("seen", "5566")])
    run_job(_queue(services, {"epochs": 1, "device": "cpu"}), services)
    assert _fake(services).extra_on == ["seen"]

    again = _with_chosen_reader(tmp_path / "second")
    _add(again, jpeg, [*_typed(30, golden=5), _backend_read("seen", "5566")])
    run_job(_queue(again, {"epochs": 1, "device": "cpu", "weak_share": 0}), again)
    assert _fake(again).extra_on == []


def test_both_readers_are_also_measured_on_the_newest_passes_and_a_small_set_blocks_promotion(
    tmp_path: Path, jpeg: Callable[[int, int], bytes]
) -> None:
    services = _with_chosen_reader(tmp_path)
    passes = [_backend_read(f"p{k:02d}", str(1000 + k)) for k in range(40)]
    _add(services, jpeg, [*_typed(40, golden=8), *passes])
    for record in [r for r in services.records.list() if r.golden]:
        _fake(services).answers[record.id] = _digits(record)
    newest = passes[-8:]  # a fifth of 40 passes, the newest by id
    for record in newest:
        _fake(services).answers[record.id] = str(record.backend_digits)
    for record in newest[:4]:
        _fake(services).chosen_answers[record.id] = str(record.backend_digits)

    finished = run_job(_queue(services, {"epochs": 1, "device": "cpu"}), services)

    assert finished.result["live_exact"] == 1.0
    assert finished.result["chosen_live_exact"] == 0.5
    counts = finished.result["counts"]
    gate = finished.result["gate"]
    assert isinstance(counts, dict)
    assert isinstance(gate, dict)
    assert counts["live_for_digits"] == 8
    assert gate["promote"] is False
    assert "only 8 recent passes" in str(gate["reasons"])
    chosen = champion_of(services.models, DIGITS_TASK)
    assert chosen is not None
    assert chosen.ocr is not None
    assert chosen.ocr.live_images == 8  # the chosen reader is scored on the same passes


def test_the_newest_passes_are_never_trained_on(
    tmp_path: Path, jpeg: Callable[[int, int], bytes]
) -> None:
    services = _with_chosen_reader(tmp_path)
    passes = [_backend_read(f"p{k:02d}", str(1000 + k)) for k in range(40)]
    _add(services, jpeg, [*_typed(30, golden=5), *passes])
    run_job(_queue(services, {"epochs": 1, "device": "cpu"}), services)
    extra = _fake(services).extra_on
    assert not {f"p{k:02d}" for k in range(32, 40)} & set(extra)
    assert {f"p{k:02d}" for k in range(32)} <= set(extra)


def test_without_a_chosen_reader_the_job_fails_with_a_clear_message(
    tmp_path: Path, jpeg: Callable[[int, int], bytes]
) -> None:
    services = build_services(tmp_path)
    _add(services, jpeg, _typed(30, golden=5))
    finished = run_job(_queue(services), services)
    assert finished.status is JobStatus.FAILED
    assert "no chosen version" in finished.message


def test_without_golden_plates_it_trains_but_the_candidate_has_no_score(
    tmp_path: Path, jpeg: Callable[[int, int], bytes]
) -> None:
    services = _with_chosen_reader(tmp_path)
    _add(services, jpeg, _typed(30))
    finished = run_job(_queue(services, {"epochs": 1, "device": "cpu"}), services)
    assert finished.status is JobStatus.SUCCEEDED
    assert "exact" not in finished.result
    candidate = services.models.get(str(finished.result["model_id"]))
    assert candidate is not None
    assert candidate.ocr is None


def test_the_job_reports_its_progress(tmp_path: Path, jpeg: Callable[[int, int], bytes]) -> None:
    services = _with_chosen_reader(tmp_path)
    _add(services, jpeg, _typed(30, golden=5))
    seen: list[tuple[int, int]] = []
    original = services.jobs.save

    def spy(job: JobRecord) -> None:
        if job.progress is not None:
            seen.append((job.progress.step, job.progress.total))
        original(job)

    services.jobs.save = spy  # type: ignore[method-assign, assignment]  # test spy on the fake
    run_job(_queue(services, {"epochs": 3, "device": "cpu"}), services)
    assert (1, 3) in seen
    assert (3, 3) in seen


def test_both_readers_are_also_scored_by_the_kind_of_plate(
    tmp_path: Path, jpeg: Callable[[int, int], bytes]
) -> None:
    services = _with_chosen_reader(tmp_path)
    _add(services, jpeg, _typed(40, golden=8))
    golden = [r for r in services.records.list() if r.golden]
    for record in golden[:6]:
        _fake(services).answers[record.id] = _digits(record)
    for record in golden[:4]:
        _fake(services).chosen_answers[record.id] = _digits(record)

    finished = run_job(_queue(services, {"epochs": 2, "device": "cpu"}), services)

    candidate = services.models.get(str(finished.result["model_id"]))
    chosen = champion_of(services.models, DIGITS_TASK)
    assert candidate is not None
    assert candidate.ocr is not None
    assert chosen is not None
    assert chosen.ocr is not None
    assert sum(b.images for b in candidate.ocr.by_group.values()) == 8
    assert sum(b.images for b in chosen.ocr.by_group.values()) == 8
    assert sum(b.exact * b.images for b in candidate.ocr.by_group.values()) == 6
    assert sum(b.exact * b.images for b in chosen.ocr.by_group.values()) == 4


def test_the_training_is_asked_to_balance_plate_kinds_and_recolour_by_default(
    tmp_path: Path, jpeg: Callable[[int, int], bytes]
) -> None:
    services = _with_chosen_reader(tmp_path)
    _add(services, jpeg, _typed(40, golden=8))
    run_job(_queue(services, {"epochs": 1, "device": "cpu"}), services)
    asked = _fake(services).asked
    assert asked is not None
    assert (asked.balance, asked.recolour) == (0.5, True)
