"""Hand a confirmed vehicle to the gate's hardware controller (barrier and platform).

The gate calls this only after the backend has confirmed the plate. The controller can be busy
for a while (the platform is occupied), so the send runs on its own thread: a slow controller
never holds up a camera, the report to the hub or the next pass. Only the newest vehicle waits.
The same plate and side is sent again every few seconds for as long as the vehicle is still at
the gate, until the controller accepts it: sending it again is safe, the controller answers with
the same cycle. There is no time limit, because one cycle can be longer than any fixed wait.

Where the controller is and its token come from the hub and are kept in memory only.
"""

from __future__ import annotations

import logging
import threading
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass
from typing import Protocol

from anpr_core.controller import ControllerLink, HandoverReport
from anpr_core.edge import Verification, VerificationStatus

from anpr_edge.hub_client import PostSession
from anpr_edge.verification import BackendRecord

logger = logging.getLogger(__name__)

PATH = "/api/v1/vehicles"
UNCONFIRMED_PATH = "/api/v1/unconfirmed"
UNCONFIRMED_KEEP = 50  # reads waiting to be told: the newest win, an old one is not worth a backlog
TIMEOUT_SECONDS = 3.0
RETRY_SECONDS = 2.0  # the controller asks for a retry every 1 to 3 seconds
IDLE_SECONDS = 5.0
REPORT_KEEP_SECONDS = 600.0  # how long an outcome waits for the hub to know the pass

NOT_NOW = {409, 503}  # busy or shutting down: try again soon
NO_RETRY = {400: "the controller refused the request", 401: "the controller refused the token"}


class Handover(Protocol):
    @property
    def active(self) -> bool: ...

    def offer(
        self,
        event_id: str,
        plate: str,
        still_there: Callable[[], bool],
        record: BackendRecord | None = None,
    ) -> None: ...

    def report_unconfirmed(self, plate: str, result: str) -> None: ...


def unconfirmed_result(verification: Verification | None) -> str | None:
    """What to tell the controller about a read the backend did not confirm: `not_found` when the
    backend knows no such vehicle, `error` when it gave no usable answer. None when the backend
    was not asked, or found a record (the vehicle is handed over then)."""
    if verification is None:
        return None
    if verification.status is VerificationStatus.NOT_FOUND:
        return "not_found"
    if verification.status in (VerificationStatus.ERROR, VerificationStatus.REJECTED):
        return "error"
    return None


def not_sent_reason(verification: Verification | None, digits: str | None) -> str | None:
    """Why a pass is not handed over; None when it is: the backend found a vehicle record for it,
    an exact match or only a partial one. The controller compares the record with the kiosk's, so
    the gate does not judge the match."""
    if digits is None:
        return "no plate read"
    if verification is None or verification.status is VerificationStatus.SKIPPED:
        return "backend not asked"
    if verification.status is VerificationStatus.VERIFIED:
        return None
    if verification.status is VerificationStatus.NOT_FOUND:
        return "backend did not find the plate"
    return "backend gave no usable answer"


@dataclass
class _Waiting:
    event_id: str
    plate: str
    still_there: Callable[[], bool]  # is the vehicle still detected at the gate
    record: BackendRecord | None  # the backend record behind the plate, sent unchanged each time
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
        self._reports: dict[str, tuple[HandoverReport, float]] = {}  # not yet told to the hub
        self._unconfirmed: deque[tuple[str, str]] = deque(maxlen=UNCONFIRMED_KEEP)
        self.status = ""  # how the last hand-over went, told to the hub

    @property
    def active(self) -> bool:
        with self._lock:
            return self._link is not None

    def pending_reports(self) -> list[tuple[str, HandoverReport]]:
        """Outcomes the hub has not been told yet. Old ones are dropped."""
        cutoff = self._clock() - REPORT_KEEP_SECONDS
        with self._lock:
            self._reports = {k: v for k, v in self._reports.items() if v[1] >= cutoff}
            return [(event_id, report) for event_id, (report, _) in self._reports.items()]

    def delivered(self, event_id: str) -> None:
        with self._lock:
            self._reports.pop(event_id, None)

    def _not_sent(self, event_id: str, note: str) -> None:
        """Call with the lock held."""
        report = HandoverReport(outcome="not_sent", note=note)
        self._reports[event_id] = (report, self._clock())

    def set_link(self, link: ControllerLink | None) -> None:
        with self._lock:
            self._link = link if link is not None and link.enabled else None
            if self._link is None and self._waiting is not None:
                self._not_sent(self._waiting.event_id, "the controller was switched off")
                self._waiting = None
        if link is None or not link.enabled:
            self.status = "off"

    def offer(
        self,
        event_id: str,
        plate: str,
        still_there: Callable[[], bool],
        record: BackendRecord | None = None,
    ) -> None:
        """A vehicle the backend has confirmed. Returns at once."""
        now = self._clock()
        with self._lock:
            if self._link is None:
                return
            if self._waiting is not None:
                self._not_sent(self._waiting.event_id, "a newer vehicle took its place")
            self._waiting = _Waiting(
                event_id, plate, still_there, record, offered_at=now, next_try=now
            )
        self._wake.set()

    def report_unconfirmed(self, plate: str, result: str) -> None:
        """A plate the camera read that the backend did not confirm. The controller only notes it,
        so the daily report can say why that truck had no cycle. Told once, never retried."""
        with self._lock:
            if self._link is None:
                return
            self._unconfirmed.append((plate, result))
        self._wake.set()

    def run(self) -> None:
        while not self._stop.is_set():
            self._wake.clear()
            delay = self.step()
            self._wake.wait(delay)

    def step(self) -> float:
        """One attempt for the waiting vehicle. Returns how long to wait before the next."""
        self._tell_unconfirmed()
        with self._lock:
            link, waiting = self._link, self._waiting
        if link is None or waiting is None:
            return IDLE_SECONDS
        now = self._clock()
        if now < waiting.next_try:
            return waiting.next_try - now
        answer = self._send(link, waiting.plate, waiting.record)
        if isinstance(answer, HandoverReport):  # accepted, or a refusal retrying cannot cure
            self._finish(waiting, answer)
            return IDLE_SECONDS
        if not waiting.still_there():
            waited = int(now - waiting.offered_at)
            self.status = f"{waiting.plate}: stopped, the vehicle left ({answer}, {waited} s)"
            logger.warning("hand-over of %s", self.status)
            note = f"{answer} for {waited} s, then the vehicle left"
            self._finish(waiting, HandoverReport(outcome="refused", note=note))
            return IDLE_SECONDS
        waiting.next_try = now + RETRY_SECONDS
        return RETRY_SECONDS

    def _tell_unconfirmed(self) -> None:
        while True:
            with self._lock:
                link = self._link
                if link is None or not self._unconfirmed:
                    self._unconfirmed.clear()
                    return
                plate, result = self._unconfirmed.popleft()
            try:
                self._session.post(
                    link.url + UNCONFIRMED_PATH,
                    json={"vehicleNumber": plate, "side": link.side, "result": result},
                    headers={"Authorization": f"Bearer {link.token}"},
                    timeout=TIMEOUT_SECONDS,
                )
            except OSError as error:
                logger.warning("unconfirmed read of %s not told: %s", plate, error)

    def _finish(self, waiting: _Waiting, report: HandoverReport) -> None:
        with self._lock:
            self._reports[waiting.event_id] = (report, self._clock())
        self._done(waiting)

    def _done(self, waiting: _Waiting) -> None:
        with self._lock:
            if self._waiting is waiting:  # a newer vehicle may have replaced it meanwhile
                self._waiting = None

    def _send(
        self, link: ControllerLink, plate: str, record: BackendRecord | None
    ) -> HandoverReport | str:
        """The outcome when this vehicle is finished with; otherwise why to try again."""
        body = {"vehicleNumber": plate, "side": link.side}
        if record is not None:  # both or neither, so the controller can compare the two ids
            body["backendId"] = record.id
            body["backendVehicleNumber"] = record.vehicle_number
        try:
            response = self._session.post(
                link.url + PATH,
                json=body,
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
            return HandoverReport(outcome="sent")
        if code in NOT_NOW:
            self.status = f"{plate}: controller not ready (HTTP {code}), trying again"
            return f"HTTP {code}"
        reason = NO_RETRY.get(code, "unexpected answer")
        self.status = f"{plate}: {reason} (HTTP {code})"
        logger.error("hand-over of %s: %s (HTTP %d)", plate, reason, code)
        return HandoverReport(outcome="refused", note=f"{reason} (HTTP {code})")
