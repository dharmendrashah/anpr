"""A queue on the device's disk, so nothing is lost while the hub cannot be reached.

Each event is two files: the picture and the event JSON. The JSON is written last, by renaming a
temporary file, so a power cut never leaves an event that points at a missing or half-written
picture. When the disk budget is exceeded the oldest events are dropped and counted.
"""

from __future__ import annotations

import logging
import os
from pathlib import Path

from anpr_core.edge import EventIn
from pydantic import ValidationError

logger = logging.getLogger(__name__)


class SpoolError(RuntimeError):
    """The event on disk cannot be used."""


class Spool:
    def __init__(self, root: Path, max_bytes: int) -> None:
        self._pending = root / "pending"
        self._rejected = root / "rejected"
        self._max_bytes = max_bytes
        self._pending.mkdir(parents=True, exist_ok=True)
        self._rejected.mkdir(parents=True, exist_ok=True)
        self.dropped = 0  # events thrown away because the disk budget ran out

    def add(self, event: EventIn, jpeg: bytes) -> None:
        picture = self._pending / f"{event.id}.jpg"
        picture.write_bytes(jpeg)
        staged = self._pending / f"{event.id}.json.tmp"
        staged.write_text(event.model_dump_json())
        os.replace(staged, self._pending / f"{event.id}.json")  # the event exists from here on
        self._enforce_budget()

    def pending(self) -> list[str]:
        """Event ids, oldest first."""
        found = [(p.stat().st_mtime_ns, p.stem) for p in self._pending.glob("*.json")]
        return [event_id for _, event_id in sorted(found)]

    def load(self, event_id: str) -> tuple[EventIn, bytes]:
        try:
            event = EventIn.model_validate_json((self._pending / f"{event_id}.json").read_text())
            return event, (self._pending / f"{event_id}.jpg").read_bytes()
        except (OSError, ValidationError, ValueError) as error:
            raise SpoolError(f"event {event_id} cannot be read: {error}") from error

    def remove(self, event_id: str) -> None:
        for suffix in (".json", ".jpg"):
            (self._pending / f"{event_id}{suffix}").unlink(missing_ok=True)

    def reject(self, event_id: str, reason: str) -> None:
        """Put an event the hub will never accept aside, so it is not retried for ever."""
        for suffix in (".json", ".jpg"):
            source = self._pending / f"{event_id}{suffix}"
            if source.exists():
                os.replace(source, self._rejected / source.name)
        (self._rejected / f"{event_id}.reason.txt").write_text(reason)

    def count(self) -> int:
        return len(self.pending())

    def size_bytes(self) -> int:
        return sum(p.stat().st_size for p in self._pending.iterdir())

    def _enforce_budget(self) -> None:
        while self.size_bytes() > self._max_bytes:
            oldest = self.pending()
            if not oldest:
                return
            logger.warning("spool is full: dropping the oldest event %s", oldest[0])
            self.remove(oldest[0])
            self.dropped += 1
