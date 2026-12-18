import threading
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from anpr_core.controller import ControllerLink, HandoverReport
from anpr_core.edge import Verification, VerificationStatus
from anpr_edge.handover import (
    IDLE_SECONDS,
    REPORT_KEEP_SECONDS,
    RETRY_SECONDS,
    ControllerHandover,
)
from anpr_edge.hub_client import HubClient, RejectedError
from anpr_edge.passes import PassSettings
from anpr_edge.pipeline import FramePipeline
from anpr_edge.runner import GateRunner
from anpr_edge.sender import Sender
from anpr_edge.service import Service
from anpr_edge.spool import Spool
from anpr_edge.types import PlateRead
from anpr_edge.verification import BackendRecord, VerifyRequest, VerifyResult
from edge_support import ITS_PLATE, NEAR_TRUCK, FakeDetector, FakeReader, FakeTimer, at, frame

TOKEN = "s3cret-controller-token"


class Reply:
    def __init__(self, status: int, body: Any = None) -> None:
        self.status_code, self._body, self.text = status, body or {}, ""

    def json(self) -> Any:
        return self._body


class Controller:
    """Answers each call with the next reply; an exception in the list is raised."""

    def __init__(self, *replies: Reply | Exception) -> None:
        self.replies = list(replies)
        self.calls: list[tuple[str, object, dict[str, str]]] = []

    def post(self, url: str, *, json: object, headers: dict[str, str], timeout: float) -> Reply:
        self.calls.append((url, json, headers))
        reply = self.replies.pop(0) if len(self.replies) > 1 else self.replies[0]
        if isinstance(reply, Exception):
            raise reply
        return reply


def stays() -> bool:
    return True


def leaves() -> bool:
    return False


class Clock:
    def __init__(self) -> None:
        self.now = 100.0

    def __call__(self) -> float:
        return self.now


def link(**changes: Any) -> ControllerLink:
    values: dict[str, Any] = {
        "enabled": True,
        "url": "http://172.19.22.11:8080",
        "token": TOKEN,
        "side": "LEFT",
    }
    return ControllerLink(**{**values, **changes})


def handover(*replies: Reply | Exception) -> tuple[ControllerHandover, Controller, Clock]:
    controller, clock = Controller(*replies), Clock()
    gate = ControllerHandover(controller, clock=clock, stop=threading.Event())
    gate.set_link(link())
    return gate, controller, clock


def test_a_confirmed_plate_is_sent_with_its_side_and_the_token() -> None:
    gate, controller, _ = handover(Reply(202, {"cycleId": "c1"}))
    gate.offer("evt-1", "1871", stays)
    assert gate.step() == IDLE_SECONDS
    url, body, headers = controller.calls[0]
    assert url == "http://172.19.22.11:8080/api/v1/vehicles"
    assert body == {"vehicleNumber": "1871", "side": "LEFT"}
    assert headers == {"Authorization": f"Bearer {TOKEN}"}
    assert gate.status == "1871: accepted, barrier opening"
    assert gate.step() == IDLE_SECONDS
    assert len(controller.calls) == 1  # an accepted vehicle is not sent again


def test_a_read_the_backend_did_not_confirm_is_told_to_the_controller_once() -> None:
    gate, controller, _ = handover(Reply(202))
    gate.report_unconfirmed("1871", "not_found")
    gate.step()
    gate.step()
    assert controller.calls == [
        (
            "http://172.19.22.11:8080/api/v1/unconfirmed",
            {"vehicleNumber": "1871", "side": "LEFT", "result": "not_found"},
            {"Authorization": f"Bearer {TOKEN}"},
        )
    ]


def test_an_unconfirmed_read_that_cannot_be_sent_is_dropped_not_retried(
    caplog: pytest.LogCaptureFixture,
) -> None:
    gate, controller, _ = handover(OSError("down"), Reply(202))
    gate.report_unconfirmed("1871", "error")
    gate.step()
    gate.step()
    assert len(controller.calls) == 1
    assert TOKEN not in caplog.text
    assert gate.status == ""  # it never shows as a failed hand-over of a vehicle


def test_an_unconfirmed_read_does_not_hold_up_or_replace_a_waiting_vehicle() -> None:
    gate, controller, _ = handover(Reply(202))
    gate.offer("evt-1", "1871", stays)
    gate.report_unconfirmed("4411", "not_found")
    gate.step()
    assert [call[0].rsplit("/", 1)[1] for call in controller.calls] == ["unconfirmed", "vehicles"]
    assert gate.pending_reports() == [("evt-1", HandoverReport(outcome="sent"))]


def test_nothing_is_told_when_the_controller_is_off() -> None:
    controller = Controller(Reply(202))
    gate = ControllerHandover(controller, clock=Clock(), stop=threading.Event())
    gate.report_unconfirmed("1871", "not_found")
    gate.step()
    assert controller.calls == []


def test_a_controller_that_is_not_ready_is_asked_again_until_it_accepts() -> None:
    gate, controller, clock = handover(Reply(409), Reply(409), Reply(202))
    gate.offer("evt-1", "1871", stays)
    assert gate.step() == RETRY_SECONDS
    assert "not ready" in gate.status
    assert gate.step() < RETRY_SECONDS + 0.001  # too early: nothing is sent
    assert len(controller.calls) == 1
    clock.now += RETRY_SECONDS
    assert gate.step() == RETRY_SECONDS
    clock.now += RETRY_SECONDS
    gate.step()
    assert len(controller.calls) == 3
    assert gate.status.endswith("accepted, barrier opening")


@pytest.mark.parametrize("busy", [Reply(409), Reply(503), ConnectionError("down")])
def test_a_vehicle_still_at_the_gate_is_sent_again_for_as_long_as_it_takes(
    busy: Reply | Exception,
) -> None:
    gate, controller, clock = handover(busy, busy, Reply(202))
    controller.replies = [busy] * 100 + [Reply(202)]
    gate.offer("evt-1", "1871", stays)
    for _ in range(100):  # 200 s: longer than any cap the controller's cycle would fit in
        assert gate.step() == RETRY_SECONDS
        clock.now += RETRY_SECONDS
    assert gate.pending_reports() == []
    gate.step()
    assert gate.pending_reports() == [("evt-1", HandoverReport(outcome="sent"))]
    assert len(controller.calls) == 101
    assert {c[1]["vehicleNumber"] for c in controller.calls} == {"1871"}  # type: ignore[index]


@pytest.mark.parametrize("busy", [Reply(409), Reply(503), ConnectionError("down")])
def test_it_stops_when_the_vehicle_is_no_longer_at_the_gate_and_says_why(
    busy: Reply | Exception,
) -> None:
    here = [True]
    gate, controller, clock = handover(busy)
    gate.offer("evt-1", "1871", lambda: here[0])
    gate.step()
    clock.now += RETRY_SECONDS
    gate.step()
    here[0] = False
    clock.now += RETRY_SECONDS
    assert gate.step() == IDLE_SECONDS
    assert "the vehicle left" in gate.status
    ((_, report),) = gate.pending_reports()
    assert report.outcome == "refused"
    assert report.note.endswith("for 4 s, then the vehicle left")
    sent = len(controller.calls)
    gate.step()
    assert len(controller.calls) == sent


def test_a_vehicle_that_has_left_still_gets_its_first_try() -> None:
    gate, controller, _ = handover(Reply(202))
    gate.offer("evt-1", "1871", leaves)
    gate.step()
    assert len(controller.calls) == 1
    assert gate.pending_reports() == [("evt-1", HandoverReport(outcome="sent"))]


@pytest.mark.parametrize(
    ("code", "words"), [(400, "refused the request"), (401, "refused the token")]
)
def test_a_refusal_that_retrying_cannot_cure_is_not_retried(code: int, words: str) -> None:
    gate, controller, clock = handover(Reply(code))
    gate.offer("evt-1", "1871", stays)
    gate.step()
    clock.now += RETRY_SECONDS
    gate.step()
    assert len(controller.calls) == 1
    assert words in gate.status


def test_the_token_never_appears_in_the_status_or_the_log(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level("DEBUG")
    for reply in (Reply(202), Reply(401), Reply(409), ConnectionError("down")):
        gate, _, _ = handover(reply)
        gate.offer("evt-1", "1871", stays)
        gate.step()
        assert TOKEN not in gate.status
    assert TOKEN not in caplog.text


def test_a_newer_vehicle_takes_the_place_of_one_still_waiting() -> None:
    gate, controller, clock = handover(Reply(409), Reply(202))
    gate.offer("evt-1", "1871", stays)
    gate.step()
    gate.offer("evt-2", "5812", stays)
    clock.now += RETRY_SECONDS
    gate.step()
    assert [call[1] for call in controller.calls] == [
        {"vehicleNumber": "1871", "side": "LEFT"},
        {"vehicleNumber": "5812", "side": "LEFT"},
    ]


def test_nothing_is_sent_when_the_hub_has_no_controller_or_it_is_switched_off() -> None:
    gate, controller, _ = handover(Reply(202))
    gate.set_link(None)
    gate.offer("evt-1", "1871", stays)
    gate.set_link(link(enabled=False))
    gate.offer("evt-1", "1871", stays)
    assert gate.step() == IDLE_SECONDS
    assert controller.calls == []
    assert gate.status == "off"


def test_switching_the_controller_off_drops_a_vehicle_that_was_waiting() -> None:
    gate, controller, clock = handover(Reply(409))
    gate.offer("evt-1", "1871", stays)
    gate.step()
    gate.set_link(None)
    clock.now += RETRY_SECONDS
    gate.step()
    assert len(controller.calls) == 1


def test_a_changed_side_applies_to_the_next_vehicle() -> None:
    gate, controller, _ = handover(Reply(202))
    gate.set_link(link(side="RIGHT"))
    gate.offer("evt-1", "1871", stays)
    gate.step()
    assert controller.calls[0][1] == {"vehicleNumber": "1871", "side": "RIGHT"}


# --- the backend's record goes along, so the controller can compare it with the kiosk's ---------

RECORD = BackendRecord("ab24acd3-451b-4916-8e1f-4dd822b18c5b", "3422YB")


def test_the_backend_record_is_sent_with_the_plate() -> None:
    gate, controller, _ = handover(Reply(202))
    gate.offer("evt-1", "3422", stays, RECORD)
    gate.step()
    assert controller.calls[0][1] == {
        "vehicleNumber": "3422",
        "side": "LEFT",
        "backendId": "ab24acd3-451b-4916-8e1f-4dd822b18c5b",
        "backendVehicleNumber": "3422YB",
    }


def test_with_no_record_neither_field_is_sent_not_even_empty() -> None:
    gate, controller, _ = handover(Reply(202))
    gate.offer("evt-1", "3422", stays)
    gate.step()
    assert controller.calls[0][1] == {"vehicleNumber": "3422", "side": "LEFT"}


def test_every_retry_carries_the_same_record() -> None:
    gate, controller, clock = handover(Reply(409), Reply(503), OSError("down"), Reply(202))
    gate.offer("evt-1", "3422", stays, RECORD)
    for _ in range(4):
        gate.step()
        clock.now += RETRY_SECONDS
    assert len(controller.calls) == 4
    assert {tuple(sorted(c[1].items())) for c in controller.calls} == {  # type: ignore[attr-defined]
        (
            ("backendId", RECORD.id),
            ("backendVehicleNumber", RECORD.vehicle_number),
            ("side", "LEFT"),
            ("vehicleNumber", "3422"),
        )
    }


def test_a_newer_vehicle_brings_its_own_record_not_the_old_one() -> None:
    gate, controller, _ = handover(Reply(202))
    gate.offer("evt-1", "3422", stays, RECORD)
    gate.offer("evt-2", "5812", stays)  # the backend found no record for this one
    gate.step()
    assert controller.calls[0][1] == {"vehicleNumber": "5812", "side": "LEFT"}


def test_a_refusal_of_the_extra_fields_is_a_normal_refusal() -> None:
    gate, _, _ = handover(Reply(400))
    gate.offer("evt-1", "3422", stays, RECORD)
    gate.step()
    assert gate.pending_reports()[0][1].outcome == "refused"


def test_the_runner_passes_the_confirming_backends_record_to_the_controller(
    tmp_path: Path,
) -> None:
    offers = Offers()
    gate = _runner(tmp_path, _verified(), offers, Backend(_verified(), RECORD))
    gate.process(frame(0))
    gate.finish()
    assert offers.records == [RECORD]


def test_the_early_offer_carries_the_record_and_the_closing_pass_does_not_send_another(
    tmp_path: Path,
) -> None:
    offers = Offers()
    gate = _runner(tmp_path, _verified(), offers, Backend(_verified(), RECORD))
    for seconds in (0, 0.5, 1.0):
        gate.process(frame(seconds))
    gate.finish()
    assert offers.records == [RECORD]


def test_a_record_never_reaches_the_pass_that_goes_to_the_hub(tmp_path: Path) -> None:
    offers = Offers()
    gate = _runner(tmp_path, _verified(), offers, Backend(_verified(), RECORD))
    gate.process(frame(0))
    gate.finish()
    spool = Spool(tmp_path, max_bytes=50_000_000)
    assert RECORD.id not in spool.load(spool.pending()[0])[0].model_dump_json()


# --- the runner hands over only what the backend confirmed --------------------------------------


class Backend:
    def __init__(self, check: Verification, record: BackendRecord | None = None) -> None:
        self._check = check
        self._record = record
        self.asked: list[VerifyRequest] = []

    def verify(self, request: VerifyRequest) -> VerifyResult:
        self.asked.append(request)
        return VerifyResult(self._check, 120, self._record)


class Offers:
    def __init__(self, active: bool = True) -> None:
        self.active = active
        self.plates: list[str] = []
        self.event_ids: list[str] = []
        self.records: list[BackendRecord | None] = []
        self.unconfirmed: list[tuple[str, str]] = []

    def report_unconfirmed(self, plate: str, result: str) -> None:
        self.unconfirmed.append((plate, result))

    def offer(
        self,
        event_id: str,
        plate: str,
        still_there: Callable[[], bool],
        record: BackendRecord | None = None,
    ) -> None:
        self.plates.append(plate)
        self.event_ids.append(event_id)
        self.records.append(record)
        self.still_there = still_there


def _runner(
    tmp_path: Path, check: Verification | None, offers: Offers, backend: Backend | None = None
) -> GateRunner:
    ids = iter(f"evt-{n}" for n in range(10))
    return GateRunner(
        pipeline=FramePipeline(
            FakeDetector(NEAR_TRUCK),
            FakeDetector(ITS_PLATE),
            FakeReader(PlateRead("1871", 0.93)),
            timer=FakeTimer(),
        ),
        spool=Spool(tmp_path, max_bytes=50_000_000),
        settings=PassSettings(),
        camera_ids=["cam-1"],
        software_version="0.1.0",
        jpeg_quality=80,
        new_id=lambda: next(ids),
        clock=lambda: 0.0,
        verifier=backend or (None if check is None else Backend(check)),
        handover=offers,
    )


def _pass(
    tmp_path: Path, check: Verification | None, active: bool = True
) -> tuple[list[str], HandoverReport | None]:
    offers = Offers(active)
    gate = _runner(tmp_path, check, offers)
    gate.process(frame(0))
    gate.finish()
    spool = Spool(tmp_path, max_bytes=50_000_000)
    return offers.plates, spool.load(spool.pending()[0])[0].handover


def _verified(**changes: Any) -> Verification:
    values: dict[str, Any] = {
        "status": VerificationStatus.VERIFIED,
        "match_type": "ALL_DIGITS",
        "matched_value": "1871",
    }
    return Verification(**{**values, **changes})


def test_a_pass_the_backend_confirmed_is_handed_over(tmp_path: Path) -> None:
    plates, known = _pass(tmp_path, _verified())
    assert plates == ["1871"]
    assert known is None  # the controller's answer follows


@pytest.mark.parametrize(
    ("check", "why"),
    [
        (None, "backend not asked"),
        (Verification(status=VerificationStatus.SKIPPED), "backend not asked"),
        (Verification(status=VerificationStatus.NOT_FOUND), "backend did not find the plate"),
        (
            Verification(status=VerificationStatus.ERROR, message="timeout"),
            "backend gave no usable answer",
        ),
    ],
)
def test_a_pass_the_backend_found_nothing_for_is_never_handed_over_and_says_why(
    tmp_path: Path, check: Verification | None, why: str
) -> None:
    plates, known = _pass(tmp_path, check)
    assert plates == []
    assert known == HandoverReport(outcome="not_sent", note=why)


@pytest.mark.parametrize(
    ("check", "result"),
    [
        (Verification(status=VerificationStatus.NOT_FOUND), "not_found"),
        (Verification(status=VerificationStatus.ERROR, message="timeout"), "error"),
        (Verification(status=VerificationStatus.REJECTED), "error"),
    ],
)
def test_a_read_the_backend_did_not_confirm_is_told_to_the_controller(
    tmp_path: Path, check: Verification, result: str
) -> None:
    offers = Offers()
    gate = _runner(tmp_path, check, offers)
    gate.process(frame(0))
    gate.finish()
    assert offers.plates == []
    assert offers.unconfirmed == [("1871", result)]


@pytest.mark.parametrize(
    "check",
    [None, Verification(status=VerificationStatus.SKIPPED), _verified()],
)
def test_nothing_is_told_for_a_read_that_was_not_asked_or_was_confirmed(
    tmp_path: Path, check: Verification | None
) -> None:
    offers = Offers()
    gate = _runner(tmp_path, check, offers)
    gate.process(frame(0))
    gate.finish()
    assert offers.unconfirmed == []


def test_a_gate_with_no_controller_tells_nothing(tmp_path: Path) -> None:
    offers = Offers(active=False)
    gate = _runner(tmp_path, Verification(status=VerificationStatus.NOT_FOUND), offers)
    gate.process(frame(0))
    gate.finish()
    assert offers.unconfirmed == []


@pytest.mark.parametrize(
    "check",
    [
        _verified(matched_value="1872"),
        _verified(match_type="FIRST_3_DIGITS", matched_value="187"),
        _verified(match_type="LAST_4_DIGITS", matched_value="1871"),
    ],
)
def test_a_pass_the_backend_matched_only_in_part_is_handed_over_too(
    tmp_path: Path, check: Verification
) -> None:
    plates, known = _pass(tmp_path, check)
    assert plates == ["1871"]  # what the camera read; the controller compares the record
    assert known is None


def test_the_vehicle_counts_as_at_the_gate_until_its_pass_is_closed(tmp_path: Path) -> None:
    offers = Offers()
    gate = _runner(tmp_path, _verified(), offers)
    gate.process(frame(0))
    assert offers.plates == []  # the pass is still open
    gate.process(frame(11))  # a long stay: the pass is reported while the vehicle is still there
    assert offers.plates == ["1871"]
    assert offers.still_there()
    gate.flush(at(12))
    assert offers.still_there()
    gate.flush(at(20))  # no vehicle for longer than the gap
    assert not offers.still_there()


def test_a_vehicle_whose_pass_ended_by_its_leaving_is_not_at_the_gate(tmp_path: Path) -> None:
    offers = Offers()
    gate = _runner(tmp_path, _verified(), offers)
    gate.process(frame(0))
    gate.finish()
    assert offers.plates == ["1871"]
    assert not offers.still_there()


def test_a_gate_with_no_controller_records_nothing_on_its_passes(tmp_path: Path) -> None:
    assert _pass(tmp_path, _verified(), active=False) == ([], None)
    assert _pass(tmp_path / "b", None, active=False) == ([], None)


# --- a confirmed vehicle goes to the controller before its pass closes ---------------------------


def _early(
    tmp_path: Path, check: Verification, *, active: bool = True
) -> tuple[GateRunner, Offers, Backend]:
    offers, backend = Offers(active), Backend(check)
    return _runner(tmp_path, check, offers, backend), offers, backend


def test_a_vehicle_is_handed_over_while_it_is_still_there_once_two_frames_agree(
    tmp_path: Path,
) -> None:
    gate, offers, backend = _early(tmp_path, _verified())
    gate.process(frame(0))
    assert (offers.plates, backend.asked) == ([], [])  # one frame is not enough
    gate.process(frame(0.5))
    assert offers.plates == ["1871"]  # the pass is still open
    assert offers.still_there()
    gate.process(frame(1.0))
    gate.finish()
    assert offers.plates == ["1871"]  # not again when the pass closes


def test_a_partial_match_waits_for_the_final_vote_and_is_then_handed_over_once(
    tmp_path: Path,
) -> None:
    gate, offers, backend = _early(
        tmp_path, _verified(match_type="FIRST_3_DIGITS", matched_value="187")
    )
    for seconds in (0, 0.5, 1.0):
        gate.process(frame(seconds))
    assert offers.plates == []  # the controller keeps the first record it gets, so not yet
    gate.finish()
    assert offers.plates == ["1871"]
    assert len(backend.asked) == 1


def test_the_closed_pass_keeps_the_id_it_was_handed_over_under_and_asks_the_backend_once(
    tmp_path: Path,
) -> None:
    gate, offers, backend = _early(tmp_path, _verified())
    for seconds in (0, 0.5, 1.0):
        gate.process(frame(seconds))
    gate.finish()
    spool = Spool(tmp_path, max_bytes=50_000_000)
    event = spool.load(spool.pending()[0])[0]
    assert offers.event_ids == [event.id]
    assert len(backend.asked) == 1  # the answer was kept, not asked for again
    assert event.verification is not None
    assert event.verification.status is VerificationStatus.VERIFIED
    assert event.handover is None  # the controller's answer follows


def test_a_vehicle_the_backend_did_not_confirm_early_is_not_asked_again_for_the_same_read(
    tmp_path: Path,
) -> None:
    gate, offers, backend = _early(tmp_path, Verification(status=VerificationStatus.NOT_FOUND))
    for seconds in (0, 0.5, 1.0, 1.5):
        gate.process(frame(seconds))
    gate.finish()
    assert (offers.plates, len(backend.asked)) == ([], 1)
    spool = Spool(tmp_path, max_bytes=50_000_000)
    event = spool.load(spool.pending()[0])[0]
    assert event.handover == HandoverReport(
        outcome="not_sent", note="backend did not find the plate"
    )


def test_each_early_call_has_its_own_id_apart_from_the_pass_id(tmp_path: Path) -> None:
    gate, _, backend = _early(tmp_path, Verification(status=VerificationStatus.ERROR))
    for seconds in (0, 0.5, 1.0, 1.5, 2.0):
        gate.process(frame(seconds))
    assert [r.event_id for r in backend.asked] == ["evt-0-1", "evt-0-2"]  # an error is retried, but
    gate.finish()  # only twice before the close, which asks as it always did
    assert [r.event_id for r in backend.asked][-1] == "evt-0"


def test_a_gate_with_no_controller_asks_the_backend_only_when_the_pass_closes(
    tmp_path: Path,
) -> None:
    gate, offers, backend = _early(tmp_path, _verified(), active=False)
    for seconds in (0, 0.5, 1.0):
        gate.process(frame(seconds))
    assert backend.asked == []
    gate.finish()
    assert (offers.plates, len(backend.asked)) == ([], 1)


def test_the_next_vehicle_gets_a_new_early_pass(tmp_path: Path) -> None:
    gate, offers, _ = _early(tmp_path, _verified())
    for seconds in (0, 0.5):
        gate.process(frame(seconds))
    for seconds in (10, 10.5):  # a gap of more than two seconds: another vehicle
        gate.process(frame(seconds))
    assert offers.event_ids == ["evt-0", "evt-1"]  # one id per vehicle


# --- what the controller answered is kept for the pass until the hub has it ----------------------


def test_each_answer_is_kept_for_its_pass() -> None:
    sent, _, _ = handover(Reply(202))
    sent.offer("evt-1", "1871", stays)
    sent.step()
    assert sent.pending_reports() == [("evt-1", HandoverReport(outcome="sent"))]
    sent.delivered("evt-1")
    assert sent.pending_reports() == []

    refused, _, _ = handover(Reply(401))
    refused.offer("evt-2", "1871", stays)
    refused.step()
    assert refused.pending_reports() == [
        (
            "evt-2",
            HandoverReport(outcome="refused", note="the controller refused the token (HTTP 401)"),
        )
    ]


def test_a_vehicle_the_controller_never_took_is_refused_with_the_last_answer() -> None:
    here = [True]
    gate, _, clock = handover(Reply(409))
    gate.offer("evt-1", "1871", lambda: here[0])
    gate.step()
    here[0] = False
    clock.now += 7
    gate.step()
    assert gate.pending_reports() == [
        ("evt-1", HandoverReport(outcome="refused", note="HTTP 409 for 7 s, then the vehicle left"))
    ]


def test_a_vehicle_that_was_replaced_or_dropped_says_so() -> None:
    gate, _, _ = handover(Reply(409))
    gate.offer("evt-1", "1871", stays)
    gate.offer("evt-2", "5812", stays)
    assert dict(gate.pending_reports()) == {
        "evt-1": HandoverReport(outcome="not_sent", note="a newer vehicle took its place")
    }
    gate.set_link(None)
    assert dict(gate.pending_reports())["evt-2"].note == "the controller was switched off"


def test_an_answer_the_hub_never_asked_for_is_forgotten_after_a_while() -> None:
    gate, _, clock = handover(Reply(202))
    gate.offer("evt-1", "1871", stays)
    gate.step()
    clock.now += REPORT_KEEP_SECONDS + 1
    assert gate.pending_reports() == []


# --- the gate learns where the controller is from the hub ---------------------------------------


class Hub:
    def __init__(self, controller: object) -> None:
        self.controller, self.down = controller, False
        self.known: set[str] = set()  # the passes this hub has
        self.told: list[tuple[str, object]] = []

    def post(self, url: str, *, json: object, headers: dict[str, str], timeout: float) -> Reply:
        if self.down:
            raise ConnectionError("hub unreachable")
        if url.endswith("/handover"):
            event_id = url.split("/")[-2]
            if event_id not in self.known:
                return Reply(404)
            self.told.append((event_id, json))
        return Reply(200, {"release": None})

    def get(self, url: str, *, headers: dict[str, str], timeout: float) -> Reply:
        if self.down:
            raise ConnectionError("hub unreachable")
        assert url.endswith("/api/edge/controller")
        return Reply(200, self.controller)

    def put(self, url: str, *, data: bytes, headers: dict[str, str], timeout: float) -> Reply:
        return Reply(200)


def _service(tmp_path: Path, hub: Hub) -> tuple[Service, ControllerHandover]:
    spool = Spool(tmp_path, max_bytes=50_000_000)
    runner = GateRunner(
        pipeline=FramePipeline(
            FakeDetector(NEAR_TRUCK),
            FakeDetector(ITS_PLATE),
            FakeReader(PlateRead("1871", 0.93)),
            timer=FakeTimer(),
        ),
        spool=spool,
        settings=PassSettings(),
        camera_ids=["cam-1"],
        software_version="0.1.0",
        jpeg_quality=80,
        new_id=lambda: "evt-0",
        clock=lambda: 0.0,
    )
    client = HubClient("https://hub.example", "t" * 30, hub)
    gate = ControllerHandover(Controller(Reply(202)), clock=Clock(), stop=threading.Event())
    service = Service(
        runner=runner,
        sources=[],
        sender=Sender(spool, client, lambda: 0.0),
        client=client,
        stop=threading.Event(),
        heartbeat_seconds=30,
        send_interval_seconds=0.01,
        clock=lambda: 0.0,
        handover=gate,
    )
    return service, gate


def test_the_heartbeat_picks_up_the_controller_and_a_change_replaces_it(tmp_path: Path) -> None:
    hub = Hub({"controller": link().model_dump()})
    service, gate = _service(tmp_path, hub)
    service.maintain()
    gate.offer("evt-1", "1871", stays)
    assert gate.step() == IDLE_SECONDS
    assert gate.status == "1871: accepted, barrier opening"
    hub.controller = {"controller": None}
    service._next_heartbeat = 0.0  # the next beat is due
    service.maintain()
    assert gate.status == "off"


def test_a_hub_that_is_down_leaves_the_controller_as_it_was(tmp_path: Path) -> None:
    hub = Hub({"controller": link().model_dump()})
    service, gate = _service(tmp_path, hub)
    service.maintain()
    hub.down = True
    service._next_heartbeat = 0.0  # the next beat is due
    service.maintain()
    gate.offer("evt-1", "1871", stays)
    gate.step()
    assert gate.status == "1871: accepted, barrier opening"


def test_a_malformed_controller_answer_is_refused(tmp_path: Path) -> None:
    client = HubClient("https://hub.example", "t" * 30, Hub({"controller": {"url": 5}}))
    with pytest.raises(RejectedError):
        client.controller()


def test_the_hub_is_told_how_a_pass_went_once_it_has_the_pass(tmp_path: Path) -> None:
    hub = Hub({"controller": link().model_dump()})
    service, gate = _service(tmp_path, hub)
    service.maintain()
    gate.offer("evt-1", "1871", stays)
    gate.step()
    service.maintain()  # the hub does not have this pass yet
    assert hub.told == []
    assert gate.pending_reports() != []
    hub.known.add("evt-1")
    service.maintain()
    assert hub.told == [("evt-1", {"outcome": "sent", "note": ""})]
    assert gate.pending_reports() == []


def test_a_hub_that_is_down_is_told_later(tmp_path: Path) -> None:
    hub = Hub({"controller": link().model_dump()})
    hub.known.add("evt-1")
    service, gate = _service(tmp_path, hub)
    service.maintain()
    gate.offer("evt-1", "1871", stays)
    gate.step()
    hub.down = True
    service.maintain()
    assert gate.pending_reports() != []
    hub.down = False
    service.maintain()
    assert len(hub.told) == 1
