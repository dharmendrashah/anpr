"""A capture repository that keeps the last few days of captures in memory.

The lists, counts and audit views all start from every capture of a window (a week by default),
about 2,000 of them, and reading those from the store takes 2 seconds or more. So the captures of
the last `days` days are read once and kept. When the copy is `ttl` seconds old, the first read
brings it up to date: it asks the store only for the captures saved since the last read
(`changes`). Once in `full_every` seconds (30 minutes) it reads everything again. That also moves
the start of the copy forward and catches captures saved by a writer that leaves no time stamp.

A window that starts earlier than the copy does is read from the store, as before. Our own saves
show at once; saves by another instance show up to `ttl` seconds late. `get` always reads the
store, so a save never starts from stale data. Lists hold the cached captures themselves: a caller
that changes one must take it from `get`.
"""

from __future__ import annotations

import threading
from collections.abc import Callable
from datetime import datetime, timedelta, timezone

from anpr_core.capture_filter import STORED_PAD, captured_within, newest_first
from anpr_core.edge import EdgeEvent, parse_time
from anpr_core.errors import TooManyEvents
from anpr_core.ports import EdgeEventRepository
from anpr_core.stamps import changes_since

KEEP_DAYS = 9  # a week and a day more, so a one-week window with its padding is inside the copy
FULL_READ_SECONDS = 30 * 60


class CachedEvents:
    def __init__(
        self,
        store: EdgeEventRepository,
        changes: Callable[[str], list[EdgeEvent]],
        ttl: float,
        clock: Callable[[], float],
        wall: Callable[[], datetime] = lambda: datetime.now(timezone.utc),
        days: int = KEEP_DAYS,
        full_every: float = FULL_READ_SECONDS,
    ) -> None:
        self._store = store
        self._changes = changes
        self._ttl = ttl
        self._clock = clock
        self._wall = wall
        self._days = days
        self._full_every = full_every
        self._data = threading.Lock()  # guards everything below; never held across a store read
        self._refresh = threading.Lock()  # held across the store read: one reader at a time
        self._events: dict[str, EdgeEvent] | None = None
        self._floor = datetime.min.replace(tzinfo=timezone.utc)  # the copy holds captures from here
        self._loaded_at = 0.0
        self._full_at = 0.0
        self._since: str | None = None  # ask `changes` from here next time
        self._saved_meanwhile: list[EdgeEvent] | None = None

    def _current(self) -> tuple[dict[str, EdgeEvent], datetime] | None:
        with self._data:
            if self._events is None or self._clock() - self._loaded_at >= self._ttl:
                return None
            return dict(self._events), self._floor

    def _reload(self) -> tuple[dict[str, EdgeEvent], datetime]:
        with self._refresh:
            current = self._current()
            if current is not None:  # another request refreshed while this one waited
                return current
            started = self._wall()
            with self._data:
                self._saved_meanwhile = []
                kept, floor = self._events, self._floor
            since = self._since
            update = (
                kept is not None
                and since is not None
                and self._clock() - self._full_at < self._full_every
            )
            loaded: dict[str, EdgeEvent] | None = None
            new_floor = floor
            try:
                if update and kept is not None and since is not None:
                    changed = [e for e in self._changes(since) if captured_within(e, floor, None)]
                    loaded = {**kept, **{e.id: e for e in changed}}
                else:
                    new_floor = started - timedelta(days=self._days)
                    read = self._store.list_between(new_floor, None)
                    loaded = {e.id: e for e in read}
            finally:  # a failed read caches nothing, and the log of saves is closed either way
                with self._data:
                    replay = self._saved_meanwhile or []
                    self._saved_meanwhile = None
                    if loaded is not None:
                        for event in replay:
                            if captured_within(event, new_floor, None):
                                loaded[event.id] = event
                        self._events = loaded
                        self._floor = new_floor
                        self._loaded_at = self._clock()
                        self._since = changes_since(started)
                        if not update:
                            self._full_at = self._loaded_at
            return dict(loaded), new_floor

    def _held(self) -> tuple[dict[str, EdgeEvent], datetime]:
        return self._current() or self._reload()

    def get(self, event_id: str) -> EdgeEvent | None:
        return self._store.get(event_id)

    def save(self, event: EdgeEvent) -> None:
        self._store.save(event)
        copy = event.model_copy(deep=True)  # a handler may change the event after saving it
        with self._data:
            if self._events is not None and captured_within(copy, self._floor, None):
                self._events[copy.id] = copy
            if self._saved_meanwhile is not None:
                self._saved_meanwhile.append(copy)

    def list_since(self, since: str) -> list[EdgeEvent]:
        # A capture's time is the gate's own text, so a string that sorts after `since` may be a
        # moment before the copy starts. A day of room covers every offset.
        if parse_time(since) < self._floor + STORED_PAD:
            return self._store.list_since(since)
        events, floor = self._held()
        if parse_time(since) < floor + STORED_PAD:  # the copy moved on while this waited
            return self._store.list_since(since)
        found = [e for e in events.values() if e.captured_at >= since]
        return sorted(found, key=lambda e: (e.captured_at, e.id), reverse=True)

    def list_between(
        self, start: datetime | None, end: datetime | None, limit: int | None = None
    ) -> list[EdgeEvent]:
        if start is None or start < self._floor:
            return self._store.list_between(start, end, limit)
        events, floor = self._held()
        if start < floor:  # the copy moved on while this waited
            return self._store.list_between(start, end, limit)
        found = [e for e in events.values() if captured_within(e, start, end)]
        if limit is not None and len(found) > limit:
            raise TooManyEvents(limit)
        return newest_first(found)


def wrap_events(
    store: EdgeEventRepository,
    changes: Callable[[str], list[EdgeEvent]],
    ttl: float,
    clock: Callable[[], float],
) -> EdgeEventRepository:
    return store if ttl <= 0 else CachedEvents(store, changes, ttl, clock)
