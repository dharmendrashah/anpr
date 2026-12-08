"""Where frames come from: a camera stream, a video file, or a folder of pictures."""

from __future__ import annotations

import logging
import re
import time
from collections.abc import Callable, Iterator
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Protocol

from PIL import Image

from anpr_edge.types import Frame

logger = logging.getLogger(__name__)

PICTURE_SUFFIXES = {".jpg", ".jpeg", ".png"}
_NAME_TIME = re.compile(
    r"^(\d{8})_(\d{6})_(\d{6})"
)  # YYYYMMDD_HHMMSS_micro, as the old device names files
RECONNECT_SECONDS = 5.0


class FrameSource(Protocol):
    camera_id: str

    def frames(self) -> Iterator[Frame]: ...


class Capture(Protocol):
    """The part of OpenCV's `VideoCapture` this uses. `read` gives (ok, BGR array)."""

    def read(self) -> tuple[bool, Any]: ...

    def release(self) -> None: ...


def _time_from_name(path: Path) -> datetime:
    match = _NAME_TIME.match(path.name)
    if match:
        day, clock, micro = match.groups()
        return datetime.strptime(f"{day}{clock}{micro}", "%Y%m%d%H%M%S%f").replace(
            tzinfo=timezone.utc
        )
    return datetime.fromtimestamp(path.stat().st_mtime, tz=timezone.utc)


class DirectorySource:
    """A folder of pictures in time order: for the bench and for replaying recorded frames."""

    def __init__(self, camera_id: str, folder: Path, stride: int = 1) -> None:
        self.camera_id = camera_id
        self._folder = folder
        self._stride = stride

    def frames(self) -> Iterator[Frame]:
        files = sorted(
            (p for p in self._folder.iterdir() if p.suffix.lower() in PICTURE_SUFFIXES),
            key=lambda p: (_time_from_name(p), p.name),
        )
        for index, path in enumerate(files):
            if index % self._stride:
                continue
            try:
                with Image.open(path) as opened:
                    image = opened.convert("RGB")
            except OSError as error:
                logger.warning("skipping %s: %s", path, error)
                continue
            yield Frame(self.camera_id, image, _time_from_name(path))


class CaptureSource:
    """A camera stream or video file read through OpenCV, one frame in `stride`.

    A stream that drops is opened again after a pause, for ever: a gate camera is expected to come
    back. A video file (`reconnect=False`) ends when it ends.
    """

    def __init__(
        self,
        camera_id: str,
        open_capture: Callable[[], Capture],
        *,
        stride: int = 5,
        reconnect: bool = True,
        stopped: Callable[[], bool] = lambda: False,
        sleep: Callable[[float], None] = time.sleep,
        now: Callable[[], datetime] = lambda: datetime.now(timezone.utc),
    ) -> None:
        self.camera_id = camera_id
        self._open = open_capture
        self._stride = stride
        self._reconnect = reconnect
        self._stopped = stopped
        self._sleep = sleep
        self._now = now

    def frames(self) -> Iterator[Frame]:
        while not self._stopped():
            capture = self._open()
            count = 0
            try:
                while not self._stopped():
                    ok, array = capture.read()
                    if not ok:
                        break
                    count += 1
                    if count % self._stride:
                        continue
                    yield Frame(self.camera_id, Image.fromarray(array[:, :, ::-1]), self._now())
            finally:
                capture.release()
            if not self._reconnect:
                return
            logger.warning("camera %s stopped sending frames; reconnecting", self.camera_id)
            self._sleep(RECONNECT_SECONDS)
