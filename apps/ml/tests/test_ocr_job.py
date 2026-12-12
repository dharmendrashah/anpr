import io
import json
from collections.abc import Callable
from pathlib import Path

import pytest
from anpr_core.boxes import Box
from anpr_core.jobs import JobKind, JobRecord, JobStatus
from anpr_core.labels import Annotation
from anpr_core.models import ModelStatus
from anpr_core.ocr import OCR_TASK
from anpr_core.records import ImageRecord, ReviewStatus
from anpr_core.registry import champion_of
from anpr_ml.dataset import DatasetError
from anpr_ml.handlers import Services
from anpr_ml.ocr_dataset import (
    PLATE_HEIGHT,
    PLATE_WIDTH,
    cut_plate,
    cut_plate_from_image,
    edge_strength,
    export_ocr_dataset,
)
from anpr_ml.runner import run_job
from PIL import Image, ImageFilter
from pydantic import JsonValue
from support import NOW, FakeOcr, build_services


def _plate_record(
    name: str, text: str | None, *, golden: bool = False, unreadable: bool = False
) -> ImageRecord:
    return ImageRecord(
        id=name,
        uri=f"gs://hub/images/{name}.jpg",
        width=640,
        height=480,
        device="d",
        group=name,
        status=ReviewStatus.REVIEWED,
        golden=golden,
        plate_text=text,
        plate_unreadable=unreadable,
        annotations=[
            Annotation(class_id=1, box=Box(cx=0.5, cy=0.4, w=0.6, h=0.6)),
            Annotation(class_id=0, box=Box(cx=0.5, cy=0.6, w=0.2, h=0.08)),
        ],
    )


def _add(services: Services, jpeg: Callable[[int, int], bytes], records: list[ImageRecord]) -> None:
    for record in records:
        services.store.write_bytes(record.uri, jpeg(640, 480))
        services.records.save(record)


def _typed(n: int, golden: int = 0) -> list[ImageRecord]:
    return [_plate_record(f"p{k:03d}", f"{1000 + k}AK", golden=k < golden) for k in range(n)]


def test_a_plate_is_cut_from_the_frame_at_one_size(jpeg: Callable[[int, int], bytes]) -> None:
    plate = cut_plate(jpeg(640, 480), _plate_record("a", "1871"))
    assert plate.size == (PLATE_WIDTH, PLATE_HEIGHT)


def test_the_same_plate_is_cut_from_a_file_and_from_a_decoded_frame(
    jpeg: Callable[[int, int], bytes],
) -> None:
    """The gate devices cut from decoded frames; the training data from stored photos."""
    record = _plate_record("a", "1871")
    plate_box = record.annotations[1].box
    from_file = cut_plate(jpeg(640, 480), record)
    from_frame = cut_plate_from_image(
        Image.open(io.BytesIO(jpeg(640, 480))).convert("RGB"), plate_box
    )
    assert from_frame.tobytes() == from_file.tobytes()
    with pytest.raises(DatasetError, match="too small"):
        cut_plate_from_image(Image.new("RGB", (640, 480)), Box(cx=0.5, cy=0.5, w=0.001, h=0.001))


def test_an_image_without_a_plate_box_or_with_a_tiny_one_cannot_be_cut(
    jpeg: Callable[[int, int], bytes],
) -> None:
    no_box = _plate_record("a", "1871").model_copy(update={"annotations": []})
    with pytest.raises(DatasetError, match="no plate box"):
        cut_plate(jpeg(640, 480), no_box)
    tiny = _plate_record("b", "1871").model_copy(
        update={"annotations": [Annotation(class_id=0, box=Box(cx=0.5, cy=0.5, w=0.001, h=0.001))]}
    )
    with pytest.raises(DatasetError, match="too small"):
        cut_plate(jpeg(640, 480), tiny)


def test_a_smeared_plate_scores_lower_than_a_sharp_one() -> None:
    sharp = Image.new("RGB", (192, 64), (60, 60, 60))
    for x in range(10, 180, 12):
        sharp.paste((240, 240, 240), (x, 10, x + 5, 54))  # bold vertical strokes, like digits
    smeared = sharp.filter(ImageFilter.BoxBlur(9))
    assert edge_strength(sharp) > 1.3 > edge_strength(smeared)


def test_the_data_set_has_one_picture_per_typed_plate_and_a_manifest(
    tmp_path: Path, jpeg: Callable[[int, int], bytes]
) -> None:
    services = build_services(tmp_path)
    records = [
        *_typed(40, golden=6),
        _plate_record("blank", None),
        _plate_record("smear", None, unreadable=True),
    ]
    _add(services, jpeg, records)
    manifest = export_ocr_dataset(services.records.list(), services.store, tmp_path / "ocr")
    assert manifest.counts["golden"] == 6
    assert manifest.counts["train"] + manifest.counts["val"] == 34
    assert (tmp_path / "ocr" / "manifest.json").is_file()
    on_disk = json.loads((tmp_path / "ocr" / "manifest.json").read_text())
    assert len(on_disk["items"]) == 40  # untyped and unreadable plates are not in it
    assert all((tmp_path / "ocr" / item.file).is_file() for item in manifest.items)
    assert manifest.golden_version is not None


def test_the_data_set_version_changes_when_a_text_is_corrected(
    tmp_path: Path, jpeg: Callable[[int, int], bytes]
) -> None:
    services = build_services(tmp_path)
    _add(services, jpeg, _typed(30, golden=5))
    first = export_ocr_dataset(services.records.list(), services.store, tmp_path / "a")
    fixed = services.records.get("p010")
    assert fixed is not None
    fixed.plate_text = "9999ZZ"
    services.records.save(fixed)
    second = export_ocr_dataset(services.records.list(), services.store, tmp_path / "b")
    assert first.version != second.version


def test_there_is_nothing_to_train_on_until_plates_are_typed(
    tmp_path: Path, jpeg: Callable[[int, int], bytes]
) -> None:
    services = build_services(tmp_path)
    _add(services, jpeg, [_plate_record("a", None)])
    with pytest.raises(DatasetError, match="type the plate numbers"):
        export_ocr_dataset(services.records.list(), services.store, tmp_path / "ocr")


def _device_named(name: str, token: str, **changes: object) -> ImageRecord:
    """A reviewed photo whose file name carries the device's own read, like the real ones."""
    record = _plate_record(name, None)
    return record.model_copy(
        update={"uri": f"gs://hub/images/20261128_061953_947445_{token}_vehicle.jpg", **changes}
    )


def test_photos_with_a_device_read_become_weak_pretraining_plates(
    tmp_path: Path, jpeg: Callable[[int, int], bytes]
) -> None:
    services = build_services(tmp_path)
    records = [
        *_typed(30, golden=5),
        _device_named("w1", "4471TH"),  # digits 4471: the letters are dropped
        _device_named("w2", "5528"),
        _device_named("auto", "7712AK", status=ReviewStatus.AUTO_ACCEPTED),
        _device_named("no-read", "xyz"),  # the file name has no usable read
        _device_named("short", "12"),  # too few digits to trust
        _device_named("blurred", "6601", plate_unreadable=True),
        _device_named("no-box", "8803", annotations=[]),
        _device_named("new", "9904", status=ReviewStatus.NEW),
    ]
    _add(services, jpeg, records)
    manifest = export_ocr_dataset(services.records.list(), services.store, tmp_path / "ocr")
    weak = {item.id: item.text for item in manifest.of_split("weak")}
    assert weak == {"w1": "4471", "w2": "5528", "auto": "7712"}
    assert manifest.counts["weak"] == 3
    assert all((tmp_path / "ocr" / item.file).is_file() for item in manifest.of_split("weak"))


def _backend_read(name: str, digits: str, **changes: object) -> ImageRecord:
    return _plate_record(name, None).model_copy(
        update={
            "status": ReviewStatus.NEW,
            "annotations": [],
            "backend_digits": digits,
            "backend_plate": Box(cx=0.5, cy=0.6, w=0.2, h=0.08),
            **changes,
        }
    )


def test_backend_confirmed_plates_are_kept_a_few_per_plate_and_never_typed(
    tmp_path: Path, jpeg: Callable[[int, int], bytes]
) -> None:
    services = build_services(tmp_path)
    golden = _plate_record("g", "1871WA", golden=True)
    records = [
        *_typed(30),
        golden,
        *[_backend_read(f"same{k:02d}", "3344") for k in range(11)],  # one truck passing again
        _backend_read("other", "5566"),
        _backend_read("like-golden", "1871"),
        _backend_read("blurred", "7788", plate_unreadable=True),
        _backend_read("typed-later", "9900", plate_text="9900AK"),
    ]
    _add(services, jpeg, records)
    manifest = export_ocr_dataset(services.records.list(), services.store, tmp_path / "ocr")
    kept = {item.id: item.text for item in manifest.of_split("verified")}
    live = {item.id for item in manifest.of_split("live")}
    assert live == {"same09", "same10"}  # the newest fifth of 13 passes (here: the last ids)
    assert kept == {
        **{f"same{k:02d}": "3344" for k in range(8)},
        "other": "5566",
        "like-golden": "1871",  # a golden plate's digits no longer keep a pass out
    }
    assert manifest.live_version is not None
    assert all((tmp_path / "ocr" / item.file).is_file() for item in manifest.of_split("verified"))


def test_a_photo_that_reads_like_a_golden_plate_is_kept_out_of_pretraining(
    tmp_path: Path, jpeg: Callable[[int, int], bytes]
) -> None:
    services = build_services(tmp_path)
    golden = _plate_record("g", "1871WA", golden=True)
    records = [*_typed(30), golden, _device_named("same", "1871MA"), _device_named("other", "2222")]
    _add(services, jpeg, records)
    manifest = export_ocr_dataset(services.records.list(), services.store, tmp_path / "ocr")
    assert {i.id for i in manifest.of_split("weak")} == {"other"}  # "same" shares the golden digits


def test_the_data_set_version_counts_the_weak_plates_too(
    tmp_path: Path, jpeg: Callable[[int, int], bytes]
) -> None:
    services = build_services(tmp_path)
    _add(services, jpeg, [*_typed(30, golden=5), _device_named("w1", "4471")])
    first = export_ocr_dataset(services.records.list(), services.store, tmp_path / "a")
    _add(services, jpeg, [_device_named("w2", "5528")])
    second = export_ocr_dataset(services.records.list(), services.store, tmp_path / "b")
    assert first.version != second.version


def test_the_weak_plates_are_given_to_the_trainer_and_the_setting_reaches_it(
    tmp_path: Path, jpeg: Callable[[int, int], bytes]
) -> None:
    services = build_services(tmp_path)
    _add(services, jpeg, [*_typed(30, golden=5), _device_named("w1", "4471")])
    finished = run_job(
        _queue(services, {"epochs": 2, "device": "cpu", "pretrain_epochs": 7}), services
    )
    assert _fake(services).weak_on == ["w1"]
    assert _fake(services).pretrain_asked == 7
    counts = finished.result["counts"]
    assert isinstance(counts, dict)
    assert counts["weak"] == 1


def _queue(services: Services, params: dict[str, JsonValue] | None = None) -> str:
    services.jobs.save(
        JobRecord(id="job1", kind=JobKind.TRAIN_OCR, params=params or {}, created_at=NOW)
    )
    return "job1"


def _fake(services: Services) -> FakeOcr:
    assert isinstance(services.ocr, FakeOcr)
    return services.ocr


def test_the_job_trains_measures_on_the_golden_plates_and_registers_a_candidate(
    tmp_path: Path, jpeg: Callable[[int, int], bytes]
) -> None:
    services = build_services(tmp_path)
    _add(services, jpeg, _typed(40, golden=8))
    golden = [r for r in services.records.list() if r.golden]
    for record in golden[:6]:
        _fake(services).answers[record.id] = str(record.plate_text)  # six right, two wrong ("0000")
    finished = run_job(_queue(services, {"epochs": 3, "device": "cpu"}), services)

    assert finished.status is JobStatus.SUCCEEDED
    assert finished.result["exact"] == 0.75
    counts = finished.result["counts"]
    assert isinstance(counts, dict)
    assert counts["golden"] == 8
    candidate = services.models.get(str(finished.result["model_id"]))
    assert candidate is not None
    assert (candidate.task, candidate.status) == (OCR_TASK, ModelStatus.CANDIDATE)
    assert candidate.ocr is not None
    assert (candidate.ocr.images, candidate.ocr.exact) == (8, 0.75)
    assert services.store.read_bytes(candidate.weights_uri).startswith(b"reader:")


def test_golden_plates_are_never_trained_on(
    tmp_path: Path, jpeg: Callable[[int, int], bytes]
) -> None:
    services = build_services(tmp_path)
    records = _typed(30, golden=5)
    records.append(
        _plate_record("again", records[0].plate_text, golden=False)
    )  # same plate as a golden one
    _add(services, jpeg, records)
    run_job(_queue(services, {"epochs": 1, "device": "cpu"}), services)
    seen = set(_fake(services).trained_on) | set(_fake(services).validated_on)
    golden_ids = {r.id for r in services.records.list() if r.golden}
    assert not seen & golden_ids
    assert "again" not in seen  # another photo of a golden plate is kept out of training too


def test_without_golden_plates_the_reader_is_trained_but_not_measured(
    tmp_path: Path, jpeg: Callable[[int, int], bytes]
) -> None:
    services = build_services(tmp_path)
    _add(services, jpeg, _typed(30))
    finished = run_job(_queue(services, {"epochs": 1, "device": "cpu"}), services)
    assert finished.status is JobStatus.SUCCEEDED
    assert "exact" not in finished.result
    candidate = services.models.get(str(finished.result["model_id"]))
    assert candidate is not None
    assert candidate.ocr is None  # it cannot be promoted until a golden set of typed plates exists


def test_the_blur_practice_setting_reaches_the_reader(
    tmp_path: Path, jpeg: Callable[[int, int], bytes]
) -> None:
    services = build_services(tmp_path)
    _add(services, jpeg, _typed(30, golden=5))
    run_job(_queue(services, {"epochs": 1, "device": "cpu", "augmentation": 0.4}), services)
    assert _fake(services).augmentation_asked == 0.4


def test_the_job_reports_its_progress(tmp_path: Path, jpeg: Callable[[int, int], bytes]) -> None:
    services = build_services(tmp_path)
    _add(services, jpeg, _typed(30, golden=5))
    seen: list[tuple[int, int]] = []
    original = services.jobs.save

    def spy(job: JobRecord) -> None:
        if job.progress is not None:
            seen.append((job.progress.step, job.progress.total))
        original(job)

    services.jobs.save = spy  # type: ignore[method-assign, assignment]  # test spy on the fake
    run_job(_queue(services, {"epochs": 3, "device": "cpu"}), services)
    assert seen == [(1, 3), (2, 3), (3, 3)]


def test_a_new_reader_remembers_the_one_it_replaces(
    tmp_path: Path, jpeg: Callable[[int, int], bytes]
) -> None:
    services = build_services(tmp_path)
    _add(services, jpeg, _typed(30, golden=5))
    first = run_job(_queue(services, {"epochs": 1, "device": "cpu"}), services)
    first_id = str(first.result["model_id"])
    services.models.save(
        services.models.get(first_id).model_copy(update={"status": ModelStatus.CHAMPION})  # type: ignore[union-attr]
    )
    services.jobs.save(
        JobRecord(
            id="job2", kind=JobKind.TRAIN_OCR, params={"epochs": 2, "device": "cpu"}, created_at=NOW
        )
    )
    _fake(services).answers = {
        r.id: "1" for r in services.records.list()
    }  # different answers, different weights
    second = run_job("job2", services)
    candidate = services.models.get(str(second.result["model_id"]))
    assert candidate is not None
    champion = champion_of(services.models, OCR_TASK)
    assert champion is not None
    assert candidate.parent_id == champion.id


def test_untyped_data_fails_the_job_with_a_clear_message(
    tmp_path: Path, jpeg: Callable[[int, int], bytes]
) -> None:
    services = build_services(tmp_path)
    _add(services, jpeg, [_plate_record("a", None)])
    finished = run_job(_queue(services), services)
    assert finished.status is JobStatus.FAILED
    assert "type the plate numbers" in finished.message


def test_the_exam_its_truck_and_its_plate_never_reach_any_reading_tier(
    tmp_path: Path, jpeg: Callable[[int, int], bytes]
) -> None:
    services = build_services(tmp_path)
    exam = _plate_record("exam", "4471AK").model_copy(update={"exam": True})
    records = [
        *_typed(30),
        exam,
        _plate_record("same-plate", "4471TH"),
        _backend_read("backend-same-plate", "4471"),
        _device_named("weak-same-plate", "4471MA"),
        _backend_read("backend-other", "6655"),
    ]
    _add(services, jpeg, records)
    manifest = export_ocr_dataset(services.records.list(), services.store, tmp_path / "ocr")
    used = {item.id for item in manifest.items}
    assert used & {"exam", "same-plate", "backend-same-plate", "weak-same-plate"} == set()
    assert "backend-other" in used
