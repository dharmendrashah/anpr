import struct
from collections.abc import Callable
from datetime import date, datetime, timedelta, timezone

import pytest
from anpr_core.video import (
    VideoFile,
    lay_out,
    mp4_duration,
    parse_name,
    pick,
    position_in,
    recordings_between,
)

UTC = timezone.utc
DAY = date(2026, 12, 9)
FOLDER = "gs://tmsvideo/recordings/sohar/wb01/172.19.22.2/2026-12-09/"


def at(hour: int, minute: int = 0, second: int = 0, day: int = 9) -> datetime:
    return datetime(2026, 12, day, hour, minute, second, tzinfo=UTC)


def box(kind: bytes, payload: bytes) -> bytes:
    return struct.pack(">I4s", 8 + len(payload), kind) + payload


def mvhd(timescale: int, length: int, version: int = 0) -> bytes:
    if version == 1:
        body = bytes([1, 0, 0, 0]) + bytes(16) + struct.pack(">IQ", timescale, length)
    else:
        body = bytes(4) + bytes(8) + struct.pack(">II", timescale, length)
    return box(b"mvhd", body + bytes(80))


def reader(data: bytes) -> Callable[[int, int], bytes]:
    return lambda first, last: data[first : last + 1]


# --- names ------------------------------------------------------------------------------------


def test_a_name_with_an_epoch_starts_at_that_utc_second() -> None:
    entry = parse_name("gs://b/f/172.19.22.16-1796840055-000.mp4", DAY)
    assert entry is not None
    assert entry.base == datetime.fromtimestamp(1796840055, tz=UTC)
    assert entry.part == 0


def test_a_time_of_day_name_is_read_as_india_time_inside_the_utc_day_folder() -> None:
    entry = parse_name(FOLDER + "172.19.22.2-233001.mp4", DAY)
    assert entry is not None
    assert entry.base == at(18, 0, 1)  # 23:30:01 at +5:30


def test_the_midnight_file_in_the_day_folder_starts_the_evening_before_it_ends() -> None:
    entry = parse_name(FOLDER + "172.19.22.2-000000.mp4", DAY)
    assert entry is not None
    assert entry.base == at(18, 30)  # 00:00 on the 10th at +5:30, uploaded 18:30 UTC on the 9th


@pytest.mark.parametrize(
    "name", ["notes.txt", "172.19.22.2-250000.mp4", "172.19.22.2-236100.mp4", "x.mp4", ""]
)
def test_names_that_are_not_recordings_are_ignored(name: str) -> None:
    assert parse_name(FOLDER + name, DAY) is None


# --- reading a file's length ------------------------------------------------------------------


def test_the_length_is_read_from_an_index_at_the_end_of_the_file() -> None:
    data = (
        box(b"ftyp", bytes(24))
        + box(b"free", b"")
        + box(b"mdat", bytes(500))
        + box(b"moov", mvhd(1000, 450_000))
    )
    assert mp4_duration(reader(data)) == 450.0


def test_a_64_bit_length_is_read() -> None:
    data = box(b"ftyp", bytes(8)) + box(b"moov", mvhd(90000, 90000 * 60, version=1))
    assert mp4_duration(reader(data)) == 60.0


def test_a_streamed_file_has_no_length_in_its_index() -> None:
    data = box(b"ftyp", bytes(8)) + box(b"moov", mvhd(1000, 0)) + box(b"moof", bytes(40))
    assert mp4_duration(reader(data)) is None


@pytest.mark.parametrize("data", [b"", b"\x00\x00\x00", bytes(40), box(b"ftyp", bytes(8))])
def test_a_file_that_is_not_a_readable_mp4_has_no_length(data: bytes) -> None:
    assert mp4_duration(reader(data)) is None


def test_a_zero_size_box_does_not_loop_forever() -> None:
    assert mp4_duration(reader(struct.pack(">I4s", 0, b"mdat") + bytes(100))) is None


# --- laying files out in time -----------------------------------------------------------------


def lengths(table: dict[str, float]) -> Callable[[str], float | None]:
    return lambda uri: table.get(uri.rsplit("/", 1)[-1])


def test_a_part_starts_where_the_part_before_it_ended() -> None:
    first = parse_name(FOLDER + "172.19.22.16-1796839356-000.mp4", DAY)
    second = parse_name(FOLDER + "172.19.22.16-1796839356-001.mp4", DAY)
    assert first is not None
    assert second is not None
    files = lay_out(
        [second, first],
        lengths({"172.19.22.16-1796839356-000.mp4": 599, "172.19.22.16-1796839356-001.mp4": 94}),
    )
    assert [f.uri.rsplit("-", 1)[-1] for f in files] == ["000.mp4", "001.mp4"]
    assert files[1].start == files[0].end
    assert files[1].end - files[1].start == timedelta(seconds=94)


def test_a_file_without_a_length_ends_at_the_next_start_or_ten_minutes() -> None:
    entries = [
        parse_name(FOLDER + f"172.19.22.2-{n}.mp4", DAY) for n in ("233001", "234000", "235500")
    ]
    files = lay_out([e for e in entries if e], lengths({}))
    assert files[0].end == files[1].start  # next file starts 9 minutes 59 seconds later
    assert files[1].end - files[1].start == timedelta(minutes=10)  # 15 minutes to the next
    assert files[2].end - files[2].start == timedelta(minutes=10)


# --- choosing what to play --------------------------------------------------------------------


def span(start: datetime, minutes: int) -> VideoFile:
    return VideoFile("gs://b/" + start.isoformat(), start, start + timedelta(minutes=minutes))


def test_the_file_holding_the_moment_is_played_from_the_lead_in_and_the_next_ones_follow() -> None:
    files = [span(at(10), 10), span(at(10, 10), 10), span(at(10, 20), 10), span(at(10, 30), 10)]
    chosen = pick(files, at(10, 15), timedelta(seconds=10), 3)
    assert chosen == files[1:4]


def test_the_lead_in_may_reach_back_into_the_file_before() -> None:
    files = [span(at(10), 10), span(at(10, 10), 10)]
    chosen = pick(files, at(10, 10, 4), timedelta(seconds=10), 3)
    assert chosen == files


def test_nothing_is_played_when_nothing_was_recording() -> None:
    files = [span(at(10), 10), span(at(10, 30), 10)]
    assert pick(files, at(10, 20), timedelta(seconds=10), 3) == []
    assert pick([], at(10, 20), timedelta(seconds=10), 3) == []
    assert pick(files, at(10, 10), timedelta(seconds=10), 3) == []  # an end is not covered


def test_recordings_between_lists_each_day_and_skips_files_far_outside_the_window() -> None:
    folder = "gs://tmsvideo/recordings/sohar/wb01/172.19.22.2/"
    names = {
        f"{folder}2026-12-09/172.19.22.2-{int(at(10).timestamp())}-000.mp4",
        f"{folder}2026-12-09/172.19.22.2-{int(at(3).timestamp())}-000.mp4",  # hours before
        f"{folder}2026-12-09/notes.txt",
    }
    asked: list[str] = []

    def listing(prefix: str) -> list[str]:
        asked.append(prefix)
        return sorted(n for n in names if n.startswith(prefix))

    files = recordings_between(listing, lambda _uri: 600.0, folder, at(10, 5), at(10, 8))
    assert asked == [f"{folder}2026-12-09/"]
    assert [f.start for f in files] == [at(10)]
    held = position_in(files, at(10, 5))
    assert held is not None
    assert held[1] == 300.0
    assert position_in(files, at(10, 10)) is None
