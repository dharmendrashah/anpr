"""Errors that more than one layer needs to tell apart."""

from __future__ import annotations


class TooManyEvents(Exception):
    """A read would return more captures than one request may hold. A narrower range clears it."""

    def __init__(self, limit: int) -> None:
        super().__init__(f"more than {limit} captures in that range; choose fewer days")
        self.limit = limit
