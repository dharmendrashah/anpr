"""Old gate images: the agent removes the ones nothing needs, so the disk does not fill up.

Only this project's gate image is touched by name, and never the one the gate runs or the newest
other one (kept so a switch back needs no download). Docker itself refuses to remove an image a
container uses. Volumes are left alone: they hold data, and the gate keeps none in them.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from typing import Protocol

log = logging.getLogger("anpr_agent")

CLEAN_EVERY_S = 24 * 3600
KEEP_OTHER = 1  # besides the running image


class Images(Protocol):
    def of_repo(self, repo: str) -> list[str] | None:
        """Named images of a repository, newest first. None when Docker did not answer."""
        ...

    def remove(self, image: str) -> bool: ...

    def prune_unnamed(self) -> bool:
        """Remove images with no name that no container uses."""
        ...


class Cleaner:
    def __init__(
        self,
        images: Images,
        current: Callable[[], str | None],
        repo: str,
        clock: Callable[[], float],
    ) -> None:
        self._images = images
        self._current = current
        self._repo = repo
        self._clock = clock
        self._next_at = 0.0

    def run_if_due(self) -> tuple[str, ...]:
        """Clean once a day. Returns the images removed."""
        now = self._clock()
        if now < self._next_at:
            return ()
        self._next_at = now + CLEAN_EVERY_S
        removed = self._clean()
        if removed:
            log.info("removed old gate images: %s", ", ".join(removed))
        return removed

    def run_now(self) -> tuple[str, ...]:
        """Clean now, when the owner asked for it. Returns the images removed."""
        removed = self._clean()
        if removed:
            log.info("removed old gate images: %s", ", ".join(removed))
        return removed

    def _clean(self) -> tuple[str, ...]:
        current = self._current()
        listed = self._images.of_repo(self._repo)
        if current is None or listed is None:
            return ()  # a gate not managed by the agent, or Docker not answering: leave all
        prefix = f"{self._repo}:"
        others = [i for i in listed if i.startswith(prefix) and i != current and "<none>" not in i]
        removed = tuple(i for i in others[KEEP_OTHER:] if self._images.remove(i))
        self._images.prune_unnamed()
        return removed
