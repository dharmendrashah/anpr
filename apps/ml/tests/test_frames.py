import subprocess
from datetime import datetime, timedelta, timezone

import pytest
from anpr_core.fakes import MemoryObjectStore
from anpr_core.frame_sampling import raw_frame_uri
from anpr_ml.frames import FfmpegGrabber, FrameError, SampleReport, sample_frames

UTC = timezone.utc
RECORDINGS = "gs://tmsvideo/recordings/sohar/wb01/172.19.22.2"
START = datetime(2026, 12, 9, 10, 0, tzinfo=UTC)
VIDEO = f"{RECORDINGS}/2026-12-09/172.19.22.2-{int(START.timestamp())}-000.mp4"
DEST = "gs://anpr-hub"


class FakeGrabber:
    def __init__(self, fail_at: float | None = None) -> None:
        self.asked: list[tuple[str, float]] = []
        self.fail_at = fail_at

    def grab(self, uri: str, seconds: float) -> bytes:
        self.asked.append((uri, seconds))
        if seconds == self.fail_at:
            raise FrameError("broken frame")
        return b"jpeg"


def world() -> MemoryObjectStore:
    # No readable index, so the recording is taken to end ten minutes after its start.
    return MemoryObjectStore({VIDEO: b"not an mp4 index"})


def run(store: MemoryObjectStore, grabber: FakeGrabber, *moments: datetime) -> SampleReport:
    return sample_frames(
        store,
        store,
        grabber,
        recordings=RECORDINGS,
        destination=DEST,
        device="gate-wb1-left",
        moments=moments,
    )


def test_each_moment_becomes_a_picture_seconds_into_the_right_file() -> None:
    store, grabber = world(), FakeGrabber()
    moment = START + timedelta(seconds=90)
    report = run(store, grabber, moment)
    assert (report.added, report.no_video) == (1, 0)
    assert grabber.asked == [(VIDEO, 90.0)]
    assert store.files[raw_frame_uri(DEST, "gate-wb1-left", moment)] == b"jpeg"


def test_a_recorder_clock_that_is_off_moves_the_search_but_not_the_name() -> None:
    store, grabber = world(), FakeGrabber()
    moment = START - timedelta(seconds=5)  # before the file starts, unless the shift is applied
    report = sample_frames(
        store,
        store,
        grabber,
        recordings=RECORDINGS,
        destination=DEST,
        device="gate-wb1-left",
        moments=[moment],
        recorder_shift=timedelta(seconds=65),
    )
    assert report.added == 1
    assert grabber.asked == [(VIDEO, 60.0)]
    assert raw_frame_uri(DEST, "gate-wb1-left", moment) in store.files


def test_a_moment_with_no_recording_is_counted_and_not_asked_for() -> None:
    grabber = FakeGrabber()
    report = run(world(), grabber, START + timedelta(hours=2))
    assert (report.added, report.no_video) == (0, 1)
    assert grabber.asked == []


def test_running_again_adds_nothing_and_does_not_ask_the_video_again() -> None:
    store, grabber = world(), FakeGrabber()
    moment = START + timedelta(seconds=30)
    run(store, grabber, moment)
    again = FakeGrabber()
    report = run(store, again, moment)
    assert (report.added, report.existing) == (0, 1)
    assert again.asked == []


def test_one_broken_frame_does_not_stop_the_others() -> None:
    store = world()
    report = run(
        store,
        FakeGrabber(fail_at=60.0),
        START + timedelta(seconds=60),
        START + timedelta(seconds=61),
    )
    assert (report.added, report.failed) == (1, 1)


def test_no_moments_does_nothing() -> None:
    assert run(world(), FakeGrabber()).added == 0


def test_the_grabber_reads_one_picture_over_https_and_never_leaks_the_token() -> None:
    seen: list[list[str]] = []

    def fake_run(command: list[str], **_kw: object) -> subprocess.CompletedProcess[bytes]:
        seen.append(command)
        return subprocess.CompletedProcess(command, 1, b"", b"Server returned 403")

    grabber = FfmpegGrabber(lambda: "secret-token", fake_run)
    with pytest.raises(FrameError, match="403") as error:
        grabber.grab("gs://tmsvideo/recordings/a.mp4", 12.34)
    assert "secret-token" not in str(error.value)
    command = seen[0]
    assert "https://storage.googleapis.com/tmsvideo/recordings/a.mp4" in command
    assert command[command.index("-ss") + 1] == "12.3"


def test_the_grabber_returns_the_picture_bytes() -> None:
    def fake_run(command: list[str], **_kw: object) -> subprocess.CompletedProcess[bytes]:
        return subprocess.CompletedProcess(command, 0, b"\xff\xd8jpeg", b"")

    assert FfmpegGrabber(lambda: "t", fake_run).grab("gs://b/p.mp4", 1) == b"\xff\xd8jpeg"


def test_a_slow_ffmpeg_is_reported_not_hung() -> None:
    def fake_run(command: list[str], **_kw: object) -> subprocess.CompletedProcess[bytes]:
        raise subprocess.TimeoutExpired(command, 1)

    with pytest.raises(FrameError, match="too long"):
        FfmpegGrabber(lambda: "t", fake_run).grab("gs://b/p.mp4", 1)
