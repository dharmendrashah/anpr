"""A record repository that keeps the full list of images for a few seconds.

Reading every record from the store takes about 3 seconds, and every list, count and total needs
all of them. So `list` is served from one copy that is at most `ttl` seconds old. There is no
background refresh: the first `list` after the copy expires reads the store, and the requests that
arrive meanwhile wait for that one read.

Our own saves show at once. Saves made by another process (an ML worker, another instance) show
up to `ttl` seconds late. `get` always reads the store, so a save never starts from stale data.

`list` returns the cached records themselves, not copies: a caller that changes a record must take
it from `get`, or copy it first.
"""

from __future__ import annotations

import threading
from collections.abc import Callable

from anpr_core.ports import RecordRepository
from anpr_core.records import ImageRecord, ReviewStatus


class CachedRecords:
    def __init__(self, store: RecordRepository, ttl: float, clock: Callable[[], float]) -> None:
        self._store = store
        self._ttl = ttl
        self._clock = clock
        self._data = threading.Lock()  # guards everything below; never held across a store read
        self._refresh = threading.Lock()  # held across the store read: one reader at a time
        self._records: dict[str, ImageRecord] | None = None
        self._loaded_at = 0.0
        self._saved_meanwhile: list[ImageRecord] | None = None  # saves made during a refresh

    def _current(self) -> list[ImageRecord] | None:
        with self._data:
            if self._records is None or self._clock() - self._loaded_at >= self._ttl:
                return None
            return sorted(self._records.values(), key=lambda r: r.id)

    def _reload(self) -> list[ImageRecord]:
        with self._refresh:
            current = self._current()
            if current is not None:  # another request refreshed while this one waited
                return current
            with self._data:
                self._saved_meanwhile = []
            loaded: dict[str, ImageRecord] | None = None
            try:
                loaded = {r.id: r for r in self._store.list()}
            finally:  # a failed read caches nothing, and the log of saves is closed either way
                with self._data:
                    replay = self._saved_meanwhile or []
                    self._saved_meanwhile = None
                    if loaded is not None:
                        for record in replay:
                            loaded[record.id] = record
                        self._records = loaded
                        self._loaded_at = self._clock()
            return sorted(loaded.values(), key=lambda r: r.id)

    def get(self, image_id: str) -> ImageRecord | None:
        return self._store.get(image_id)

    def list(self, status: ReviewStatus | None = None) -> list[ImageRecord]:
        everything = self._current()
        if everything is None:
            everything = self._reload()
        if status is None:
            return everything
        return [r for r in everything if r.status is status]

    def save(self, record: ImageRecord) -> None:
        self._store.save(record)
        copy = record.model_copy(deep=True)  # a handler may change the record after saving it
        with self._data:
            if self._records is not None:
                self._records[copy.id] = copy
            if self._saved_meanwhile is not None:
                self._saved_meanwhile.append(copy)


def wrap_records(
    store: RecordRepository, ttl: float, clock: Callable[[], float]
) -> tuple[RecordRepository, RecordRepository]:
    """The repository to list from, and the raw one for code that counts what is there."""
    if ttl <= 0:
        return store, store
    return CachedRecords(store, ttl, clock), store
