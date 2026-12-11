"""A link signer that remembers the links it made.

Signing is a call to Google (about 0.3 to 1.5 seconds each), and a list of 25 images needs 25 of
them. A link stays valid for 30 minutes, so the same link is handed out again for `ttl` seconds.
A repeated link also lets the browser reuse a picture it already has.
"""

from __future__ import annotations

import threading
from collections.abc import Callable

from anpr_core.ports import UrlSigner

MAX_LINKS = 20_000  # more than the images there are; when full, the oldest half is dropped


class CachedUrlSigner:
    def __init__(self, signer: UrlSigner, ttl: float, clock: Callable[[], float]) -> None:
        self._signer = signer
        self._ttl = ttl
        self._clock = clock
        self._lock = threading.Lock()
        self._links: dict[str, tuple[float, str]] = {}

    def sign(self, uri: str) -> str:
        now = self._clock()
        with self._lock:
            kept = self._links.get(uri)
            if kept is not None and now - kept[0] < self._ttl:
                return kept[1]
        link = self._signer.sign(uri)  # outside the lock: two threads may both sign, which is fine
        with self._lock:
            if len(self._links) >= MAX_LINKS:
                newest = sorted(self._links.items(), key=lambda item: item[1][0])[MAX_LINKS // 2 :]
                self._links = dict(newest)
            self._links[uri] = (now, link)
        return link
