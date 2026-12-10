from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import numpy as np
import pytest
from anpr_core.edge import EdgeDecision
from anpr_edge.passes import PassSettings
from anpr_edge.pipeline import FramePipeline
from anpr_edge.runner import SILENT_AFTER_SECONDS, GateRunner
from anpr_edge.sources import RECONNECT_SECONDS, CaptureSource, DirectorySource
from anpr_edge.spool import Spool
from anpr_edge.types import PlateRead
from edge_support import ITS_PLATE, NEAR_TRUCK, FakeDetector, FakeReader, FakeTimer, at, frame
from PIL import Image

SETTINGS = PassSettings(gap_seconds=2.0, max_seconds=10.0, read_confidence=0.85)


class Clock:
    def __init__(self) -> None:
        self.now = 100.0

    def __call__(self) -> float:
        return self.now


def runner(
    tmp_path: Path, vehicles: FakeDetector, reader: FakeReader | None = None, **extra: Any
) -> tuple[GateRunner, Spool, Clock]:
    spool = Spool(tmp_path, max_bytes=50_000_000)
    clock = Clock()
    ids = iter(f"evt-{n}" for n in range(1000))
    gate = GateRunner(
        pipeline=FramePipeline(
            vehicles,
            FakeDetector(ITS_PLATE),
            reader or FakeReader(PlateRead("1871", 0.93)),
            timer=FakeTimer(),
            models={"plate": "plate-abc"},
            release_version="1.2.0",
        ),
        spool=spool,
        settings=SETTINGS,
        camera_ids=["cam-1", "cam-2"],
        software_version="0.1.0",
        jpeg_quality=80,
        new_id=lambda: next(ids),
        clock=clock,
        **extra,
    )
    return gate, spool, clock


def test_a_vehicle_passing_the_camera_is_queued_once_when_it_has_left(tmp_path: Path) -> None:
    # vehicle in view for three frames, then an empty frame 3 s later
    vehicles = FakeDetector(script=[[NEAR_TRUCK], [NEAR_TRUCK], [NEAR_TRUCK], []])
    gate, spool, _ = runner(tmp_path, vehicles)
    assert gate.process(frame(0)) == []
    assert gate.process(frame(0.5)) == []
    assert gate.process(frame(1.0)) == []
    assert gate.process(frame(4.0)) == ["evt-0"]
    event, jpeg = spool.load("evt-0")
    assert (event.decision, event.digits, event.frames_seen) == (EdgeDecision.READ, "1871", 3)
    assert event.models == {"plate": "plate-abc"}
    assert event.release_version == "1.2.0"
    assert jpeg.startswith(b"\xff\xd8")


def test_a_camera_that_goes_quiet_still_closes_the_pass_through_flush(tmp_path: Path) -> None:
    gate, spool, _ = runner(tmp_path, FakeDetector(NEAR_TRUCK))
    gate.process(frame(0))
    assert gate.flush(at(1)) == []
    assert gate.flush(at(5)) == ["evt-0"]
    assert spool.count() == 1


def test_the_end_of_the_input_reports_what_is_pending(tmp_path: Path) -> None:
    gate, _, _ = runner(tmp_path, FakeDetector(NEAR_TRUCK))
    gate.process(frame(0))
    assert gate.finish() == ["evt-0"]
    assert gate.finish() == []


def test_two_cameras_keep_separate_passes(tmp_path: Path) -> None:
    gate, spool, _ = runner(tmp_path, FakeDetector(NEAR_TRUCK))
    gate.process(frame(0, "cam-1"))
    gate.process(frame(0.1, "cam-2"))
    assert len(gate.finish()) == 2
    cameras = sorted(spool.load(i)[0].camera_id for i in spool.pending())
    assert cameras == ["cam-1", "cam-2"]


def test_a_frame_from_an_unknown_camera_is_a_programming_error(tmp_path: Path) -> None:
    gate, _, _ = runner(tmp_path, FakeDetector())
    with pytest.raises(KeyError, match="cam-9"):
        gate.process(frame(0, "cam-9"))


class Exploding:
    def detect_image(self, picture: Image.Image) -> list[Any]:
        raise RuntimeError("GPU fell over")


def test_a_frame_that_cannot_be_analysed_never_stops_the_camera(tmp_path: Path) -> None:
    gate, spool, _ = runner(tmp_path, FakeDetector())
    gate._pipeline._vehicles = Exploding()
    assert gate.process(frame(0)) == []
    assert gate.heartbeat().camera_status["cam-1"] == "analysis failed: RuntimeError"
    assert spool.count() == 0


def test_the_heartbeat_reports_cameras_models_and_queue(tmp_path: Path) -> None:
    gate, _, clock = runner(tmp_path, FakeDetector(NEAR_TRUCK))
    beat = gate.heartbeat()
    assert beat.camera_status == {"cam-1": "no frames yet", "cam-2": "no frames yet"}
    gate.process(frame(0, "cam-1"))
    gate.finish()
    clock.now += SILENT_AFTER_SECONDS + 5
    beat = gate.heartbeat()
    assert beat.camera_status["cam-1"] == f"no frames for {int(SILENT_AFTER_SECONDS + 5)} s"
    assert (beat.queue_depth, beat.models, beat.software_version) == (
        1,
        {"plate": "plate-abc"},
        "0.1.0",
    )
    gate.process(frame(40, "cam-1"))
    assert gate.heartbeat().camera_status["cam-1"] == "ok"


# --- frame sources --------------------------------------------------------------------------


def _save(folder: Path, name: str, colour: int = 100) -> None:
    Image.new("RGB", (32, 24), (colour, colour, colour)).save(folder / name)


def test_a_folder_is_replayed_in_time_order_from_the_names(tmp_path: Path) -> None:
    _save(tmp_path, "20261204_200000_000000_late.jpg", 1)
    _save(tmp_path, "20261204_195900_500000_early.jpg", 2)
    (tmp_path / "notes.txt").write_text("not a picture")
    (tmp_path / "broken.jpg").write_bytes(b"not a jpeg")
    frames = list(DirectorySource("cam-1", tmp_path).frames())
    assert [f.image.getpixel((0, 0)) for f in frames] == [(2, 2, 2), (1, 1, 1)]
    assert frames[0].captured_at == datetime(2026, 12, 4, 19, 59, 0, 500000, tzinfo=timezone.utc)
    assert frames[0].captured_at < frames[1].captured_at
    assert all(f.camera_id == "cam-1" for f in frames)


def test_a_folder_can_be_sampled_every_nth_picture(tmp_path: Path) -> None:
    for n in range(6):
        _save(tmp_path, f"20261204_20000{n}_000000.jpg")
    assert len(list(DirectorySource("c", tmp_path, stride=3).frames())) == 2


def test_a_picture_without_a_time_in_its_name_uses_the_file_time(tmp_path: Path) -> None:
    _save(tmp_path, "holiday.jpg")
    [only] = DirectorySource("c", tmp_path).frames()
    assert abs((datetime.now(timezone.utc) - only.captured_at).total_seconds()) < 60


class FakeCapture:
    def __init__(self, count: int) -> None:
        self._left = count
        self.released = False

    def read(self) -> tuple[bool, Any]:
        if self._left == 0:
            return False, None
        self._left -= 1
        array = np.zeros((24, 32, 3), dtype=np.uint8)
        array[:, :, 0] = 255  # BGR blue
        return True, array

    def release(self) -> None:
        self.released = True


def test_a_video_gives_every_nth_frame_in_rgb_and_ends_when_it_ends() -> None:
    capture = FakeCapture(10)
    source = CaptureSource("cam-1", lambda: capture, stride=5, reconnect=False)
    frames = list(source.frames())
    assert len(frames) == 2
    assert frames[0].image.getpixel((0, 0)) == (0, 0, 255)  # OpenCV's BGR became RGB
    assert capture.released is True


def test_a_stream_that_drops_is_opened_again_after_a_pause() -> None:
    captures = [FakeCapture(2), FakeCapture(2)]
    opened: list[FakeCapture] = []
    pauses: list[float] = []
    stop = {"flag": False}

    def open_capture() -> FakeCapture:
        capture = captures[len(opened)]
        opened.append(capture)
        return capture

    def sleep(seconds: float) -> None:
        pauses.append(seconds)
        stop["flag"] = len(pauses) >= 2

    source = CaptureSource(
        "cam-1", open_capture, stride=1, stopped=lambda: stop["flag"], sleep=sleep
    )
    assert len(list(source.frames())) == 4
    assert pauses == [RECONNECT_SECONDS, RECONNECT_SECONDS]
    assert all(c.released for c in opened)


def test_a_stream_stops_cleanly_when_asked_to() -> None:
    capture = FakeCapture(1000)
    stop = {"flag": False}
    source = CaptureSource("c", lambda: capture, stride=1, stopped=lambda: stop["flag"])
    taken = 0
    for _ in source.frames():
        taken += 1
        stop["flag"] = taken >= 3
    assert taken == 3
    assert capture.released is True


def test_each_event_carries_the_settings_version_the_camera_had(tmp_path: Path) -> None:
    gate, spool, _ = runner(
        tmp_path,
        FakeDetector(NEAR_TRUCK),
        settings_version=lambda camera: 4 if camera == "cam-1" else None,
    )
    gate.process(frame(0))
    gate.flush(at(5))
    event, _ = spool.load("evt-0")
    assert event.settings_version == 4


def test_the_newest_picture_of_a_camera_is_given_unless_it_has_gone_silent(
    tmp_path: Path,
) -> None:
    gate, _, clock = runner(tmp_path, FakeDetector(script=[[]]))
    assert gate.newest_jpeg("cam-1") is None
    gate.process(frame(0))
    jpeg = gate.newest_jpeg("cam-1")
    assert jpeg is not None
    assert jpeg[:2] == b"\xff\xd8"
    clock.now += SILENT_AFTER_SECONDS + 1
    assert gate.newest_jpeg("cam-1") is None
