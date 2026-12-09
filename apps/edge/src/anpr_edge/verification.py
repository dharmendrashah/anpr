"""Ask the backend whether the plate that was read belongs to a vehicle it expects, and time it.

The answer is recorded for monitoring and for the people who check the reads. It is a hint, never
a label: the backend is deliberately forgiving (three matching digits count), and plate text for
training always comes from a person.

The call never raises. A slow, broken or refusing backend becomes a `Verification` with a status
and a message, so it can neither stop the gate nor lose the vehicle's report.
"""

from __future__ import annotations

import logging
import time
import uuid
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Protocol

from anpr_core.edge import EdgeDecision, Verification, VerificationStatus

from anpr_edge.hub_client import PostSession
from anpr_edge.types import Judgement

logger = logging.getLogger(__name__)

MESSAGE_CHARS = 200


@dataclass(frozen=True)
class VerifyRequest:
    event_id: str
    digits: str
    letters: str | None
    confidence: float  # 0 to 1
    camera_id: str
    captured_at: datetime

    @property
    def plate(self) -> str:
        return f"{self.digits}{self.letters or ''}"


@dataclass(frozen=True)
class VerifyResult:
    verification: Verification
    elapsed_ms: int | None  # None when the backend was not called


class Verifier(Protocol):
    def verify(self, request: VerifyRequest) -> VerifyResult: ...


def request_id(event_id: str) -> str:
    """The event id as the UUID the backend wants. The same event always gives the same id, so a
    retry after a lost reply is recognised by the backend instead of logged twice."""
    try:
        return str(uuid.UUID(event_id))
    except ValueError:
        return str(uuid.uuid5(uuid.NAMESPACE_URL, event_id))


def _skipped(message: str) -> VerifyResult:
    return VerifyResult(Verification(status=VerificationStatus.SKIPPED, message=message), None)


def verify_judgement(
    verifier: Verifier | None, judgement: Judgement, event_id: str
) -> VerifyResult:
    """Ask the backend only about a confident read. Everything else is recorded as skipped."""
    if verifier is None:
        return _skipped("backend verification is switched off on this device")
    if judgement.decision is not EdgeDecision.READ or judgement.digits is None:
        reason = "no plate was found" if judgement.digits is None else "the read was held"
        return _skipped(f"not asked: {reason}")
    return verifier.verify(
        VerifyRequest(
            event_id=event_id,
            digits=judgement.digits,
            letters=judgement.letters,
            confidence=judgement.ocr_confidence or 0.0,
            camera_id=judgement.camera_id,
            captured_at=judgement.captured_at,
        )
    )


class BackendVerifier:
    def __init__(
        self,
        session: PostSession,
        *,
        url: str,
        token: str,
        weighbridge: str,
        bounds: Mapping[str, str],
        timeout_seconds: float,
        timer: Callable[[], float] = time.perf_counter,
    ) -> None:
        self._session = session
        self._url = url
        self._headers = {"Authorization": f"Bearer {token}"}
        self._weighbridge = weighbridge
        self._bounds = bounds
        self._timeout = timeout_seconds
        self._timer = timer

    def verify(self, request: VerifyRequest) -> VerifyResult:
        body = {
            "id": request_id(request.event_id),
            "wb": self._weighbridge,
            "vehicle": request.plate,
            "confidence": round(request.confidence * 100, 2),
            "camera": request.camera_id,
            "bound": self._bounds.get(request.camera_id, "inbound"),
            "timestamp": request.captured_at.isoformat(),
        }
        started = self._timer()
        try:
            response = self._session.post(
                self._url, json=body, headers=self._headers, timeout=self._timeout
            )
        except OSError as error:  # `requests` errors and timeouts are OSError subclasses
            elapsed = self._elapsed(started)
            logger.warning("backend verification failed: %s", error)
            return VerifyResult(
                self._error(request, None, f"{type(error).__name__}: {error}"), elapsed
            )
        elapsed = self._elapsed(started)
        return VerifyResult(self._interpret(request, response.status_code, response), elapsed)

    def _elapsed(self, started: float) -> int:
        return round((self._timer() - started) * 1000)

    def _error(self, request: VerifyRequest, status: int | None, message: str) -> Verification:
        return Verification(
            status=VerificationStatus.ERROR,
            queried=request.plate,
            http_status=status,
            message=message[:MESSAGE_CHARS],
        )

    def _interpret(self, request: VerifyRequest, status: int, response: Any) -> Verification:
        if status == 200:
            try:
                data = response.json()
            except ValueError:
                return self._error(request, status, "the backend answered 200 with no JSON")
            return Verification(
                status=VerificationStatus.VERIFIED,
                queried=request.plate,
                match_type=_text(data, "matchType", 40),
                matched_value=_text(data, "matchedValue", 40),
                next_action=_text(data, "nextAction", 80),
                http_status=status,
            )
        if status == 404:
            return Verification(
                status=VerificationStatus.NOT_FOUND, queried=request.plate, http_status=status
            )
        if status == 400:
            return Verification(
                status=VerificationStatus.REJECTED,
                queried=request.plate,
                http_status=status,
                message=str(response.text)[:MESSAGE_CHARS],
            )
        reason = "the backend refused the login" if status in (401, 403) else "unexpected answer"
        return self._error(request, status, f"{reason} (HTTP {status})")


def _text(data: object, key: str, limit: int) -> str | None:
    if not isinstance(data, dict):
        return None
    value = data.get(key)
    return str(value)[:limit] if value is not None else None
