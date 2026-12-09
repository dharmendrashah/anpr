import threading
from collections.abc import Iterator
from pathlib import Path
from typing import Any

from anpr_edge.hub_client import HubClient
from anpr_edge.passes import PassSettings
from anpr_edge.pipeline import FramePipeline
from anpr_edge.runner import GateRunner
from anpr_edge.sender import Sender
from anpr_edge.service import Service
from anpr_edge.spool import Spool
from anpr_edge.types import Frame, PlateRead
from edge_support import ITS_PLATE, NEAR_TRUCK, FakeDetector, FakeReader, FakeTimer, at, frame


class Reply:
    def __init__(self, status: int = 200, body: Any = None) -> None:
        self.status_code, self._body, self.text = status, body or {}, ""

    def json(self) -> Any:
        return self._body


class Hub:
    """A hub that answers every call; remembers what was asked, and can be 'down'."""

    def __init__(self) -> None:
        self.calls: list[str] = []
        self.down = False

    def post(self, url: str, *, json: object, headers: dict[str, str], timeout: float) -> Reply:
        if self.down:
            raise ConnectionError("hub unreachable")
        path = url.split("/api/edge/")[1]
        self.calls.append(path)
        if path == "events":
            return Reply(201, {"upload_url": "https://up/x"})
        return Reply(200, {"upload_url": None})

    def get(self, url: str, *, headers: dict[str, str], timeout: float) -> Reply:
        self.calls.append("release")
        return Reply(200, {"release": None})

    def put(self, url: str, *, data: bytes, headers: dict[str, str], timeout: float) -> Reply:
        self.calls.append("PUT")
        return Reply(200)


class Clock:
    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        return self.now


class Frames:
    def __init__(self, camera: str, frames: list[Frame], crash: bool = False) -> None:
        self.camera_id = camera
        self._frames = frames
        self._crash = crash

    def frames(self) -> Iterator[Frame]:
        yield from self._frames
        if self._crash:
            raise RuntimeError("camera cable pulled")


def build(
    tmp_path: Path, *sources: Frames, hub: Hub | None = None
) -> tuple[Service, Hub, Spool, Clock, threading.Event]:
    hub = hub or Hub()
    clock = Clock()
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
        camera_ids=["cam-1", "cam-2"],
        software_version="0.1.0",
        jpeg_quality=80,
        new_id=iter(f"evt-{n}" for n in range(100)).__next__,
        clock=clock,
    )
    client = HubClient("https://hub.example", "t" * 30, hub)
    stop = threading.Event()
    service = Service(
        runner=runner,
        sources=list(sources),
        sender=Sender(spool, client, clock),
        client=client,
        stop=stop,
        heartbeat_seconds=30,
        send_interval_seconds=0.01,
        clock=clock,
        now=lambda: at(100),
    )
    return service, hub, spool, clock, stop


def test_a_finished_recording_is_judged_and_handed_over_to_the_hub(tmp_path: Path) -> None:
    service, hub, spool, _, _ = build(tmp_path, Frames("cam-1", [frame(0), frame(0.5)]))
    assert service.run() == 0
    assert spool.pending() == []
    assert hub.calls.count("events") == 1
    assert "PUT" in hub.calls
    assert "events/evt-0/confirm" in hub.calls
    assert hub.calls[0] == "heartbeat"


def test_the_heartbeat_goes_out_when_it_is_due_and_not_before(tmp_path: Path) -> None:
    service, hub, _, clock, _ = build(tmp_path)
    service.maintain()
    service.maintain()
    assert hub.calls == ["heartbeat"]
    clock.now = 29
    service.maintain()
    assert hub.calls == ["heartbeat"]
    clock.now = 31
    service.maintain()
    assert hub.calls == ["heartbeat", "heartbeat"]


def test_a_hub_that_is_down_costs_nothing_but_time_events_wait_in_the_spool(
    tmp_path: Path,
) -> None:
    hub = Hub()
    hub.down = True
    service, _, spool, clock, _ = build(tmp_path, Frames("cam-1", [frame(0)]), hub=hub)
    assert service.run() == 0  # the cameras were fine, and the heartbeat failure was survived
    assert spool.pending() == ["evt-0"]
    hub.down = False
    clock.now = 1000  # long after the retry delay
    service.maintain()
    assert spool.pending() == []


def test_a_camera_that_crashes_stops_the_service_with_an_error_code(tmp_path: Path) -> None:
    service, _, _, _, stop = build(
        tmp_path, Frames("cam-1", [frame(0)], crash=True), Frames("cam-2", [])
    )
    assert service.run() == 1
    assert service.failed == ["cam-1"]
    assert stop.is_set()


def test_asking_the_service_to_stop_ends_it_cleanly_and_keeps_pending_events(
    tmp_path: Path,
) -> None:
    endless = Frames("cam-1", [frame(n * 0.1) for n in range(5)])
    service, _, spool, _, stop = build(tmp_path, endless)
    stop.set()  # asked to stop before it even began
    assert service.run() == 0
    assert spool.pending() == []  # whatever was pending was reported and handed over
