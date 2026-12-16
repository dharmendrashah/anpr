import pytest
from anpr_core.fakes import MemoryObjectStore
from set_picture_cache import CACHE_CONTROL, main, mark_all

PREFIX = "gs://anpr-hub-x/images/"


def store() -> MemoryObjectStore:
    return MemoryObjectStore(
        {
            f"{PREFIX}a.jpg": b"1",
            f"{PREFIX}b.JPG": b"2",
            f"{PREFIX}labels.json": b"{}",
            "gs://anpr-hub-x/models/w.pt": b"3",
        }
    )


def test_a_dry_run_counts_the_pictures_and_changes_nothing() -> None:
    files = store()
    assert mark_all(files, files, PREFIX, apply=False) == (2, 0)
    assert files.cache_control == {}


def test_applying_marks_only_the_pictures_under_the_prefix() -> None:
    files = store()
    assert mark_all(files, files, PREFIX, apply=True) == (2, 2)
    assert files.cache_control == {f"{PREFIX}a.jpg": CACHE_CONTROL, f"{PREFIX}b.JPG": CACHE_CONTROL}


def test_running_twice_gives_the_same_result() -> None:
    files = store()
    mark_all(files, files, PREFIX, apply=True)
    first = dict(files.cache_control)
    assert mark_all(files, files, PREFIX, apply=True) == (2, 2)
    assert files.cache_control == first


def test_a_picture_deleted_meanwhile_is_skipped() -> None:
    files = store()

    class Vanishing(MemoryObjectStore):
        def list_uris(self, prefix: str) -> list[str]:
            return [*super().list_uris(prefix), f"{PREFIX}gone.jpg"]

    listing = Vanishing(dict(files.files))
    assert mark_all(listing, listing, PREFIX, apply=True) == (3, 2)


def test_another_bucket_is_refused(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["--prefix", "gs://tmsvideo/recordings/"]) == 2
    assert "hub's own bucket" in capsys.readouterr().err
