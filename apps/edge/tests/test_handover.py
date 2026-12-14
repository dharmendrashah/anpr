import threading
from pathlib import Path
from typing import Any

import pytest
from anpr_core.controller import ControllerLink
from anpr_core.edge import Verification, VerificationStatus
from anpr_edge.handover import GIVE_UP_SECONDS, IDLE_SECONDS, RETRY_SECONDS, ControllerHandover
from anpr_edge.hub_client import HubClient, RejectedError
from anpr_edge.passes import PassSettings
from anpr_edge.pipeline import FramePipeline
from anpr_edge.runner import GateRunner
from anpr_edge.sender import Sender
from anpr_edge.service import Service
from anpr_edge.spool import Spool
from anpr_edge.types import PlateRead
from anpr_edge.verification import VerifyRequest, VerifyResult
from edge_support import ITS_PLATE, NEAR_TRUCK, FakeDetector, FakeReader, FakeTimer, frame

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
    gate.offer("1871")
    assert gate.step() == IDLE_SECONDS
    url, body, headers = controller.calls[0]
    assert url == "http://172.19.22.11:8080/api/v1/vehicles"
    assert body == {"vehicleNumber": "1871", "side": "LEFT"}
    assert headers == {"Authorization": f"Bearer {TOKEN}"}
    assert gate.status == "1871: accepted, barrier opening"
    assert gate.step() == IDLE_SECONDS
    assert len(controller.calls) == 1  # an accepted vehicle is not sent again


def test_a_controller_that_is_not_ready_is_asked_again_until_it_accepts() -> None:
    gate, controller, clock = handover(Reply(409), Reply(409), Reply(202))
    gate.offer("1871")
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
def test_it_gives_up_after_the_time_allowed_and_says_why(busy: Reply | Exception) -> None:
    gate, controller, clock = handover(busy)
    gate.offer("1871")
    gate.step()
    clock.now += GIVE_UP_SECONDS
    assert gate.step() == IDLE_SECONDS
    assert "gave up" in gate.status
    sent = len(controller.calls)
    gate.step()
    assert len(controller.calls) == sent


@pytest.mark.parametrize(
    ("code", "words"), [(400, "refused the request"), (401, "refused the token")]
)
def test_a_refusal_that_retrying_cannot_cure_is_not_retried(code: int, words: str) -> None:
    gate, controller, clock = handover(Reply(code))
    gate.offer("1871")
    gate.step()
    clock.now += RETRY_SECONDS
    gate.step()
    assert len(controller.calls) == 1
    assert words in gate.status


def test_the_token_never_appears_in_the_status_or_the_log(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level("DEBUG")
    for reply in (Reply(202), Reply(401), Reply(409), ConnectionError("down")):
        gate, _, _ = handover(reply)
        gate.offer("1871")
        gate.step()
        assert TOKEN not in gate.status
    assert TOKEN not in caplog.text


def test_a_newer_vehicle_takes_the_place_of_one_still_waiting() -> None:
    gate, controller, clock = handover(Reply(409), Reply(202))
    gate.offer("1871")
    gate.step()
    gate.offer("5812")
    clock.now += RETRY_SECONDS
    gate.step()
    assert [call[1] for call in controller.calls] == [
        {"vehicleNumber": "1871", "side": "LEFT"},
        {"vehicleNumber": "5812", "side": "LEFT"},
    ]


def test_nothing_is_sent_when_the_hub_has_no_controller_or_it_is_switched_off() -> None:
    gate, controller, _ = handover(Reply(202))
    gate.set_link(None)
    gate.offer("1871")
    gate.set_link(link(enabled=False))
    gate.offer("1871")
    assert gate.step() == IDLE_SECONDS
    assert controller.calls == []
    assert gate.status == "off"


def test_switching_the_controller_off_drops_a_vehicle_that_was_waiting() -> None:
    gate, controller, clock = handover(Reply(409))
    gate.offer("1871")
    gate.step()
    gate.set_link(None)
    clock.now += RETRY_SECONDS
    gate.step()
    assert len(controller.calls) == 1


def test_a_changed_side_applies_to_the_next_vehicle() -> None:
    gate, controller, _ = handover(Reply(202))
    gate.set_link(link(side="RIGHT"))
    gate.offer("1871")
    gate.step()
    assert controller.calls[0][1] == {"vehicleNumber": "1871", "side": "RIGHT"}


# --- the runner hands over only what the backend confirmed --------------------------------------


class Backend:
    def __init__(self, check: Verification) -> None:
        self._check = check

    def verify(self, request: VerifyRequest) -> VerifyResult:
        return VerifyResult(self._check, 120)


class Offers:
    def __init__(self) -> None:
        self.plates: list[str] = []

    def offer(self, plate: str) -> None:
        self.plates.append(plate)


def _pass(tmp_path: Path, check: Verification | None, vehicles: FakeDetector) -> list[str]:
    offers = Offers()
    ids = iter(f"evt-{n}" for n in range(10))
    gate = GateRunner(
        pipeline=FramePipeline(
            vehicles,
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
        verifier=None if check is None else Backend(check),
        handover=offers,
    )
    gate.process(frame(0))
    gate.finish()
    return offers.plates


def _verified(**changes: Any) -> Verification:
    values: dict[str, Any] = {
        "status": VerificationStatus.VERIFIED,
        "match_type": "ALL_DIGITS",
        "matched_value": "1871",
    }
    return Verification(**{**values, **changes})


def test_a_pass_the_backend_confirmed_is_handed_over(tmp_path: Path) -> None:
    assert _pass(tmp_path, _verified(), FakeDetector(NEAR_TRUCK)) == ["1871"]


@pytest.mark.parametrize(
    "check",
    [
        None,
        Verification(status=VerificationStatus.NOT_FOUND),
        Verification(status=VerificationStatus.ERROR, message="timeout"),
        _verified(matched_value="1872"),
        _verified(match_type="THREE_DIGITS"),
    ],
)
def test_a_pass_the_backend_did_not_confirm_is_never_handed_over(
    tmp_path: Path, check: Verification | None
) -> None:
    assert _pass(tmp_path, check, FakeDetector(NEAR_TRUCK)) == []


# --- the gate learns where the controller is from the hub ---------------------------------------


class Hub:
    def __init__(self, controller: object) -> None:
        self.controller, self.down = controller, False

    def post(self, url: str, *, json: object, headers: dict[str, str], timeout: float) -> Reply:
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
    gate.offer("1871")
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
    gate.offer("1871")
    gate.step()
    assert gate.status == "1871: accepted, barrier opening"


def test_a_malformed_controller_answer_is_refused(tmp_path: Path) -> None:
    client = HubClient("https://hub.example", "t" * 30, Hub({"controller": {"url": 5}}))
    with pytest.raises(RejectedError):
        client.controller()
