import sqlite3
import threading
import time
from pathlib import Path
from typing import Any

import pytest
import upload_device_images as up
from google.api_core.exceptions import PreconditionFailed


class FakeBlob:
    def __init__(self, store: dict[str, int], lock: threading.Lock, name: str, failing: set[str]):
        self._store, self._lock, self._name, self._failing = store, lock, name, failing

    def upload_from_filename(
        self, path: str, content_type: str | None = None, if_generation_match: int | None = None
    ) -> None:
        assert if_generation_match == 0, "uploads must never overwrite"
        assert content_type == "image/jpeg"
        if self._name in self._failing:
            raise OSError("network down")
        with self._lock:
            if self._name in self._store:
                # google-api-core exceptions have no type hints
                raise PreconditionFailed("already exists")  # type: ignore[no-untyped-call]
            self._store[self._name] = Path(path).stat().st_size


class FakeBucket:
    def __init__(self, failing: set[str] | None = None) -> None:
        self.objects: dict[str, int] = {}
        self._lock = threading.Lock()
        self._failing = failing or set()

    def blob(self, name: str) -> FakeBlob:
        return FakeBlob(self.objects, self._lock, name, self._failing)


@pytest.fixture
def device(tmp_path: Path) -> tuple[Path, Path]:
    """A fake device: a snapshots folder with 3 images and a database that lists 4 (one missing)."""
    snapshots = tmp_path / "snapshots"
    snapshots.mkdir()
    names = [
        "20260922_095730_241424_1858_plate.jpg",
        "20260922_095730_241424_1858_vehicle.jpg",
        "20260923_101500_000001_3404YD_plate.jpg",
    ]
    for name in names:
        (snapshots / name).write_bytes(b"\xff\xd8" + name.encode())
    db = tmp_path / "anpr_detections.db"
    con = sqlite3.connect(db)
    con.execute("CREATE TABLE anpr_detections (plate_image_path TEXT, vehicle_image_path TEXT)")
    con.execute("CREATE TABLE detection_photos (path TEXT)")
    con.executemany(
        "INSERT INTO anpr_detections VALUES (?, ?)",
        [
            (f"/gone/{names[0]}", f"/gone/{names[1]}"),  # not at the recorded path: found by name
            (str(snapshots / names[2]), "/gone/20260924_000000_000000_9999_vehicle.jpg"),  # missing
        ],
    )
    con.execute("INSERT INTO detection_photos VALUES (?)", (str(snapshots / names[0]),))
    con.commit()
    con.close()
    return db, snapshots


def test_object_names_keep_the_original_file_name_and_use_the_date_folder() -> None:
    name = up.object_name_for("images/sohar/", "wb1-right", "20260922_095730_241424_1858_plate.jpg")
    assert name == "images/sohar/wb1-right/2026-09-22/20260922_095730_241424_1858_plate.jpg"


def test_a_file_without_a_date_goes_to_the_undated_folder() -> None:
    assert up.object_name_for("p", "d", "weird.jpg") == "p/d/undated/weird.jpg"


def test_reads_paths_read_only_without_duplicates(device: tuple[Path, Path]) -> None:
    db, _ = device
    paths = up.read_image_paths(db, include_photos=True)
    assert len(paths) == len(set(paths))
    assert any(p.endswith("3404YD_plate.jpg") for p in paths)


def test_photos_are_only_included_when_asked(device: tuple[Path, Path]) -> None:
    db, snapshots = device
    photo = str(snapshots / "20260922_095730_241424_1858_plate.jpg")
    assert photo not in up.read_image_paths(db, include_photos=False)
    assert photo in up.read_image_paths(db, include_photos=True)


def test_plan_finds_files_by_name_counts_missing_and_applies_since(
    device: tuple[Path, Path],
) -> None:
    db, snapshots = device
    paths = up.read_image_paths(db, include_photos=False)
    items, missing, too_old = up.build_plan(paths, snapshots, "images/sohar", "wb1-right", None)
    assert (len(items), missing, too_old) == (3, 1, 0)
    items, _, too_old = up.build_plan(paths, snapshots, "images/sohar", "wb1-right", "2026-09-23")
    assert [i.local.name for i in items] == ["20260923_101500_000001_3404YD_plate.jpg"]
    assert too_old == 2


def test_upload_is_idempotent_and_never_overwrites(device: tuple[Path, Path]) -> None:
    db, snapshots = device
    items, _, _ = up.build_plan(
        up.read_image_paths(db, include_photos=False), snapshots, "p", "d", None
    )
    bucket: Any = FakeBucket()
    counts, errors = up.run_upload(bucket, items, workers=2)
    assert (counts["uploaded"], counts["exists"], errors) == (3, 0, [])
    counts, errors = up.run_upload(bucket, items, workers=2)
    assert (counts["uploaded"], counts["exists"], errors) == (0, 3, [])


def test_a_permanent_failure_is_reported_without_stopping_the_rest(
    device: tuple[Path, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(time, "sleep", lambda _seconds: None)
    db, snapshots = device
    items, _, _ = up.build_plan(
        up.read_image_paths(db, include_photos=False), snapshots, "p", "d", None
    )
    bucket: Any = FakeBucket(failing={items[0].object_name})
    counts, errors = up.run_upload(bucket, items, workers=2)
    assert (counts["uploaded"], counts["failed"]) == (2, 1)
    assert "network down" in errors[0]


def test_dry_run_uploads_nothing_and_needs_no_credentials(
    device: tuple[Path, Path], capsys: pytest.CaptureFixture[str]
) -> None:
    db, snapshots = device
    code = up.main(
        ["--device", "wb1-right", "--db", str(db), "--snapshots-dir", str(snapshots), "--dry-run"]
    )
    assert code == 0
    assert "Dry run: nothing was uploaded." in capsys.readouterr().out


@pytest.mark.parametrize(
    "args", [["--device", "WB 1"], ["--device", "wb1", "--since", "yesterday"]]
)
def test_bad_arguments_are_rejected(args: list[str], tmp_path: Path) -> None:
    db = tmp_path / "x.db"
    db.write_bytes(b"")
    assert up.main([*args, "--db", str(db), "--dry-run"]) == 2


def test_a_missing_database_is_reported() -> None:
    assert up.main(["--device", "wb1", "--db", "/nope/none.db", "--dry-run"]) == 2
