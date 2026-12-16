from datetime import datetime, timezone

from anpr_core.records import ImageRecord, ReviewStatus
from anpr_hub.cached_records import CachedRecords
from test_cached_records import Clock, CountingStore, image

NOW = datetime(2026, 12, 16, 10, 0, 0, tzinfo=timezone.utc)


class Changes:
    """What the store reports as changed since a stamp: whatever the test put in `found`."""

    def __init__(self) -> None:
        self.found: list[ImageRecord] = []
        self.asked: list[str] = []

    def __call__(self, since: str) -> list[ImageRecord]:
        self.asked.append(since)
        return self.found


def make(
    full_every: float = 600,
) -> tuple[CachedRecords, CountingStore, Clock, Changes]:
    store, clock, changes = CountingStore(), Clock(), Changes()
    for n in "cab":
        store.save(image(n))
    cache = CachedRecords(store, 10, clock, changes, full_every=full_every, wall=lambda: NOW)
    return cache, store, clock, changes


def test_a_refresh_asks_only_for_what_changed_and_keeps_the_rest() -> None:
    cache, store, clock, changes = make()
    cache.list()
    changes.found = [image("b", ReviewStatus.REVIEWED), image("new")]
    clock.t = 10
    listed = {r.id: r.status for r in cache.list()}
    assert sorted(listed) == ["a", "b", "c", "new"]
    assert listed["b"] is ReviewStatus.REVIEWED
    assert store.reads == 1  # the first, full read only


def test_the_change_query_starts_a_minute_before_the_last_read_began() -> None:
    cache, _, clock, changes = make()
    cache.list()
    clock.t = 10
    cache.list()
    assert changes.asked == ["2026-12-16T09:59:00.000000Z"]


def test_everything_is_read_again_after_the_full_read_time() -> None:
    cache, store, clock, changes = make(full_every=100)
    cache.list()
    clock.t = 50
    cache.list()
    assert (store.reads, len(changes.asked)) == (1, 1)
    clock.t = 100
    cache.list()
    assert (store.reads, len(changes.asked)) == (2, 1)
    clock.t = 110  # the full read counts from its own time
    cache.list()
    assert (store.reads, len(changes.asked)) == (2, 2)


def test_a_save_made_during_a_refresh_wins_over_an_older_copy_the_store_returned() -> None:
    cache, _, clock, changes = make()
    cache.list()
    old_copy = image("a")

    def read_old_copy(since: str) -> list[ImageRecord]:
        cache.save(image("a", ReviewStatus.REVIEWED))
        return [old_copy]

    cache._changes = read_old_copy
    clock.t = 10
    assert next(r for r in cache.list() if r.id == "a").status is ReviewStatus.REVIEWED
    assert not changes.asked


def test_a_failed_change_read_caches_nothing_and_the_next_call_tries_again() -> None:
    cache, _, clock, changes = make()
    cache.list()

    def fail(since: str) -> list[ImageRecord]:
        raise OSError("store down")

    cache._changes = fail
    clock.t = 10
    try:
        cache.list()
    except OSError:
        pass
    else:
        raise AssertionError("the failure must show")
    cache._changes = changes
    changes.found = [image("late")]
    assert "late" in [r.id for r in cache.list()]


def test_without_a_change_source_every_refresh_reads_everything() -> None:
    store, clock = CountingStore(), Clock()
    store.save(image("a"))
    cache = CachedRecords(store, 10, clock)
    cache.list()
    clock.t = 10
    cache.list()
    assert store.reads == 2
