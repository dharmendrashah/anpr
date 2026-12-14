"""Hand a confirmed vehicle to the gate's hardware controller (barrier and platform).

The gate calls this only after the backend has confirmed the plate. The controller can be busy
for a while (the platform is occupied), so the send runs on its own thread: a slow controller
never holds up a camera, the report to the hub or the next pass. Only the newest vehicle waits;
sending the same plate and side again is safe, the controller answers with the same cycle.

Where the controller is and its token come from the hub and are kept in memory only.
"""

from __future__ import annotations

import logging
import threading
from collections.abc import Callable
from dataclasses import dataclass
from typing import Protocol

from anpr_core.controller import ControllerLink

from anpr_edge.hub_client import PostSession

logger = logging.getLogger(__name__)

PATH = "/api/v1/vehicles"
TIMEOUT_SECONDS = 3.0
RETRY_SECONDS = 2.0  # the controller asks for a retry every 1 to 3 seconds
GIVE_UP_SECONDS = 30.0  # after this the vehicle has moved on or a person has taken over
IDLE_SECONDS = 5.0

NOT_NOW = {409, 503}  # busy or shutting down: try again soon
NO_RETRY = {400: "the controller refused the request", 401: "the controller refused the token"}


class Handover(Protocol):
    def offer(self, plate: str) -> None: ...


@dataclass
class _Waiting:
    plate: str
    offered_at: float
    next_try: float


class ControllerHandover:
    def __init__(
        self, session: PostSession, *, clock: Callable[[], float], stop: threading.Event
    ) -> None:
        self._session = session
        self._clock = clock
        self._stop = stop
        self._link: ControllerLink | None = None
        self._waiting: _Waiting | None = None
        self._lock = threading.Lock()
        self._wake = threading.Event()
        self.status = ""  # how the last hand-over went, told to the hub

    def set_link(self, link: ControllerLink | None) -> None:
        with self._lock:
            self._link = link if link is not None and link.enabled else None
            if self._link is None:
                self._waiting = None
        if link is None or not link.enabled:
            self.status = "off"

    def offer(self, plate: str) -> None:
        """A vehicle the backend has confirmed. Returns at once."""
        now = self._clock()
        with self._lock:
            if self._link is None:
                return
            self._waiting = _Waiting(plate=plate, offered_at=now, next_try=now)
        self._wake.set()

    def run(self) -> None:
        while not self._stop.is_set():
            self._wake.clear()
            delay = self.step()
            self._wake.wait(delay)

    def step(self) -> float:
        """One attempt for the waiting vehicle. Returns how long to wait before the next."""
        with self._lock:
            link, waiting = self._link, self._waiting
        if link is None or waiting is None:
            return IDLE_SECONDS
        now = self._clock()
        if now < waiting.next_try:
            return waiting.next_try - now
        outcome = self._send(link, waiting.plate)
        if outcome is None:  # accepted, or a refusal retrying cannot cure
            self._done(waiting)
            return IDLE_SECONDS
        if now - waiting.offered_at >= GIVE_UP_SECONDS:
            self.status = f"{waiting.plate}: gave up after {int(GIVE_UP_SECONDS)} s ({outcome})"
            logger.warning("hand-over of %s", self.status)
            self._done(waiting)
            return IDLE_SECONDS
        waiting.next_try = now + RETRY_SECONDS
        return RETRY_SECONDS

    def _done(self, waiting: _Waiting) -> None:
        with self._lock:
            if self._waiting is waiting:  # a newer vehicle may have replaced it meanwhile
                self._waiting = None

    def _send(self, link: ControllerLink, plate: str) -> str | None:
        """None when this vehicle is finished with; otherwise why it is worth trying again."""
        try:
            response = self._session.post(
                link.url + PATH,
                json={"vehicleNumber": plate, "side": link.side},
                headers={"Authorization": f"Bearer {link.token}"},
                timeout=TIMEOUT_SECONDS,
            )
        except OSError as error:
            self.status = f"{plate}: controller not reached ({type(error).__name__})"
            logger.warning("hand-over of %s: controller not reached: %s", plate, error)
            return "not reached"
        code = response.status_code
        if code == 202:
            self.status = f"{plate}: accepted, barrier opening"
            logger.info("hand-over of %s %s side: accepted", plate, link.side)
            return None
        if code in NOT_NOW:
            self.status = f"{plate}: controller not ready (HTTP {code}), trying again"
            return f"HTTP {code}"
        reason = NO_RETRY.get(code, "unexpected answer")
        self.status = f"{plate}: {reason} (HTTP {code})"
        logger.error("hand-over of %s: %s (HTTP %d)", plate, reason, code)
        return None
