import json
from typing import Any

import pytest
from anpr_core.ports import ProposalError
from anpr_gcp.gemini import GeminiProposer, parse_answer


class Reply:
    def __init__(self, status: int, body: Any = None, text: str = "") -> None:
        self.status_code = status
        self._body = body
        self.text = text

    def json(self) -> Any:
        if self._body is None:
            raise ValueError("no json")
        return self._body


def answer(payload: Any) -> Reply:
    text = payload if isinstance(payload, str) else json.dumps(payload)
    return Reply(200, {"candidates": [{"content": {"parts": [{"text": text}]}}]})


class Session:
    def __init__(self, *replies: Reply) -> None:
        self.replies = list(replies)
        self.calls: list[tuple[str, Any]] = []

    def post(self, url: str, *, json: Any, timeout: float) -> Reply:
        self.calls.append((url, json))
        assert timeout > 0
        return self.replies.pop(0)


def proposer(session: Session, sleeps: list[float] | None = None) -> GeminiProposer:
    pauses = sleeps if sleeps is not None else []
    return GeminiProposer(session, "proj", "gemini-x", sleep=pauses.append)


def test_a_clear_answer_becomes_a_read_and_the_picture_is_sent_as_png() -> None:
    session = Session(
        answer({"digits": "1871", "letters": "wa", "readable": True, "confidence": 0.9})
    )
    read = proposer(session).propose(b"png-bytes")
    assert (read.digits, read.letters, read.readable, read.confidence) == ("1871", "WA", True, 0.9)
    url, body = session.calls[0]
    assert "projects/proj/locations/global" in url
    assert url.endswith("gemini-x:generateContent")
    part = body["contents"][0]["parts"][0]["inlineData"]
    assert part["mimeType"] == "image/png"


@pytest.mark.parametrize(
    "payload",
    [
        {"digits": "12 71", "letters": "W-A", "readable": True, "confidence": 0.8},
        [{"digits": "1271", "letters": "WA", "readable": True, "confidence": 0.8}],
    ],
)
def test_the_models_wording_is_cleaned_and_a_list_answer_is_unwrapped(payload: Any) -> None:
    read = parse_answer(json.dumps(payload))
    assert read.digits == "1271"
    assert read.letters == "WA"


def test_an_unreadable_plate_carries_no_text_and_no_confidence() -> None:
    read = parse_answer(
        json.dumps({"digits": "1871", "letters": "WA", "readable": False, "confidence": 0.7})
    )
    assert (read.digits, read.letters, read.readable, read.confidence) == (None, None, False, 0.0)


@pytest.mark.parametrize(
    "payload",
    [{"readable": True, "digits": "", "confidence": 0.9}, {"readable": True, "digits": "12345678"}],
)
def test_a_readable_claim_without_usable_digits_counts_as_unreadable(
    payload: dict[str, Any],
) -> None:
    assert parse_answer(json.dumps(payload)).readable is False


def test_a_wild_confidence_is_clamped_or_zeroed() -> None:
    high = parse_answer(json.dumps({"digits": "1", "readable": True, "confidence": 7}))
    junk = parse_answer(json.dumps({"digits": "1", "readable": True, "confidence": "high"}))
    assert (high.confidence, junk.confidence) == (1.0, 0.0)


@pytest.mark.parametrize("text", ["not json", '"a string"', "[]", "42"])
def test_an_answer_that_is_not_a_json_object_is_refused(text: str) -> None:
    with pytest.raises(ProposalError):
        parse_answer(text)


def test_a_busy_model_is_retried_with_a_growing_pause_then_succeeds() -> None:
    good = answer({"digits": "5", "readable": True, "confidence": 0.5})
    session = Session(Reply(429), Reply(503), good)
    sleeps: list[float] = []
    assert proposer(session, sleeps).propose(b"x").digits == "5"
    assert sleeps == [3.0, 6.0]
    assert len(session.calls) == 3


def test_a_model_that_stays_busy_gives_up_with_an_error() -> None:
    session = Session(*[Reply(429) for _ in range(4)])
    with pytest.raises(ProposalError, match="429"):
        proposer(session).propose(b"x")
    assert len(session.calls) == 4


def test_a_refusal_is_not_retried() -> None:
    session = Session(Reply(403))
    with pytest.raises(ProposalError, match="403"):
        proposer(session).propose(b"x")
    assert len(session.calls) == 1


@pytest.mark.parametrize("body", [{}, {"candidates": []}, {"candidates": [{"content": {}}]}])
def test_a_reply_without_text_is_an_error(body: Any) -> None:
    with pytest.raises(ProposalError):
        proposer(Session(Reply(200, body))).propose(b"x")
