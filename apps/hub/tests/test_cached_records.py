import threading

import pytest
from anpr_core.fakes import MemoryRecordRepository
from anpr_core.records import ImageRecord, ReviewStatus
from anpr_hub.cached_records import CachedRecords, wrap_records
from hub_support import build_hub


def image(image_id: str, status: ReviewStatus = ReviewStatus.NEW, **changes: object) -> ImageRecord:
    record = ImageRecord(
        id=image_id,
        uri=f"gs://hub/images/{image_id}.jpg",
        width=100,
        height=50,
        device="d",
        group=image_id,
        status=status,
    )
    return record.model_copy(update=changes)


class Clock:
    def __init__(self) -> None:
        self.t = 0.0

    def __call__(self) -> float:
        return self.t


class CountingStore(MemoryRecordRepository):
    def __init__(self) -> None:
        super().__init__()
        self.reads = 0
        self.fail = False
        self.on_read: object = None

    def list(self, status: ReviewStatus | None = None) -> list[ImageRecord]:
        self.reads += 1
        if self.fail:
            raise OSError("store down")
        found = super().list(status)
        if callable(self.on_read):
            self.on_read()
        return found


def make(ttl: float = 10) -> tuple[CachedRecords, CountingStore, Clock]:
    store, clock = CountingStore(), Clock()
    for n in "cab":
        store.save(image(n))
    return CachedRecords(store, ttl, clock), store, clock


def test_a_list_within_the_time_is_served_without_reading_the_store() -> None:
    cache, store, clock = make()
    assert [r.id for r in cache.list()] == ["a", "b", "c"]
    clock.t = 9.9
    cache.list()
    assert store.reads == 1
    clock.t = 10
    cache.list()
    assert store.reads == 2


def test_a_status_list_is_a_filter_of_the_one_copy() -> None:
    cache, store, _ = make()
    store.save(image("p", ReviewStatus.PROPOSED))
    cache.list()
    assert [r.id for r in cache.list(ReviewStatus.PROPOSED)] == ["p"]
    assert [r.id for r in cache.list(ReviewStatus.NEW)] == ["a", "b", "c"]
    assert store.reads == 1


def test_an_empty_store_is_cached_too() -> None:
    cache = CachedRecords(CountingStore(), 10, Clock())
    cache.list()
    cache.list()
    assert isinstance(cache._store, CountingStore)
    assert cache._store.reads == 1


def test_our_own_save_shows_at_once_and_reaches_the_store() -> None:
    cache, store, _ = make()
    cache.list()
    cache.save(image("b", ReviewStatus.REVIEWED))
    cache.save(image("z"))
    listed = {r.id: r.status for r in cache.list()}
    assert listed["b"] is ReviewStatus.REVIEWED
    assert "z" in listed
    assert store.get("z") is not None
    assert store.reads == 1


def test_a_record_changed_after_saving_does_not_change_the_cache() -> None:
    cache, _, _ = make()
    cache.list()
    record = image("a")
    cache.save(record)
    record.status = ReviewStatus.UNUSABLE
    assert next(r for r in cache.list() if r.id == "a").status is ReviewStatus.NEW


def test_a_write_by_someone_else_shows_after_the_time_runs_out() -> None:
    cache, store, clock = make()
    cache.list()
    store.save(image("late"))
    assert "late" not in [r.id for r in cache.list()]
    clock.t = 10
    assert "late" in [r.id for r in cache.list()]


def test_get_always_reads_the_store() -> None:
    cache, store, _ = make()
    cache.list()
    store.save(image("a", ReviewStatus.REVIEWED))
    got = cache.get("a")
    assert got is not None
    assert got.status is ReviewStatus.REVIEWED


def test_sorting_the_returned_list_does_not_change_the_cache() -> None:
    cache, _, _ = make()
    cache.list().reverse()
    assert [r.id for r in cache.list()] == ["a", "b", "c"]


def test_a_failed_read_caches_nothing_and_the_next_call_tries_again() -> None:
    cache, store, _ = make()
    store.fail = True
    with pytest.raises(OSError, match="store down"):
        cache.list()
    store.fail = False
    assert len(cache.list()) == 3
    assert store.reads == 2


def test_a_save_made_during_a_refresh_is_kept_and_does_not_wait_for_it() -> None:
    cache, store, _ = make()
    saved = threading.Event()

    def during_read() -> None:
        def save_then_signal() -> None:
            cache.save(image("mid"))
            saved.set()

        worker = threading.Thread(target=save_then_signal)
        worker.start()
        assert saved.wait(2), "the save waited for the read"
        worker.join()

    store.on_read = during_read
    listed = [r.id for r in cache.list()]
    assert "mid" in listed
    assert "mid" in [r.id for r in cache.list()]


def test_many_requests_after_expiry_cause_one_read() -> None:
    cache, store, clock = make()
    cache.list()
    clock.t = 11
    gate = threading.Event()
    store.on_read = lambda: gate.wait(2)
    results: list[int] = []
    threads = [threading.Thread(target=lambda: results.append(len(cache.list()))) for _ in range(6)]
    for t in threads:
        t.start()
    gate.set()
    for t in threads:
        t.join()
    assert results == [3] * 6
    assert store.reads == 2


def test_no_time_means_no_cache() -> None:
    store = CountingStore()
    cached, fresh = wrap_records(store, 0, Clock())
    assert cached is store
    assert fresh is store


def test_the_fresh_repository_is_the_raw_store() -> None:
    store = CountingStore()
    cached, fresh = wrap_records(store, 10, Clock())
    assert isinstance(cached, CachedRecords)
    assert fresh is store


def test_the_hub_sees_a_save_made_through_the_edge_side_at_once() -> None:
    clock = Clock()
    world = build_hub(cache_ttl=10, cache_clock=clock)
    assert world.cached is not None
    assert world.call("GET", "/api/images", query={"status": "new"}).body["total"] == 0  # type: ignore[index]
    world.cached.save(image("one"))
    assert world.call("GET", "/api/images", query={"status": "new"}).body["total"] == 1  # type: ignore[index]


def test_the_hub_listing_does_not_change_cached_records() -> None:
    world = build_hub(cache_ttl=10, cache_clock=Clock())
    assert world.cached is not None
    world.cached.save(image("a", ReviewStatus.PROPOSED))
    before = [r.model_dump() for r in world.cached.list()]
    for path, query in (
        ("/api/images", {"status": "proposed"}),
        ("/api/images", {}),
        ("/api/stats", {}),
    ):
        assert world.call("GET", path, query=query).status == 200
    assert [r.model_dump() for r in world.cached.list()] == before


def test_golden_sampling_counts_what_is_really_there() -> None:
    world = build_hub(cache_ttl=10, cache_clock=Clock())
    assert world.cached is not None
    for n in range(40):
        world.records.save(image(f"r{n:02d}", ReviewStatus.REVIEWED, plate_text="1"))
    world.cached.list()  # a stale copy that knows of no golden image
    for n in range(20):
        world.records.save(image(f"g{n:02d}", ReviewStatus.REVIEWED, golden=True, plate_text="1"))
    body = world.call("POST", "/api/golden/sample", {"count": 20}).body
    assert body == {"added": 0, "golden_total": 20}


def test_exam_sampling_counts_what_is_really_there() -> None:
    world = build_hub(cache_ttl=10, cache_clock=Clock())
    assert world.cached is not None
    world.cached.list()
    world.records.save(image("e", ReviewStatus.REVIEWED, exam=True))
    body = world.call("POST", "/api/exam/sample", {"non_fronts": 0, "fronts": 0}).body
    assert body["exam_total"] == 1  # type: ignore[index]
