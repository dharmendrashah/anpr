"""Which recorded video file covers a moment, from the names and lengths of the files.

The recorders write about ten minute files into one folder per camera and day. Two naming styles
exist side by side: `<ip>-<epoch seconds>-<part>.mp4` (the epoch is the start of a session, UTC,
and a long session is cut into parts) and `<ip>-<HHMMSS>.mp4` (a time of day on the recorder's
clock, inside a folder named for the UTC date). This module reads both. It does no I/O.
"""

from __future__ import annotations

import re
import struct
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone

# The recorders that name files by time of day are set to India time, not Oman time. Found by
# comparing names with upload times: 23:30:01 in a name was uploaded at 18:11 UTC.
CLOCK_NAME_OFFSET = timedelta(hours=5, minutes=30)
FALLBACK_LENGTH = timedelta(minutes=10)  # a file whose own length cannot be read
MAX_BOXES = 64  # top-level mp4 boxes read while looking for the index
MAX_INDEX_BYTES = 16 * 1024 * 1024

_EPOCH_NAME = re.compile(r"^[\d.]+-(?P<epoch>\d{9,11})-(?P<part>\d+)\.mp4$")
_CLOCK_NAME = re.compile(r"^[\d.]+-(?P<h>\d{2})(?P<m>\d{2})(?P<s>\d{2})\.mp4$")


@dataclass(frozen=True)
class VideoFile:
    uri: str
    start: datetime  # UTC
    end: datetime  # UTC


@dataclass(frozen=True)
class NamedFile:
    uri: str
    base: datetime  # the start the name gives; later parts of a session start after this
    part: int
    epoch_style: bool


def parse_name(uri: str, folder_day: date) -> NamedFile | None:
    """The start a file's name gives, or None for a name that is not a recording."""
    name = uri.rsplit("/", 1)[-1]
    match = _EPOCH_NAME.match(name)
    if match:
        base = datetime.fromtimestamp(int(match["epoch"]), tz=timezone.utc)
        return NamedFile(uri, base, int(match["part"]), epoch_style=True)
    match = _CLOCK_NAME.match(name)
    if match:
        seconds = int(match["h"]) * 3600 + int(match["m"]) * 60 + int(match["s"])
        if seconds >= 24 * 3600 or int(match["m"]) > 59 or int(match["s"]) > 59:
            return None
        # The folder is the UTC date. A time of day before the offset belongs to the next local
        # day: 00:00:00 India time is 18:30 UTC the evening before.
        at = datetime.combine(folder_day, time(0), tzinfo=timezone.utc)
        base = at + timedelta(seconds=seconds) - CLOCK_NAME_OFFSET
        if base.date() < folder_day:
            base += timedelta(days=1)
        return NamedFile(uri, base, 0, epoch_style=False)
    return None


def mp4_duration(read: Callable[[int, int], bytes]) -> float | None:
    """Length in seconds from the file's index, or None if it has none (a streamed file).

    `read(first, last)` returns the bytes from first to last inclusive, or fewer at the end.
    Only box headers and the index are read, never the picture data.
    """
    position = 0
    for _ in range(MAX_BOXES):
        head = read(position, position + 15)
        if len(head) < 8:
            return None
        size, kind = struct.unpack(">I4s", head[:8])
        header = 8
        if size == 1:
            if len(head) < 16:
                return None
            size, header = struct.unpack(">Q", head[8:16])[0], 16
        if size < header:
            return None
        if kind == b"moov":
            if size > MAX_INDEX_BYTES:
                return None
            return _movie_length(read(position, position + size - 1))
        position += size
    return None


def _movie_length(index: bytes) -> float | None:
    at = index.find(b"mvhd")
    if at < 0:
        return None
    body = index[at + 4 :]
    try:
        if body[0] == 1:
            timescale, length = struct.unpack(">IQ", body[20:32])
        else:
            timescale, length = struct.unpack(">II", body[12:20])
    except (struct.error, IndexError):
        return None
    return length / timescale if timescale and length else None


def lay_out(
    entries: Iterable[NamedFile], length_of: Callable[[str], float | None]
) -> list[VideoFile]:
    """Start and end of each file, in time order.

    A part of a session starts where the part before it ended. A file with no readable length
    ends at the next file's start, or ten minutes after its own, whichever comes first.
    """
    ordered = sorted(entries, key=lambda e: (e.base, e.part))
    files: list[VideoFile] = []
    previous: NamedFile | None = None
    for index, entry in enumerate(ordered):
        start = entry.base
        if previous is not None and previous.epoch_style and previous.base == entry.base:
            start = files[-1].end
        seconds = length_of(entry.uri)
        end = start + (timedelta(seconds=seconds) if seconds else FALLBACK_LENGTH)
        if not seconds and index + 1 < len(ordered):
            end = min(end, ordered[index + 1].base)
        files.append(VideoFile(entry.uri, start, max(end, start)))
        previous = entry
    return files


def pick(files: list[VideoFile], moment: datetime, lead: timedelta, count: int) -> list[VideoFile]:
    """The file that holds `moment`, then the ones after it, up to `count`.

    Empty when nothing was recording at that moment. Playback starts `lead` before the moment, in
    the file that holds that earlier time if there is one.
    """
    holding = [f for f in files if f.start <= moment < f.end]
    if not holding:
        return []
    earlier = [f for f in files if f.start <= moment - lead < f.end]
    first = (earlier or holding)[0]
    return [f for f in files if f.start >= first.start][:count]


def recordings_between(
    list_uris: Callable[[str], list[str]],
    length_of: Callable[[str], float | None],
    folder: str,
    start: datetime,
    end: datetime,
) -> list[VideoFile]:
    """Every recording in `folder` (a URI ending in `/`) that may overlap `start` to `end`.

    Day folders follow the UTC date. Files whose name puts them well outside the window are left
    out, so only the lengths that are needed are read.
    """
    near: list[NamedFile] = []
    margin = FALLBACK_LENGTH * 2
    for offset in range((end.date() - start.date()).days + 1):
        day = start.date() + timedelta(days=offset)
        for uri in list_uris(f"{folder}{day:%Y-%m-%d}/"):
            named = parse_name(uri, day)
            if named is not None and start - margin <= named.base <= end:
                near.append(named)
    return lay_out(near, length_of)


def position_in(files: list[VideoFile], moment: datetime) -> tuple[VideoFile, float] | None:
    """The file holding `moment` and the seconds into it, or None if nothing was recording."""
    for file in files:
        if file.start <= moment < file.end:
            return file, (moment - file.start).total_seconds()
    return None
