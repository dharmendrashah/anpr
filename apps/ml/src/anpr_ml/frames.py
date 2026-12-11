"""Take still pictures from a gate's recorded video, to show people what nobody chose to save."""

from __future__ import annotations

import logging
import subprocess
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Protocol

from anpr_core.frame_sampling import RAW_FOLDER, raw_frame_uri
from anpr_core.ports import ObjectStore, RangeReader
from anpr_core.video import mp4_duration, position_in, recordings_between

logger = logging.getLogger(__name__)

FFMPEG_TIMEOUT_SECONDS = 120


class FrameGrabber(Protocol):
    def grab(self, uri: str, seconds: float) -> bytes:
        """One JPEG from the video at `uri`, `seconds` in. Raises FrameError when there is none."""
        ...


class FrameError(RuntimeError):
    pass


@dataclass(frozen=True)
class SampleReport:
    added: int
    existing: int
    no_video: int
    failed: int


class FfmpegGrabber:
    """Reads one picture over HTTPS, so only the bytes around that moment are fetched."""

    def __init__(
        self,
        token: Callable[[], str],
        run: Callable[..., subprocess.CompletedProcess[bytes]] = subprocess.run,
    ) -> None:
        self._token = token
        self._run = run

    def grab(self, uri: str, seconds: float) -> bytes:
        bucket, _, path = uri.removeprefix("gs://").partition("/")
        command = [
            "ffmpeg",
            "-v",
            "error",
            "-headers",
            f"Authorization: Bearer {self._token()}\r\n",
            "-ss",
            f"{seconds:.1f}",
            "-i",
            f"https://storage.googleapis.com/{bucket}/{path}",
            "-frames:v",
            "1",
            "-f",
            "image2pipe",
            "-vcodec",
            "mjpeg",
            "-",
        ]
        try:
            done = self._run(command, capture_output=True, timeout=FFMPEG_TIMEOUT_SECONDS)
        except subprocess.TimeoutExpired as error:
            raise FrameError("ffmpeg took too long") from error
        if done.returncode != 0 or not done.stdout:
            # The command holds the token, so only ffmpeg's own words are kept.
            raise FrameError(done.stderr.decode("utf-8", "replace")[:200] or "no picture")
        return bytes(done.stdout)


def sample_frames(
    store: ObjectStore,
    ranges: RangeReader,
    grabber: FrameGrabber,
    *,
    recordings: str,
    destination: str,
    device: str,
    moments: Sequence[datetime],
    recorder_shift: timedelta = timedelta(0),
) -> SampleReport:
    """Save a picture of each moment under `destination`. Safe to run again.

    The pictures are named for the real moment; `recorder_shift` is added to find it in the video.
    """
    if not moments:
        return SampleReport(0, 0, 0, 0)
    lengths: dict[str, float | None] = {}

    def length_of(uri: str) -> float | None:
        if uri not in lengths:
            try:
                lengths[uri] = mp4_duration(lambda a, b: ranges.read_range(uri, a, b))
            except FileNotFoundError:
                lengths[uri] = None
        return lengths[uri]

    files = recordings_between(
        store.list_uris,
        length_of,
        recordings.rstrip("/") + "/",
        min(moments) + recorder_shift,
        max(moments) + recorder_shift,
    )
    have = set(store.list_uris(f"{destination.rstrip('/')}/{RAW_FOLDER}/{device}/"))
    added = existing = no_video = failed = 0
    for moment in moments:
        target = raw_frame_uri(destination, device, moment)
        if target in have:
            existing += 1
            continue
        found = position_in(files, moment + recorder_shift)
        if found is None:
            no_video += 1
            continue
        file, seconds = found
        try:
            store.write_bytes(target, grabber.grab(file.uri, seconds))
        except FrameError as error:
            logger.warning("no picture at %s: %s", moment.isoformat(), error)
            failed += 1
            continue
        added += 1
    return SampleReport(added=added, existing=existing, no_video=no_video, failed=failed)
