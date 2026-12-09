import json
from pathlib import Path
from typing import Any

import pytest
from anpr_core.edge import EdgeDecision, EventIn, HeartbeatIn
from anpr_edge.hub_client import (
    TIMEOUT_SECONDS,
    UPLOAD_TIMEOUT_SECONDS,
    AuthError,
    HubClient,
    RejectedError,
    TransientError,
)
from anpr_edge.sender import AUTH_RETRY_SECONDS, MAX_BACKOFF_SECONDS, Sender
from anpr_edge.spool import Spool, SpoolError


def event(event_id: str = "evt-1") -> EventIn:
    return EventIn(
        id=event_id,
        camera_id="cam-1",
        captured_at="2026-12-09T10:00:00Z",
        decision=EdgeDecision.READ,
        digits="1871",
        ocr_confidence=0.93,
    )


# --- the queue on disk ------------------------------------------------------------------------


def test_an_event_is_stored_with_its_picture_and_read_back(tmp_path: Path) -> None:
    spool = Spool(tmp_path, max_bytes=10_000_000)
    spool.add(event(), b"jpeg-bytes")
    assert spool.pending() == ["evt-1"]
    loaded, picture = spool.load("evt-1")
    assert (loaded, picture) == (event(), b"jpeg-bytes")
    assert spool.count() == 1


def test_events_come_out_oldest_first(tmp_path: Path) -> None:
    spool = Spool(tmp_path, max_bytes=10_000_000)
    for n in range(4):
        spool.add(event(f"e{n}"), b"x")
    assert spool.pending() == ["e0", "e1", "e2", "e3"]


def test_removing_an_event_removes_both_files(tmp_path: Path) -> None:
    spool = Spool(tmp_path, max_bytes=10_000_000)
    spool.add(event(), b"jpeg")
    spool.remove("evt-1")
    spool.remove("evt-1")  # twice is harmless
    assert spool.pending() == []
    assert list((tmp_path / "pending").iterdir()) == []


def test_a_half_written_event_is_never_offered(tmp_path: Path) -> None:
    spool = Spool(tmp_path, max_bytes=10_000_000)
    (tmp_path / "pending" / "evt-9.jpg").write_bytes(b"picture only")  # the power went out here
    (tmp_path / "pending" / "evt-8.json.tmp").write_text("{")
    assert spool.pending() == []


def test_when_the_disk_budget_runs_out_the_oldest_events_are_dropped_and_counted(
    tmp_path: Path,
) -> None:
    one_event = len(event().model_dump_json()) + 1000  # the picture is 1000 bytes
    spool = Spool(tmp_path, max_bytes=int(one_event * 2.5))  # room for two events, not three
    for n in range(5):
        spool.add(event(f"e{n}"), b"p" * 1000)
    assert spool.pending() == ["e3", "e4"]
    assert spool.dropped == 3
    assert spool.size_bytes() <= one_event * 2.5


def test_a_damaged_event_is_reported_not_trusted(tmp_path: Path) -> None:
    spool = Spool(tmp_path, max_bytes=10_000_000)
    (tmp_path / "pending" / "bad.json").write_text("{not json")
    (tmp_path / "pending" / "bad.jpg").write_bytes(b"x")
    with pytest.raises(SpoolError, match="cannot be read"):
        spool.load("bad")
    spool.add(event("nopic"), b"x")
    (tmp_path / "pending" / "nopic.jpg").unlink()
    with pytest.raises(SpoolError):
        spool.load("nopic")


def test_a_rejected_event_is_kept_aside_with_the_reason(tmp_path: Path) -> None:
    spool = Spool(tmp_path, max_bytes=10_000_000)
    spool.add(event(), b"jpeg")
    spool.reject("evt-1", "HTTP 422")
    assert spool.pending() == []
    assert (tmp_path / "rejected" / "evt-1.json").exists()
    assert (tmp_path / "rejected" / "evt-1.reason.txt").read_text() == "HTTP 422"


# --- the hub client ---------------------------------------------------------------------------


class Reply:
    def __init__(self, status: int, body: Any = None, text: str = "") -> None:
        self.status_code, self._body, self.text = status, body or {}, text

    def json(self) -> Any:
        return self._body


class Session:
    """Answers each call with the next scripted reply (or raises it) and records the calls."""

    def __init__(self, *replies: Reply | Exception) -> None:
        self.replies = list(replies)
        self.calls: list[tuple[str, str, Any, dict[str, str], float]] = []

    def _next(self) -> Reply:
        item = self.replies.pop(0)
        if isinstance(item, Exception):
            raise item
        return item

    def post(self, url: str, *, json: object, headers: dict[str, str], timeout: float) -> Reply:
        self.calls.append(("POST", url, json, headers, timeout))
        return self._next()

    def get(self, url: str, *, headers: dict[str, str], timeout: float) -> Reply:
        self.calls.append(("GET", url, None, headers, timeout))
        return self._next()

    def put(self, url: str, *, data: bytes, headers: dict[str, str], timeout: float) -> Reply:
        self.calls.append(("PUT", url, data, headers, timeout))
        return self._next()


def client(*replies: Reply | Exception) -> tuple[HubClient, Session]:
    session = Session(*replies)
    return HubClient("https://hub.example/", "secret-token", session), session


def test_calls_carry_the_device_token_and_a_timeout() -> None:
    hub, session = client(Reply(200))
    hub.heartbeat(HeartbeatIn(software_version="0.1.0", queue_depth=2))
    [(method, url, body, headers, timeout)] = session.calls
    assert (method, url) == ("POST", "https://hub.example/api/edge/heartbeat")
    assert headers == {"Authorization": "Bearer secret-token"}
    assert timeout == TIMEOUT_SECONDS
    assert body["queue_depth"] == 2


def test_a_new_event_is_told_apart_from_one_the_hub_already_had() -> None:
    hub, _ = client(Reply(201, {"upload_url": "https://up/x"}), Reply(200, {"upload_url": None}))
    first, again = hub.post_event(event()), hub.post_event(event())
    assert (first.created, first.upload_url) == (True, "https://up/x")
    assert (again.created, again.upload_url) == (False, None)


def test_the_picture_goes_to_the_signed_link_with_no_token_and_the_right_type() -> None:
    hub, session = client(Reply(200))
    hub.upload_picture("https://up/x", b"jpeg")
    [(method, url, data, headers, timeout)] = session.calls
    assert (method, url, data) == ("PUT", "https://up/x", b"jpeg")
    assert headers == {"Content-Type": "image/jpeg"}  # the link is its own permission
    assert timeout == UPLOAD_TIMEOUT_SECONDS


@pytest.mark.parametrize(
    ("status", "error"),
    [
        (401, AuthError),
        (403, AuthError),
        (500, TransientError),
        (503, TransientError),
        (429, TransientError),
        (408, TransientError),
        (422, RejectedError),
        (404, RejectedError),
        (409, RejectedError),
    ],
)
def test_each_answer_means_retry_stop_or_give_up(status: int, error: type[Exception]) -> None:
    hub, _ = client(Reply(status, text="why"))
    with pytest.raises(error):
        hub.post_event(event())


def test_a_picture_that_has_not_arrived_yet_is_retried_not_given_up_on() -> None:
    hub, _ = client(Reply(409, text="the picture has not arrived yet"))
    with pytest.raises(TransientError):
        hub.confirm("evt-1")


@pytest.mark.parametrize(
    "failure", [ConnectionError("down"), TimeoutError("slow"), OSError("no route")]
)
def test_a_network_failure_is_a_retry_never_a_crash(failure: Exception) -> None:
    hub, _ = client(failure, failure)
    with pytest.raises(TransientError):
        hub.post_event(event())
    with pytest.raises(TransientError):
        hub.upload_picture("https://up/x", b"j")


def test_an_expired_upload_link_is_retried_so_a_fresh_one_is_asked_for() -> None:
    hub, _ = client(Reply(403))
    with pytest.raises(TransientError):
        hub.upload_picture("https://up/x", b"j")


# --- the sender -------------------------------------------------------------------------------


class Clock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


def sender(
    tmp_path: Path, *replies: Reply | Exception, events: int = 1
) -> tuple[Sender, Session, Spool, Clock]:
    spool = Spool(tmp_path, max_bytes=10_000_000)
    for n in range(events):
        spool.add(event(f"e{n}"), f"jpeg{n}".encode())
    hub, session = client(*replies)
    clock = Clock()
    return Sender(spool, hub, clock), session, spool, clock


def test_an_event_is_reported_then_its_picture_sent_then_confirmed_then_forgotten(
    tmp_path: Path,
) -> None:
    send, session, spool, _ = sender(
        tmp_path,
        Reply(201, {"upload_url": "https://up/e0"}),
        Reply(200),
        Reply(200, {"upload_url": None}),
    )
    report = send.drain()
    assert (report.sent, report.postponed, report.rejected) == (1, 0, 0)
    assert [c[0] for c in session.calls] == ["POST", "PUT", "POST"]
    assert session.calls[1][2] == b"jpeg0"
    assert session.calls[2][1].endswith("/api/edge/events/e0/confirm")
    assert spool.pending() == []


def test_an_event_the_hub_already_has_complete_is_not_sent_again(tmp_path: Path) -> None:
    send, session, spool, _ = sender(tmp_path, Reply(200, {"upload_url": None}))
    assert send.drain().sent == 1
    assert [c[0] for c in session.calls] == ["POST"]  # no picture, no confirm
    assert spool.pending() == []


def test_if_the_network_fails_the_event_stays_and_is_tried_again_later_with_backoff(
    tmp_path: Path,
) -> None:
    send, session, spool, clock = sender(
        tmp_path,
        ConnectionError("down"),
        ConnectionError("down"),
        Reply(201, {"upload_url": "https://up/e0"}),
        Reply(200),
        Reply(200),
    )
    assert send.drain().postponed == 1
    assert spool.pending() == ["e0"]
    assert send.drain().postponed == 1  # too soon: not even tried
    assert len(session.calls) == 1
    clock.now += 3
    assert send.drain().postponed == 1  # tried again, failed again
    clock.now += 5
    assert send.drain().sent == 1
    assert spool.pending() == []


def test_the_wait_between_tries_grows_but_is_capped(tmp_path: Path) -> None:
    send, _, _, clock = sender(tmp_path, *[ConnectionError("down")] * 20)
    delays = []
    for _ in range(12):
        before = clock.now
        send.drain()
        delays.append(send._retry_at["e0"] - before)
        clock.now = send._retry_at["e0"]
    assert delays[:3] == [2.0, 4.0, 8.0]
    assert max(delays) == MAX_BACKOFF_SECONDS


def test_a_failure_after_the_report_repeats_the_whole_event_safely(tmp_path: Path) -> None:
    """The report is accepted, the upload fails: next time the hub gives 200 and a fresh link."""
    send, session, spool, clock = sender(
        tmp_path,
        Reply(201, {"upload_url": "https://up/e0"}),
        Reply(503),
        Reply(200, {"upload_url": "https://up/e0?fresh"}),
        Reply(200),
        Reply(200),
    )
    assert send.drain().postponed == 1
    clock.now += 3
    assert send.drain().sent == 1
    assert session.calls[3][1] == "https://up/e0?fresh"
    assert spool.pending() == []


def test_an_event_the_hub_will_never_accept_is_set_aside_not_retried_for_ever(
    tmp_path: Path,
) -> None:
    send, session, spool, _ = sender(
        tmp_path, Reply(422, text="bad digits"), Reply(201, {"upload_url": None}), events=2
    )
    report = send.drain()
    assert (report.rejected, report.sent) == (1, 1)  # the next event is still sent
    assert spool.pending() == []
    assert (tmp_path / "rejected" / "e0.reason.txt").exists()
    assert len(session.calls) == 2


def test_a_wrong_or_disabled_token_stops_everything_and_is_tried_again_in_a_minute(
    tmp_path: Path,
) -> None:
    send, session, spool, clock = sender(
        tmp_path, Reply(401), *[Reply(200, {"upload_url": None})] * 3, events=3
    )
    report = send.drain()
    assert report.auth_failed is True
    assert len(session.calls) == 1  # no point sending the rest with a token that is refused
    assert spool.count() == 3  # nothing is lost
    assert send.drain().auth_failed is True  # and the hub is not hammered
    assert len(session.calls) == 1
    clock.now += AUTH_RETRY_SECONDS + 1
    assert send.drain().auth_failed is False


def test_a_damaged_event_file_is_set_aside_and_the_rest_continue(tmp_path: Path) -> None:
    send, _, spool, _ = sender(tmp_path, Reply(201, {"upload_url": None}), events=2)
    (tmp_path / "pending" / "e0.json").write_text("{broken")
    report = send.drain()
    assert (report.rejected, report.sent) == (1, 1)
    assert spool.pending() == []


def test_only_a_limited_number_of_events_are_sent_per_round(tmp_path: Path) -> None:
    send, session, spool, _ = sender(tmp_path, *[Reply(200, {"upload_url": None})] * 5, events=5)
    assert send.drain(limit=2).sent == 2
    assert spool.count() == 3
    assert json.dumps(session.calls[0][2])  # the body is plain JSON
