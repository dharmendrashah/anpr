"""Watch the recorded video around a moment, so a person can judge a capture.

The hub never copies or converts video. It finds the files in the recordings bucket that cover the
moment, reads each one's length, and hands the browser short-lived links. The browser plays them
straight from the bucket and jumps into the middle of a file without downloading all of it. The
bucket is only read here.
"""

from __future__ import annotations

import logging
import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone

from anpr_core.edge import parse_time
from anpr_core.ports import EdgeDeviceRepository, ObjectStore, RangeReader, UrlSigner
from anpr_core.video import NamedFile, VideoFile, lay_out, mp4_duration, parse_name, pick
from anpr_hub.http import HttpError, Request, Response
from pydantic import BaseModel

logger = logging.getLogger(__name__)

_Route = tuple[str, re.Pattern[str], Callable[..., Response], str]

LEAD = timedelta(seconds=10)  # playback starts this long before the moment
FILES = 3  # the file holding the moment and the ones after it
SEARCH = timedelta(minutes=35)  # files that start this far from the moment are measured
MAX_NUDGE = 3600


class VideoFileView(BaseModel):
    url: str
    start: str  # UTC
    end: str  # UTC


class VideoPlan(BaseModel):
    found: bool
    reason: str | None  # why nothing can be played, in words for the person watching
    moment: str  # the time asked for, after the nudge
    nudge_seconds: int
    seek_seconds: float  # where in the first file to start
    files: list[VideoFileView]


@dataclass
class VideoService:
    devices: EdgeDeviceRepository
    store: ObjectStore
    ranges: RangeReader
    signer: UrlSigner
    root: str  # for example gs://tmsvideo/recordings/sohar
    _lengths: dict[str, float | None] = field(default_factory=dict)

    def routes(self) -> list[_Route]:
        return [("GET", re.compile(r"/api/edge/video"), self._plan, "admin")]

    def _plan(self, request: Request) -> Response:
        device = self.devices.get(request.query.get("device", ""))
        if device is None:
            raise HttpError(404, "unknown gate")
        camera = request.query.get("camera", "")
        source = device.video.get(camera)
        if source is None:
            return self._none(
                "No video folder is set for this camera. Set it in the gate's Settings.",
                request.query,
                0,
            )
        nudge = _whole(request.query.get("nudge"), source.nudge_seconds)
        moment = self._moment(request.query.get("at")) + timedelta(seconds=nudge)
        try:
            files = self._files(self._folder(source.folder), moment)
        except Exception as error:  # the bucket's answer is shown, not a bare 500
            if getattr(error, "code", None) != 403:
                raise
            logger.warning("the recordings bucket refused the hub: %s", error)
            return self._none(
                "The hub is not allowed to read the recordings bucket yet. "
                "Someone has to grant it read access.",
                request.query,
                nudge,
            )
        chosen = pick(files, moment, LEAD, FILES)
        if not chosen:
            return self._none(
                "The bucket has no video for this moment. It may not be uploaded yet, or the "
                "camera was not recording.",
                request.query,
                nudge,
            )
        seek = max(0.0, (moment - LEAD - chosen[0].start).total_seconds())
        plan = VideoPlan(
            found=True,
            reason=None,
            moment=_iso(moment),
            nudge_seconds=nudge,
            seek_seconds=seek,
            files=[
                VideoFileView(url=self.signer.sign(f.uri), start=_iso(f.start), end=_iso(f.end))
                for f in chosen
            ],
        )
        return Response(200, plan.model_dump(mode="json"))

    def _folder(self, folder: str) -> str:
        """A folder pasted with the bucket's own start (recordings/sohar/...) is read as given."""
        start = self.root.split("/", 3)[-1] + "/"
        return folder.removeprefix(start)

    def _none(self, reason: str, query: Mapping[str, str], nudge: int) -> Response:
        moment = self._moment(query.get("at"))
        plan = VideoPlan(
            found=False,
            reason=reason,
            moment=_iso(moment),
            nudge_seconds=nudge,
            seek_seconds=0,
            files=[],
        )
        return Response(200, plan.model_dump(mode="json"))

    @staticmethod
    def _moment(raw: str | None) -> datetime:
        if raw is None:
            raise HttpError(422, "give the time to watch as at=")
        try:
            return parse_time(raw)
        except ValueError as error:
            raise HttpError(422, "at must be a time like 2026-12-09T10:15:00Z") from error

    def _files(self, folder: str, moment: datetime) -> list[VideoFile]:
        """Every recording near the moment, with its start and end. Day folders follow UTC."""
        first, last = (moment - LEAD - SEARCH).date(), (moment + SEARCH).date()
        near: list[NamedFile] = []
        for offset in range((last - first).days + 1):
            day = first + timedelta(days=offset)
            for uri in self.store.list_uris(f"{self.root}/{folder}/{day:%Y-%m-%d}/"):
                named = parse_name(uri, day)
                if named is not None and abs(named.base - moment) <= SEARCH:
                    near.append(named)
        return lay_out(near, self._length)

    def _length(self, uri: str) -> float | None:
        if uri not in self._lengths:
            try:
                self._lengths[uri] = mp4_duration(lambda a, b: self.ranges.read_range(uri, a, b))
            except FileNotFoundError:
                return None
        return self._lengths[uri]


def _whole(raw: str | None, default: int) -> int:
    if raw is None:
        return default
    try:
        value = int(raw)
    except ValueError as error:
        raise HttpError(422, "nudge must be a whole number of seconds") from error
    if abs(value) > MAX_NUDGE:
        raise HttpError(422, f"nudge must be within {MAX_NUDGE} seconds")
    return value


def _iso(moment: datetime) -> str:
    return moment.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
