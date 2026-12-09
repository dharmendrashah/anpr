import logging
import subprocess
from typing import Any

import pytest
from anpr_edge.capture import (
    DROP_FFMPEG_MESSAGES,
    build_gst_pipeline,
    gstreamer_available,
    mask_url,
    open_stream,
    probe_codec,
    silence_ffmpeg,
)

URL = "rtsp://admin:s3cret@10.0.0.5:554/stream1"


class FakeCapture:
    def __init__(self, target: str, api: int, opens: bool) -> None:
        self.target, self.api, self.opens, self.released = target, api, opens, False

    def isOpened(self) -> bool:
        return self.opens

    def read(self) -> tuple[bool, Any]:
        return False, None

    def release(self) -> None:
        self.released = True


class FakeCv2:
    CAP_GSTREAMER = 1800
    CAP_FFMPEG = 1900

    def __init__(self, gstreamer: bool = True, gst_opens: bool = True, ffmpeg_opens: bool = True):
        self.gstreamer, self.gst_opens, self.ffmpeg_opens = gstreamer, gst_opens, ffmpeg_opens
        self.captures: list[FakeCapture] = []

    def getBuildInformation(self) -> str:
        answer = "YES (1.20)" if self.gstreamer else "NO"
        return f"  Video I/O:\n    GStreamer:                   {answer}\n"

    def VideoCapture(self, target: str, api: int) -> FakeCapture:
        opens = self.gst_opens if api == self.CAP_GSTREAMER else self.ffmpeg_opens
        made = FakeCapture(target, api, opens)
        self.captures.append(made)
        return made


# --- pure helpers -----------------------------------------------------------------------------


def test_the_camera_password_never_reaches_the_log() -> None:
    assert mask_url(URL) == "rtsp://***:***@10.0.0.5:554/stream1"
    assert mask_url("rtsp://10.0.0.5/stream") == "rtsp://10.0.0.5/stream"
    assert mask_url("") == ""
    assert "s3cret" not in mask_url(f"{URL}?token=abc")


def test_the_hardware_pipeline_keeps_only_the_newest_frame() -> None:
    pipeline = build_gst_pipeline(URL, "h265")
    assert f"location={URL}" in pipeline
    assert "protocols=tcp" in pipeline
    assert "rtph265depay ! h265parse" in pipeline
    assert "nvv4l2decoder" in pipeline
    assert "appsink drop=true max-buffers=1 sync=false" in pipeline
    assert "rtph264depay ! h264parse" in build_gst_pipeline(URL, "h264")
    with pytest.raises(ValueError, match="unsupported codec"):
        build_gst_pipeline(URL, "mjpeg")


@pytest.mark.parametrize(
    ("said", "codec"),
    [
        ("hevc\n", "h265"),
        ("H265", "h265"),
        ("h264", "h264"),
        ("avc1", "h264"),
        ("mjpeg", None),
        ("", None),
    ],
)
def test_the_codec_is_read_from_ffprobe(said: str, codec: str | None) -> None:
    def run(*args: Any, **kwargs: Any) -> Any:
        assert args[0][0] == "ffprobe"
        assert kwargs["timeout"] > 0
        return subprocess.CompletedProcess(args[0], 0, stdout=said)

    assert probe_codec(URL, run=run, which=lambda name: "/usr/bin/ffprobe") == codec


def test_a_missing_or_failing_ffprobe_means_unknown_not_a_crash(
    caplog: pytest.LogCaptureFixture,
) -> None:
    def broken(*args: Any, **kwargs: Any) -> Any:
        raise subprocess.TimeoutExpired("ffprobe", 5)

    assert probe_codec(URL, run=broken, which=lambda name: "/usr/bin/ffprobe") is None
    assert probe_codec(URL, which=lambda name: None) is None
    assert "s3cret" not in caplog.text


@pytest.mark.parametrize(
    ("info", "expected"),
    [
        ("    GStreamer:   YES (1.20.3)", True),
        ("    GStreamer:   NO", False),
        ("nothing here", False),
    ],
)
def test_gstreamer_support_is_read_from_the_opencv_build(info: str, expected: bool) -> None:
    class Cv2:
        def getBuildInformation(self) -> str:
            return info

    assert gstreamer_available(Cv2()) is expected


# --- choosing the decoder ---------------------------------------------------------------------


def test_the_hardware_decoder_is_used_when_it_is_there_and_opens(
    caplog: pytest.LogCaptureFixture,
) -> None:
    cv2 = FakeCv2()
    with caplog.at_level(logging.INFO):
        capture = open_stream(URL, cv2, probe=lambda url: "h265")
    assert isinstance(capture, FakeCapture)
    assert capture.api == cv2.CAP_GSTREAMER
    assert "nvv4l2decoder" in capture.target
    assert "hardware decoder" in caplog.text
    assert "s3cret" not in caplog.text


@pytest.mark.parametrize(
    "cv2",
    [FakeCv2(gstreamer=False), FakeCv2(gst_opens=False)],
    ids=["no GStreamer in OpenCV", "the pipeline does not open"],
)
def test_otherwise_the_cpu_decoder_is_used_and_the_user_is_told(
    cv2: FakeCv2, caplog: pytest.LogCaptureFixture
) -> None:
    with caplog.at_level(logging.INFO):
        capture = open_stream(URL, cv2, probe=lambda url: "h265")
    assert isinstance(capture, FakeCapture)
    assert (capture.api, capture.target) == (cv2.CAP_FFMPEG, URL)
    assert "CPU decoder" in caplog.text
    assert "s3cret" not in caplog.text
    failed = [c for c in cv2.captures if c.api == cv2.CAP_GSTREAMER]
    assert all(c.released for c in failed)  # a pipeline that did not open is not leaked


def test_an_unknown_codec_goes_straight_to_the_cpu_decoder() -> None:
    cv2 = FakeCv2()
    capture = open_stream(URL, cv2, probe=lambda url: None)
    assert isinstance(capture, FakeCapture)
    assert capture.api == cv2.CAP_FFMPEG
    assert [c.api for c in cv2.captures] == [cv2.CAP_FFMPEG]


def test_a_video_file_never_uses_the_rtsp_pipeline() -> None:
    cv2 = FakeCv2()
    capture = open_stream("/data/clip.mp4", cv2, probe=lambda url: pytest.fail("probed a file"))
    assert isinstance(capture, FakeCapture)
    assert (capture.api, capture.target) == (cv2.CAP_FFMPEG, "/data/clip.mp4")


def test_a_camera_that_is_off_still_gives_a_capture_so_the_reconnect_loop_can_retry() -> None:
    cv2 = FakeCv2(gstreamer=False, ffmpeg_opens=False)
    capture = open_stream(URL, cv2, probe=lambda url: "h265")
    assert capture.read() == (False, None)


# --- silencing FFmpeg -------------------------------------------------------------------------


def test_ffmpeg_is_silenced_after_the_throwaway_open() -> None:
    cv2, installed = FakeCv2(), []

    class Lib:
        def av_log_set_callback(self, callback: Any) -> None:
            installed.append(callback)

    assert silence_ffmpeg(cv2, find=lambda name: "libavutil.so.56", load=lambda name: Lib()) is True
    assert installed == [DROP_FFMPEG_MESSAGES]
    assert cv2.captures[0].released  # the warm-up open is closed at once


def test_silencing_reports_failure_when_libavutil_cannot_be_used(
    caplog: pytest.LogCaptureFixture,
) -> None:
    def load(name: str) -> Any:
        raise OSError("no such library")

    assert silence_ffmpeg(FakeCv2(), find=lambda name: None, load=load) is False
    assert "could not silence" in caplog.text
