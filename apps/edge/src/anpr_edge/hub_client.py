"""Talking to the ANPR hub. The HTTP library sits behind an interface: tests need no network."""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Any, Protocol

from anpr_core.edge import EventIn, HeartbeatIn

logger = logging.getLogger(__name__)

TIMEOUT_SECONDS = 20.0
UPLOAD_TIMEOUT_SECONDS = 120.0  # a 4 MP picture over a slow link
IMAGE_TYPE = "image/jpeg"


class TransientError(RuntimeError):
    """The hub could not be reached or had a problem. Try again later."""


class AuthError(RuntimeError):
    """The hub does not accept this device (wrong token, or the device is disabled)."""


class RejectedError(RuntimeError):
    """The hub will never accept this request as it is. Retrying cannot help."""


class HttpResponse(Protocol):
    @property
    def status_code(self) -> int: ...

    @property
    def text(self) -> str: ...

    def json(self) -> Any: ...


class HttpSession(Protocol):
    """The part of a `requests` session this client uses."""

    def post(
        self, url: str, *, json: object, headers: dict[str, str], timeout: float
    ) -> HttpResponse: ...

    def put(
        self, url: str, *, data: bytes, headers: dict[str, str], timeout: float
    ) -> HttpResponse: ...


@dataclass(frozen=True)
class PostedEvent:
    created: bool  # False when the hub already had this event
    upload_url: str | None  # None once the picture has been confirmed


class HubClient:
    def __init__(self, base_url: str, token: str, session: HttpSession) -> None:
        self._base = base_url.rstrip("/")
        self._headers = {"Authorization": f"Bearer {token}"}
        self._session = session

    def heartbeat(self, body: HeartbeatIn) -> None:
        self._call("POST", "/api/edge/heartbeat", body.model_dump(mode="json"))

    def post_event(self, event: EventIn) -> PostedEvent:
        response = self._call("POST", "/api/edge/events", event.model_dump(mode="json"))
        data = response.json()
        return PostedEvent(created=response.status_code == 201, upload_url=data.get("upload_url"))

    def confirm(self, event_id: str) -> None:
        self._call("POST", f"/api/edge/events/{event_id}/confirm", None)

    def upload_picture(self, url: str, jpeg: bytes) -> None:
        """PUT the picture to the signed link. The link carries its own permission: no token."""
        try:
            response = self._session.put(
                url, data=jpeg, headers={"Content-Type": IMAGE_TYPE}, timeout=UPLOAD_TIMEOUT_SECONDS
            )
        except OSError as error:
            raise TransientError(f"picture upload failed: {error}") from error
        if not 200 <= response.status_code < 300:
            # an expired link looks like a 403: asking for a fresh one is the cure, so retry
            raise TransientError(f"picture upload answered HTTP {response.status_code}")

    def _call(self, method: str, path: str, body: object) -> HttpResponse:
        try:
            response = self._session.post(
                self._base + path, json=body, headers=self._headers, timeout=TIMEOUT_SECONDS
            )
        except OSError as error:  # `requests` errors are OSError subclasses, as are timeouts
            raise TransientError(f"{method} {path}: {error}") from error
        status = response.status_code
        if 200 <= status < 300:
            return response
        if status in (401, 403):
            raise AuthError(f"{method} {path} answered HTTP {status}: {response.text[:200]}")
        # Worth another try later: the hub is busy or down, or (409 on confirm) the picture has
        # not arrived yet. Anything else means this request can never work as it is.
        if status >= 500 or status in (408, 429) or (status == 409 and path.endswith("/confirm")):
            raise TransientError(f"{method} {path} answered HTTP {status}")
        raise RejectedError(f"{method} {path} answered HTTP {status}: {response.text[:200]}")
