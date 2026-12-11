"""The agent's calls to the hub. Every call has a timeout."""

from __future__ import annotations

import json
import urllib.error
import urllib.request
from dataclasses import dataclass
from typing import Protocol

REQUEST_TIMEOUT_S = 20.0
DEFAULT_POLL_S = 30
POLL_LIMITS_S = (2, 300)


class HubError(Exception):
    """The hub could not be reached or refused the call."""


@dataclass(frozen=True)
class Ack:
    poll_seconds: int  # how soon to report again


class Hub(Protocol):
    def report(self, body: dict[str, object]) -> Ack: ...


class HttpHub:
    def __init__(self, base_url: str, token: str, timeout: float = REQUEST_TIMEOUT_S) -> None:
        self._url = base_url.rstrip("/") + "/api/agent/report"
        self._token = token
        self._timeout = timeout

    def report(self, body: dict[str, object]) -> Ack:
        request = urllib.request.Request(
            self._url,
            data=json.dumps(body).encode(),
            headers={
                "Authorization": f"Bearer {self._token}",
                "Content-Type": "application/json",
                "User-Agent": "anpr-agent",
            },
            method="POST",
        )
        try:
            with urllib.request.urlopen(request, timeout=self._timeout) as reply:
                answer = json.loads(reply.read())
        except urllib.error.HTTPError as problem:
            raise HubError(f"the hub answered {problem.code}") from problem
        except (urllib.error.URLError, OSError, ValueError) as problem:
            raise HubError(f"could not reach the hub: {problem}") from problem
        return Ack(_poll_seconds(answer))


def _poll_seconds(answer: object) -> int:
    value = answer.get("poll_seconds") if isinstance(answer, dict) else None
    if not isinstance(value, int) or isinstance(value, bool):
        return DEFAULT_POLL_S
    return min(POLL_LIMITS_S[1], max(POLL_LIMITS_S[0], value))
