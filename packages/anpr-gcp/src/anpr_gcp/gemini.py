"""A Gemini model on Vertex AI reads a plate picture (`PlateProposer` port).

Measured in doc 16: on the 150 typed golden plates Gemini 3 Flash got the digits exactly right 91%
of the time, against 80% for our own reader. It only suggests; a person's typing is the label.
"""

from __future__ import annotations

import base64
import json
import re
import time
from collections.abc import Callable
from typing import Any, Protocol

from anpr_core.edge import ProposedRead
from anpr_core.ports import ProposalError
from anpr_core.records import MAX_PLATE_DIGITS
from pydantic import ValidationError

DEFAULT_MODEL = "gemini-3-flash-preview"
REQUEST_TIMEOUT = 60.0
RETRIES = 3  # for "busy" answers only; the call changes nothing, so a retry is safe
_BUSY = {429, 503}

PROMPT = (
    "This is a cropped vehicle number plate from a truck in Oman. Read it. "
    "Oman plates show digits and one or two Latin letters (and the same in Arabic, ignore the "
    'Arabic). Answer with JSON only: {"digits": "<the digits>", "letters": "<the Latin letters>", '
    '"readable": true|false, "confidence": <0 to 1>}. '
    "If you cannot read it, set readable false. Never guess characters you cannot see."
)


class _Reply(Protocol):
    status_code: int
    text: str

    def json(self) -> Any: ...


class HttpSession(Protocol):
    def post(self, url: str, *, json: Any, timeout: float) -> _Reply: ...


def parse_answer(text: str) -> ProposedRead:
    """The model's JSON answer as a read. The model's wording is cleaned, never trusted."""
    try:
        answer = json.loads(text)
    except json.JSONDecodeError as error:
        raise ProposalError("the vision model did not answer with JSON") from error
    if isinstance(answer, list) and answer:  # some models wrap the answer in a list
        answer = answer[0]
    if not isinstance(answer, dict):
        raise ProposalError("the vision model's answer has an unexpected shape")
    digits = re.sub(r"\D", "", str(answer.get("digits") or ""))
    letters = re.sub(r"[^A-Z]", "", str(answer.get("letters") or "").upper())
    try:
        confidence = min(1.0, max(0.0, float(answer.get("confidence") or 0.0)))
    except (TypeError, ValueError):
        confidence = 0.0
    readable = answer.get("readable") is True and 1 <= len(digits) <= MAX_PLATE_DIGITS
    try:
        return ProposedRead(
            digits=digits or None if readable else None,
            letters=letters[:3] or None if readable else None,
            readable=readable,
            confidence=confidence if readable else 0.0,
        )
    except ValidationError as error:  # pragma: no cover - the cleaning above keeps it valid
        raise ProposalError(f"the vision model's answer is not usable: {error}") from error


class GeminiProposer:
    def __init__(
        self,
        session: HttpSession,
        project: str,
        model: str = DEFAULT_MODEL,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self.model = model
        self._session = session
        self._sleep = sleep
        self._url = (
            "https://aiplatform.googleapis.com/v1/projects/"
            f"{project}/locations/global/publishers/google/models/{model}:generateContent"
        )

    def propose(self, plate_png: bytes) -> ProposedRead:
        body = {
            "contents": [
                {
                    "role": "user",
                    "parts": [
                        {
                            "inlineData": {
                                "mimeType": "image/png",
                                "data": base64.b64encode(plate_png).decode(),
                            }
                        },
                        {"text": PROMPT},
                    ],
                }
            ],
            "generationConfig": {"temperature": 0, "responseMimeType": "application/json"},
        }
        for attempt in range(RETRIES + 1):
            reply = self._session.post(self._url, json=body, timeout=REQUEST_TIMEOUT)
            if reply.status_code in _BUSY and attempt < RETRIES:
                self._sleep(3.0 * 2**attempt)
                continue
            if reply.status_code != 200:
                raise ProposalError(f"the vision model answered {reply.status_code}")
            try:
                text = reply.json()["candidates"][0]["content"]["parts"][-1]["text"]
            except (KeyError, IndexError, TypeError, ValueError) as error:
                raise ProposalError("the vision model sent no answer text") from error
            return parse_answer(str(text))
        raise ProposalError("the vision model stayed busy")  # pragma: no cover
