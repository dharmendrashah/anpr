"""Opening a camera stream: the Jetson's hardware decoder first, the CPU only as a fallback.

A gate camera sends a high-resolution H.264 or H.265 stream. Decoding it on the CPU cannot keep
up on a Jetson, and a decoder that falls behind produces corrupted frames and dropped streams.
The hardware decoder (NVDEC, through GStreamer) is fast, and the pipeline below keeps only the
newest frame, so a slow analysis step never makes the stream back up. This mirrors the capture of
the gate software that already runs in production.
"""

from __future__ import annotations

import ctypes
import ctypes.util
import functools
import logging
import re
import shutil
import subprocess
from collections.abc import Callable
from typing import Any

from anpr_edge.sources import Capture

logger = logging.getLogger(__name__)

PROBE_TIMEOUT_SECONDS = 5.0
LATENCY_MS = 200
_CODECS = {
    "h264": "h264",
    "avc": "h264",
    "avc1": "h264",
    "hevc": "h265",
    "h265": "h265",
    "hev1": "h265",
    "hvc1": "h265",
}
_DEPAY_PARSE = {"h264": ("rtph264depay", "h264parse"), "h265": ("rtph265depay", "h265parse")}


def mask_url(url: str) -> str:
    """The camera address with its user name and password hidden, safe to log."""
    return re.sub(r"://[^@/]*@", "://***:***@", url or "")


def probe_codec(
    url: str,
    *,
    run: Callable[..., Any] = subprocess.run,
    which: Callable[[str], str | None] = shutil.which,
) -> str | None:
    """`h264`, `h265`, or None when it cannot be told (no ffprobe, an error, another codec)."""
    if which("ffprobe") is None:
        return None
    try:
        result = run(
            [
                "ffprobe",
                "-v",
                "error",
                "-rtsp_transport",
                "tcp",
                "-select_streams",
                "v:0",
                "-show_entries",
                "stream=codec_name",
                "-of",
                "default=noprint_wrappers=1:nokey=1",
                url,
            ],
            capture_output=True,
            text=True,
            timeout=PROBE_TIMEOUT_SECONDS,
            check=False,
        )
    except (subprocess.SubprocessError, OSError) as error:
        logger.warning("could not tell the codec of %s: %s", mask_url(url), error)
        return None
    codec = _CODECS.get((result.stdout or "").strip().lower())
    if codec is None:
        logger.warning("unknown codec for %s: using the CPU decoder", mask_url(url))
    return codec


def build_gst_pipeline(url: str, codec: str, latency_ms: int = LATENCY_MS) -> str:
    """Decode on NVDEC and hand over BGR frames, dropping every frame but the newest."""
    if codec not in _DEPAY_PARSE:
        raise ValueError(f"unsupported codec: {codec}")
    depay, parse = _DEPAY_PARSE[codec]
    return (
        f"rtspsrc location={url} latency={latency_ms} protocols=tcp "
        f"! {depay} ! {parse} config-interval=-1 "
        f"! nvv4l2decoder enable-max-performance=1 "
        f"! nvvidconv ! video/x-raw,format=BGRx "
        f"! videoconvert ! video/x-raw,format=BGR "
        f"! appsink drop=true max-buffers=1 sync=false"
    )


def gstreamer_available(cv2: Any) -> bool:
    """True when this OpenCV was built with GStreamer support."""
    for line in str(cv2.getBuildInformation()).splitlines():
        label, found, value = line.partition("GStreamer:")
        if found and not label.strip():
            return value.strip().upper().startswith("YES")
    return False


def open_stream(
    url: str,
    cv2: Any,
    *,
    probe: Callable[[str], str | None] = probe_codec,
) -> Capture:
    """The hardware-decoded stream if it opens, else the CPU-decoded one.

    The CPU-decoded capture is returned even when it did not open: reading it then fails, and the
    caller's reconnect loop tries again, which is what a gate camera that is off needs.
    """
    if url.lower().startswith("rtsp://") and gstreamer_available(cv2):
        codec = probe(url)
        if codec is not None:
            capture: Capture = cv2.VideoCapture(build_gst_pipeline(url, codec), cv2.CAP_GSTREAMER)
            if capture.isOpened():  # type: ignore[attr-defined]
                logger.info("opened %s on the hardware decoder (%s)", mask_url(url), codec)
                return capture
            capture.release()
            logger.warning("the hardware decoder did not open %s: using the CPU", mask_url(url))
    cpu: Capture = cv2.VideoCapture(url, cv2.CAP_FFMPEG)
    if cpu.isOpened():  # type: ignore[attr-defined]
        logger.warning("opened %s on the CPU decoder: slower, may lose frames", mask_url(url))
    return cpu


# --- FFmpeg writes a line to the console for every damaged frame, which buries the real log ---

_WARMUP_PATH = "/nonexistent/ffmpeg-warmup"
_AV_LOG_CALLBACK = ctypes.CFUNCTYPE(
    None, ctypes.c_void_p, ctypes.c_int, ctypes.c_char_p, ctypes.c_void_p
)


def _drop_message(avcl: Any, level: int, fmt: Any, args: Any) -> None:
    return None


# Module level so the callback is never garbage collected while FFmpeg still holds its address.
DROP_FFMPEG_MESSAGES = _AV_LOG_CALLBACK(_drop_message)


def silence_ffmpeg(
    cv2: Any,
    *,
    find: Callable[[str], str | None] = ctypes.util.find_library,
    load: Callable[[str], Any] = ctypes.CDLL,
) -> bool:
    """Stop FFmpeg printing its own messages. OpenCV 4.5 ignores the log-level setting and resets
    it on every open, so a callback that drops the messages is installed instead, after one
    throwaway open that runs OpenCV's own FFmpeg setup. Returns False when libavutil is missing."""
    names = [name for name in (find("avutil"), "libavutil.so.56") if name]
    cv2.VideoCapture(_WARMUP_PATH, cv2.CAP_FFMPEG).release()
    for name in names:
        try:
            load(name).av_log_set_callback(DROP_FFMPEG_MESSAGES)
        except (OSError, AttributeError):
            continue
        return True
    logger.warning("could not silence FFmpeg's console messages")
    return False


@functools.cache
def silence_ffmpeg_once() -> bool:
    import importlib

    return silence_ffmpeg(importlib.import_module("cv2"))
