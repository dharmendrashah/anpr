"""The few HTTP types the API needs, so the routes can be tested without a web framework."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass


@dataclass(frozen=True)
class Request:
    method: str
    path: str
    query: Mapping[str, str]
    body: object | None
    headers: Mapping[str, str]


@dataclass(frozen=True)
class Response:
    status: int
    body: object


class HttpError(Exception):
    """An error the caller should see: a status code and a message that is safe to show."""

    def __init__(self, status: int, message: str) -> None:
        super().__init__(message)
        self.status = status
        self.message = message
