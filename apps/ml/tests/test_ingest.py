from collections.abc import Callable

import pytest
from anpr_core.fakes import MemoryObjectStore, MemoryRecordRepository
from anpr_core.records import ReviewStatus
from anpr_ml.ingest import device_of, image_size, ingest_images

PREFIX = "gs://tmsvideo/images/sohar/"
FRAME = f"{PREFIX}wb1-right/2026-09-22/20260922_095730_241424_1858_vehicle.jpg"
CROP = f"{PREFIX}wb1-right/2026-09-22/20260922_095730_241424_1858_plate.jpg"

Jpeg = Callable[[int, int], bytes]


def _setup(files: dict[str, bytes]) -> tuple[MemoryObjectStore, MemoryRecordRepository]:
    return MemoryObjectStore(files), MemoryRecordRepository()


def test_only_full_frames_are_added_and_crops_are_skipped(jpeg: Jpeg) -> None:
    store, repo = _setup({FRAME: jpeg(64, 48), CROP: jpeg(20, 10)})
    report = ingest_images(store, repo, PREFIX)
    assert (report.added, report.skipped, report.existing, report.failed) == (1, 1, 0, 0)
    [record] = repo.list()
    assert (record.width, record.height) == (64, 48)
    assert record.device == "wb1-right"
    assert record.group == "wb1-right/20260922/1858"
    assert record.status is ReviewStatus.NEW


def test_running_twice_never_duplicates(jpeg: Jpeg) -> None:
    store, repo = _setup({FRAME: jpeg(64, 48)})
    ingest_images(store, repo, PREFIX)
    report = ingest_images(store, repo, PREFIX)
    assert (report.added, report.existing) == (0, 1)
    assert len(repo.list()) == 1


def test_a_corrupt_image_is_reported_and_does_not_stop_the_run(jpeg: Jpeg) -> None:
    good = f"{PREFIX}wb1-right/2026-09-22/20260922_100000_000001_2222_vehicle.jpg"
    store, repo = _setup({FRAME: b"this is not a jpeg", good: jpeg(64, 48)})
    report = ingest_images(store, repo, PREFIX)
    assert (report.added, report.failed) == (1, 1)


def test_an_empty_store_adds_nothing() -> None:
    report = ingest_images(*_setup({}), PREFIX)
    assert (report.added, report.existing, report.skipped, report.failed) == (0, 0, 0, 0)


def test_device_is_read_from_the_path() -> None:
    assert device_of(FRAME) == "wb1-right"
    assert device_of("file.jpg") == "unknown"


def test_image_size_is_read_and_non_images_are_rejected(jpeg: Jpeg) -> None:
    assert image_size(jpeg(30, 20)) == (30, 20)
    with pytest.raises(ValueError, match="readable"):
        image_size(b"nope")
