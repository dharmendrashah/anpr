"""Keep the exam out of training: an exam image, its truck and its plate never train or validate.

An image is part of the exam when `ImageRecord.exam` is set. Anything that would let a model see
the same truck is held back too: the other images of its group (one truck on one day) and the
other images of a plate number that was typed or backend-confirmed for an exam image, and any
image taken at the same gate within ten minutes of an exam image (the same truck, seen again).
"""

from __future__ import annotations

import re
from collections.abc import Callable, Iterable, Sequence
from datetime import datetime, timedelta, timezone

from anpr_core.edge import parse_time
from anpr_core.oman import OMAN
from anpr_core.records import ImageRecord

_LEADING_DIGITS = re.compile(r"[0-9]+")
SAME_TRUCK_WINDOW = timedelta(minutes=10)
_EDGE_FOLDER = "/images/edge/"  # the edge names its pictures in UTC; device imports use local time


def plate_digits_of(record: ImageRecord) -> str | None:
    """The plate's digits as a person typed them, else as the backend confirmed them."""
    text = record.plate_text or ""
    match = _LEADING_DIGITS.match(text)
    return match.group(0) if match else record.backend_digits


def _gate(record: ImageRecord) -> str:
    """The gate label, the same for an edge picture (`gate-wb1-left`) and an import (`wb1-left`)."""
    return record.device.removeprefix("gate-")


def taken_at(record: ImageRecord) -> datetime | None:
    """When the picture was taken: the stored capture time, else the time in its file name."""
    if record.captured_at:
        return parse_time(record.captured_at)
    tokens = record.uri.rsplit("/", 1)[-1].rsplit(".", 1)[0].split("_")
    if len(tokens) < 3 or not (tokens[0].isdigit() and tokens[1].isdigit()):
        return None
    try:
        naive = datetime.strptime(f"{tokens[0]}{tokens[1]}", "%Y%m%d%H%M%S")
    except ValueError:
        return None
    return naive.replace(tzinfo=timezone.utc if _EDGE_FOLDER in record.uri else OMAN)


def _in_exam(record: ImageRecord) -> bool:
    return record.exam


class ExamKeys:
    """The groups, plate digits and capture times of the exam images, built once for a list.

    `member` picks which records the keys describe (the exam by default), so the same rule can ask
    whether a picture touches the golden set or the pictures a training run has seen.
    """

    def __init__(
        self, records: Iterable[ImageRecord], member: Callable[[ImageRecord], bool] = _in_exam
    ) -> None:
        self._member = member
        exam = [r for r in records if member(r)]
        self.groups = frozenset(r.group for r in exam)
        self.digits = frozenset(d for d in map(plate_digits_of, exam) if d)
        self.times: dict[str, list[datetime]] = {}
        for r in exam:
            when = taken_at(r)
            if when is not None:
                self.times.setdefault(_gate(r), []).append(when)

    def _near_in_time(self, record: ImageRecord) -> bool:
        when = taken_at(record)
        if when is None:
            return False
        return any(abs(when - t) <= SAME_TRUCK_WINDOW for t in self.times.get(_gate(record), ()))

    def touches(self, record: ImageRecord) -> bool:
        """True when this record is a member or could show a model a member's truck or plate."""
        if self._member(record) or record.group in self.groups:
            return True
        digits = plate_digits_of(record)
        if digits is not None and digits in self.digits:
            return True
        return self._near_in_time(record)


NEGATIVE_POOL_FLOOR = 75  # fewer "not a front" pictures than this and the retrain is skipped


def negative_pool(records: Sequence[ImageRecord]) -> int:
    """How many "not a front" pictures a front finder could train on: none touch the exam."""
    keys = ExamKeys(records)
    return sum(r.background and not keys.touches(r) for r in records)


def leaks_exam(records: Sequence[ImageRecord], used_ids: Iterable[str]) -> list[str]:
    """The ids among `used_ids` that touch the exam. A training or validation set must have none."""
    keys = ExamKeys(records)
    by_id = {r.id: r for r in records}
    return sorted(i for i in used_ids if i in by_id and keys.touches(by_id[i]))
