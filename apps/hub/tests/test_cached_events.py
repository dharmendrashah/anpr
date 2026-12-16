from datetime import datetime, timedelta, timezone

import pytest
from anpr_core.edge import EdgeDecision, EdgeEvent
from anpr_core.errors import TooManyEvents
from anpr_core.fakes import MemoryEdgeEventRepository
from anpr_hub.cached_events import CachedEvents, wrap_events

NOW = datetime(2026, 12, 16, 10, 0, 0, tzinfo=timezone.utc)
STAMP = "%Y-%m-%dT%H:%M:%SZ"


def event(name: str, age_days: float, **changes: object) -> EdgeEvent:
    at = (NOW - timedelta(days=age_days)).strftime(STAMP)
    made = EdgeEvent(
        id=name,
        device_id="d",
        gate="g",
        camera_id="cam",
        captured_at=at,
        decision=EdgeDecision.READ,
        digits="1234",
    )
    return made.model_copy(update=changes)


class Clock:
    def __init__(self) -> None:
        self.t = 0.0

    def __call__(self) -> float:
        return self.t


class CountingStore(MemoryEdgeEventRepository):
    def __init__(self) -> None:
        super().__init__()
        self.reads = 0
        self.fail = False

    def list_between(
        self, start: datetime | None, end: datetime | None, limit: int | None = None
    ) -> list[EdgeEvent]:
        self.reads += 1
        if self.fail:
            raise OSError("store down")
        return super().list_between(start, end, limit)

    def list_since(self, since: str) -> list[EdgeEvent]:
        self.reads += 1
        return super().list_since(since)


class Changes:
    def __init__(self) -> None:
        self.found: list[EdgeEvent] = []
        self.asked: list[str] = []

    def __call__(self, since: str) -> list[EdgeEvent]:
        self.asked.append(since)
        return self.found


def make(
    days: int = 9, full_every: float = 600
) -> tuple[CachedEvents, CountingStore, Clock, Changes]:
    store, clock, changes = CountingStore(), Clock(), Changes()
    for name, age in (("new", 0.1), ("mid", 3), ("week", 6.5), ("old", 20)):
        store.save(event(name, age))
    cache = CachedEvents(
        store, changes, 10, clock, wall=lambda: NOW, days=days, full_every=full_every
    )
    return cache, store, clock, changes


def ids(found: list[EdgeEvent]) -> list[str]:
    return [e.id for e in found]


def week() -> datetime:
    return NOW - timedelta(days=7)


def test_a_week_is_read_once_and_then_served_from_memory() -> None:
    cache, store, clock, _ = make()
    assert ids(cache.list_between(week(), None)) == ["new", "mid", "week"]
    clock.t = 9
    assert ids(cache.list_between(week(), NOW - timedelta(days=1))) == ["mid", "week"]
    assert store.reads == 1


def test_a_window_that_starts_before_the_copy_is_read_from_the_store() -> None:
    cache, store, _, _ = make()
    cache.list_between(week(), None)
    assert ids(cache.list_between(NOW - timedelta(days=30), None)) == ["new", "mid", "week", "old"]
    assert ids(cache.list_between(None, None)) == ["new", "mid", "week", "old"]
    assert store.reads == 3


def test_a_refresh_asks_only_for_what_changed() -> None:
    cache, store, clock, changes = make()
    cache.list_between(week(), None)
    changes.found = [event("mid", 3, digits="9999"), event("fresh", 0.01), event("ancient", 30)]
    clock.t = 10
    found = {e.id: e.digits for e in cache.list_between(week(), None)}
    assert found == {"fresh": "1234", "new": "1234", "mid": "9999", "week": "1234"}
    assert changes.asked == ["2026-12-16T09:59:00.000000Z"]
    assert store.reads == 1


def test_everything_is_read_again_after_the_full_read_time() -> None:
    cache, store, clock, changes = make(full_every=100)
    cache.list_between(week(), None)
    clock.t = 100
    cache.list_between(week(), None)
    assert (store.reads, len(changes.asked)) == (2, 0)


def test_the_limit_is_kept() -> None:
    cache, _, _, _ = make()
    assert len(cache.list_between(week(), None, limit=3)) == 3
    with pytest.raises(TooManyEvents):
        cache.list_between(week(), None, limit=2)


def test_our_own_save_shows_at_once_and_reaches_the_store() -> None:
    cache, store, _, _ = make()
    cache.list_between(week(), None)
    cache.save(event("mid", 3, digits="5555"))
    cache.save(event("far", 30))  # older than the copy: stored, not kept
    found = {e.id: e.digits for e in cache.list_between(week(), None)}
    assert found["mid"] == "5555"
    assert "far" not in found
    assert store.get("far") is not None
    assert store.reads == 1


def test_a_save_made_before_the_first_read_is_found_by_it() -> None:
    cache, _, _, _ = make()
    cache.save(event("early", 1))
    assert "early" in ids(cache.list_between(week(), None))


def test_a_save_during_a_refresh_wins_over_an_older_copy_the_store_returned() -> None:
    cache, _, clock, changes = make()
    cache.list_between(week(), None)

    def read_old_copy(since: str) -> list[EdgeEvent]:
        cache.save(event("mid", 3, digits="7777"))
        return [event("mid", 3)]

    cache._changes = read_old_copy
    clock.t = 10
    found = {e.id: e.digits for e in cache.list_between(week(), None)}
    assert found["mid"] == "7777"
    assert not changes.asked


def test_a_failed_read_caches_nothing_and_the_next_call_tries_again() -> None:
    cache, store, _, _ = make()
    store.fail = True
    with pytest.raises(OSError, match="store down"):
        cache.list_between(week(), None)
    store.fail = False
    assert len(cache.list_between(week(), None)) == 3


def test_since_is_served_from_the_copy_newest_first() -> None:
    cache, store, _, _ = make()
    since = (NOW - timedelta(days=7)).strftime(STAMP)
    assert ids(cache.list_since(since)) == ["new", "mid", "week"]
    assert ids(cache.list_since(since)) == ["new", "mid", "week"]
    assert store.reads == 1


def test_since_close_to_the_start_of_the_copy_is_read_from_the_store() -> None:
    cache, store, _, _ = make()
    cache.list_between(week(), None)
    since = (NOW - timedelta(days=8.5)).strftime(
        STAMP
    )  # inside the copy, within a day of its start
    cache.list_since(since)
    assert store.reads == 2


def test_get_always_reads_the_store() -> None:
    cache, store, _, _ = make()
    cache.list_between(week(), None)
    store.save(event("mid", 3, digits="4444"))
    got = cache.get("mid")
    assert got is not None
    assert got.digits == "4444"


def test_no_time_means_no_cache() -> None:
    store = CountingStore()
    assert wrap_events(store, Changes(), 0, Clock()) is store
    assert isinstance(wrap_events(store, Changes(), 10, Clock()), CachedEvents)
