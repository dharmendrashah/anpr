import threading
import uuid
from pathlib import Path
from typing import Any

import pytest
from anpr_core.edge import EdgeDecision, VerificationStatus
from anpr_edge.events import build_event
from anpr_edge.passes import PassSettings
from anpr_edge.pipeline import FramePipeline
from anpr_edge.runner import GateRunner
from anpr_edge.spool import Spool
from anpr_edge.types import Judgement, PlateRead, StageTimes
from anpr_edge.verification import (
    BackendRecord,
    BackendVerifier,
    VerifyRequest,
    VerifyResult,
    backend_record,
    request_id,
    verify_judgement,
)
from edge_support import (
    ITS_PLATE,
    NEAR_TRUCK,
    FakeDetector,
    FakeReader,
    FakeTimer,
    at,
    frame,
    picture,
)

REQUEST = VerifyRequest(
    event_id=uuid.UUID(int=7).hex,
    digits="1871",
    letters="WA",
    confidence=0.934,
    camera_id="cam-1",
    captured_at=at(5),
)


class Reply:
    def __init__(self, status: int, body: Any = None, text: str = "") -> None:
        self.status_code, self._body, self.text = status, body, text

    def json(self) -> Any:
        if self._body is None:
            raise ValueError("no json")
        return self._body


class Session:
    def __init__(self, outcome: Reply | Exception) -> None:
        self.outcome = outcome
        self.calls: list[tuple[str, dict[str, Any], dict[str, str], float]] = []

    def post(self, url: str, *, json: Any, headers: dict[str, str], timeout: float) -> Reply:
        self.calls.append((url, json, headers, timeout))
        if isinstance(self.outcome, Exception):
            raise self.outcome
        return self.outcome

    def put(self, url: str, *, data: bytes, headers: dict[str, str], timeout: float) -> Reply:
        raise AssertionError("the verifier never uploads")


def verifier(outcome: Reply | Exception) -> tuple[BackendVerifier, Session]:
    session = Session(outcome)
    return (
        BackendVerifier(
            session,
            url="https://backend.example/vehicle-details",
            token="secret-token",
            weighbridge="WB01",
            bounds={"cam-1": "outbound"},
            timeout_seconds=5.0,
            timer=FakeTimer(),
        ),
        session,
    )


def test_the_request_matches_what_the_backend_expects() -> None:
    backend, session = verifier(Reply(200, {"matchType": "ALL_DIGITS"}))
    backend.verify(REQUEST)
    [(url, body, headers, timeout)] = session.calls
    assert url == "https://backend.example/vehicle-details"
    assert headers == {"Authorization": "Bearer secret-token"}
    assert timeout == 5.0
    assert body == {
        "id": str(uuid.UUID(int=7)),
        "wb": "WB01",
        "vehicle": "1871WA",
        "confidence": 93.4,
        "camera": "cam-1",
        "bound": "outbound",
        "timestamp": at(5).isoformat(),
    }


def test_a_camera_with_no_direction_set_is_inbound() -> None:
    backend, session = verifier(Reply(200, {}))
    backend.verify(VerifyRequest(**{**REQUEST.__dict__, "camera_id": "cam-9"}))
    assert session.calls[0][1]["bound"] == "inbound"


def test_a_match_keeps_only_the_verdict_never_the_vehicle_record() -> None:
    gate_entry = {"driver": "A. Person", "phone": "999", "id": 12}
    backend, _ = verifier(
        Reply(
            200,
            {
                "matchType": "FULL_VEHICLE_NUMBER",
                "matchedValue": "1871WA",
                "nextAction": "TARE_WEIGHT",
                "data": gate_entry,
            },
        )
    )
    result = backend.verify(REQUEST)
    verification = result.verification
    assert verification.status is VerificationStatus.VERIFIED
    assert (verification.match_type, verification.matched_value, verification.next_action) == (
        "FULL_VEHICLE_NUMBER",
        "1871WA",
        "TARE_WEIGHT",
    )
    assert verification.queried == "1871WA"
    assert "driver" not in verification.model_dump_json()
    assert "A. Person" not in verification.model_dump_json()
    assert result.elapsed_ms == 25  # the fake clock ticks 25 ms per reading


@pytest.mark.parametrize(
    ("reply", "status", "http"),
    [
        (Reply(404, text="no vehicle"), VerificationStatus.NOT_FOUND, 404),
        (Reply(400, text="no digits in plate"), VerificationStatus.REJECTED, 400),
        (Reply(401), VerificationStatus.ERROR, 401),
        (Reply(403), VerificationStatus.ERROR, 403),
        (Reply(500), VerificationStatus.ERROR, 500),
        (Reply(409), VerificationStatus.ERROR, 409),
    ],
)
def test_each_backend_answer_becomes_a_clear_status(
    reply: Reply, status: VerificationStatus, http: int
) -> None:
    result = verifier(reply)[0].verify(REQUEST)
    assert (result.verification.status, result.verification.http_status) == (status, http)
    assert result.elapsed_ms == 25  # an unhappy answer is timed too


def test_a_refused_login_says_so_without_the_token() -> None:
    result = verifier(Reply(401, text="bad token secret-token"))[0].verify(REQUEST)
    assert "login" in (result.verification.message or "")
    assert "secret-token" not in result.verification.model_dump_json()


def test_a_200_without_json_is_an_error_not_a_crash() -> None:
    result = verifier(Reply(200))[0].verify(REQUEST)
    assert result.verification.status is VerificationStatus.ERROR


def test_a_200_with_surprising_json_is_still_a_match_with_blanks() -> None:
    result = verifier(Reply(200, ["not", "a", "dict"]))[0].verify(REQUEST)
    assert result.verification.status is VerificationStatus.VERIFIED
    assert result.verification.match_type is None


@pytest.mark.parametrize(
    "failure", [TimeoutError("slow"), ConnectionError("down"), OSError("no route")]
)
def test_a_network_failure_is_recorded_and_timed_never_raised(failure: Exception) -> None:
    result = verifier(failure)[0].verify(REQUEST)
    assert result.verification.status is VerificationStatus.ERROR
    assert type(failure).__name__ in (result.verification.message or "")
    assert result.verification.http_status is None
    assert result.elapsed_ms == 25


def test_long_backend_text_is_cut() -> None:
    result = verifier(Reply(400, text="x" * 5000))[0].verify(REQUEST)
    assert len(result.verification.message or "") == 200


def test_the_same_event_always_gets_the_same_request_id() -> None:
    hex_id = uuid.uuid4().hex
    assert request_id(hex_id) == request_id(hex_id) == str(uuid.UUID(hex_id))
    assert request_id("evt-1") == request_id("evt-1")  # not a UUID: derived, still stable
    assert request_id("evt-1") != request_id("evt-2")
    uuid.UUID(request_id("evt-1"))


# --- the policy: whom to ask -----------------------------------------------------------------


def judgement(**changes: Any) -> Judgement:
    values: dict[str, Any] = {
        "camera_id": "cam-1",
        "captured_at": at(5),
        "decision": EdgeDecision.READ,
        "detections": (NEAR_TRUCK, ITS_PLATE),
        "vehicle_area": 0.25,
        "digits": "1871",
        "letters": None,
        "ocr_confidence": 0.93,
        "plate_sharpness": 1.8,
        "frames_seen": 6,
        "agreeing_frames": 5,
        "other_vehicles": 0,
        "latency_ms": 300,
        "image": picture(),
        "stages": StageTimes(vehicle_ms=120, plate_ms=100, ocr_ms=80),
    }
    return Judgement(**{**values, **changes})


class Recorder:
    def __init__(self) -> None:
        self.asked: list[VerifyRequest] = []

    def verify(self, request: VerifyRequest) -> VerifyResult:
        self.asked.append(request)
        return verifier(Reply(200, {"matchType": "ALL_DIGITS"}))[0].verify(request)


def test_a_confident_read_is_asked_about() -> None:
    backend = Recorder()
    result = verify_judgement(backend, judgement(), "evt-1")
    assert [r.plate for r in backend.asked] == ["1871"]
    assert result.verification.status is VerificationStatus.VERIFIED


def test_an_unsure_read_is_asked_about_too() -> None:
    backend = Recorder()
    verify_judgement(backend, judgement(ocr_confidence=0.5), "evt-1")
    assert [r.plate for r in backend.asked] == ["1871"]
    assert backend.asked[0].confidence == 0.5


@pytest.mark.parametrize(
    ("changes", "reason"),
    [
        ({"decision": EdgeDecision.NO_PLATE, "digits": None, "ocr_confidence": None}, "no plate"),
        ({"decision": EdgeDecision.HELD, "digits": None}, "no plate"),
    ],
)
def test_missing_plates_are_not_sent_to_the_backend(changes: dict[str, Any], reason: str) -> None:
    backend = Recorder()
    result = verify_judgement(backend, judgement(**changes), "evt-1")
    assert backend.asked == []
    assert result.verification.status is VerificationStatus.SKIPPED
    assert reason in (result.verification.message or "")
    assert result.elapsed_ms is None


def test_a_device_with_no_backend_configured_says_so() -> None:
    result = verify_judgement(None, judgement(), "evt-1")
    assert result.verification.status is VerificationStatus.SKIPPED
    assert "switched off" in (result.verification.message or "")


# --- the event: timings ----------------------------------------------------------------------


def test_the_event_carries_each_stage_the_backend_and_the_total() -> None:
    verified = verifier(Reply(200, {"matchType": "ALL_DIGITS"}))[0].verify(REQUEST)
    event, _ = build_event(
        judgement(),
        event_id="evt-1",
        software_version="0.1.0",
        jpeg_quality=80,
        verified=verified,
    )
    assert event.timings is not None
    assert (event.timings.vehicle_ms, event.timings.plate_ms, event.timings.ocr_ms) == (
        120,
        100,
        80,
    )
    assert event.timings.backend_ms == 25
    assert event.timings.total_ms == 325  # 300 ms for the frame plus the backend
    assert event.verification is not None
    assert event.verification.match_type == "ALL_DIGITS"


def test_with_no_backend_call_the_total_is_just_the_frame() -> None:
    event, _ = build_event(
        judgement(),
        event_id="evt-1",
        software_version="0.1.0",
        jpeg_quality=80,
        verified=verify_judgement(None, judgement(), "evt-1"),
    )
    assert event.timings is not None
    assert (event.timings.backend_ms, event.timings.total_ms) == (None, 300)


# --- the runner: a slow backend must not stall the cameras -----------------------------------


class Gate:
    """A backend that waits until it is released, so the test can look at the gate meanwhile."""

    def __init__(self) -> None:
        self.entered = threading.Event()
        self.release = threading.Event()

    def verify(self, request: VerifyRequest) -> VerifyResult:
        self.entered.set()
        assert self.release.wait(5), "the test never released the backend"
        return verifier(Reply(404))[0].verify(request)


def test_a_slow_backend_does_not_stop_the_other_camera_from_being_watched(tmp_path: Path) -> None:
    backend = Gate()
    spool = Spool(tmp_path, max_bytes=50_000_000)
    ids = iter(f"evt-{n}" for n in range(100))
    runner = GateRunner(
        pipeline=FramePipeline(
            FakeDetector(NEAR_TRUCK),
            FakeDetector(ITS_PLATE),
            FakeReader(PlateRead("1871", 0.93)),
            timer=FakeTimer(),
        ),
        spool=spool,
        settings=PassSettings(),
        camera_ids=["cam-1", "cam-2"],
        software_version="0.1.0",
        jpeg_quality=80,
        new_id=lambda: next(ids),
        clock=lambda: 0.0,
        verifier=backend,
    )
    runner.process(frame(0, "cam-1"))
    closing = threading.Thread(target=runner.finish)
    closing.start()  # closes the pass, then waits inside the backend call
    assert backend.entered.wait(5)
    other = threading.Thread(target=runner.process, args=(frame(1, "cam-2"),))
    other.start()
    other.join(2)
    assert not other.is_alive(), "the second camera was blocked by the backend call"
    backend.release.set()
    closing.join(5)
    assert spool.count() >= 1
    stored, _ = spool.load(spool.pending()[0])
    assert stored.verification is not None
    assert stored.verification.status is VerificationStatus.NOT_FOUND
    assert stored.timings is not None
    assert stored.timings.backend_ms == 25


# --- the matched record's id and number, for the weighbridge controller ---------------------------

ID = "ab24acd3-451b-4916-8e1f-4dd822b18c5b"


def _found(data: Any) -> Reply:
    return Reply(200, {"matchType": "ALL_DIGITS", "matchedValue": "3422", "data": data})


def test_a_match_gives_the_records_id_and_full_number_apart_from_the_verdict() -> None:
    backend, _ = verifier(_found({"id": ID, "vehicle_no": "3422YB", "driver": "A. Person"}))
    result = backend.verify(REQUEST)
    assert result.record == BackendRecord(ID, "3422YB")
    assert "driver" not in result.verification.model_dump_json()
    assert ID not in result.verification.model_dump_json()  # never stored on the pass


@pytest.mark.parametrize(
    "data",
    [
        None,
        "text",
        {},
        {"id": ID},
        {"vehicle_no": "3422YB"},
        {"id": "", "vehicle_no": "3422YB"},
        {"id": ID, "vehicle_no": "  "},
        {"id": None, "vehicle_no": "3422YB"},
        {"id": True, "vehicle_no": "3422YB"},
        {"id": ID, "vehicle_no": ["3422YB"]},
        {"id": "x" * 101, "vehicle_no": "3422YB"},
        {"id": ID, "vehicle_no": "9" * 31},
    ],
)
def test_a_record_that_is_incomplete_or_too_long_gives_no_fields_at_all(data: Any) -> None:
    assert backend_record({"data": data}) is None


def test_the_limits_are_inclusive_and_a_numeric_id_becomes_text() -> None:
    assert backend_record({"data": {"id": "x" * 100, "vehicle_no": "9" * 30}}) is not None
    assert backend_record({"data": {"id": 12, "vehicle_no": "3422YB"}}) == BackendRecord(
        "12", "3422YB"
    )


def test_an_answer_with_no_data_gives_no_record() -> None:
    assert backend_record({"matchType": "ALL_DIGITS"}) is None
    assert backend_record(["data"]) is None


@pytest.mark.parametrize("status", [400, 404, 401, 500])
def test_an_answer_that_is_not_a_match_gives_no_record(status: int) -> None:
    backend, _ = verifier(Reply(status, {"data": {"id": ID, "vehicle_no": "3422YB"}}))
    assert backend.verify(REQUEST).record is None
