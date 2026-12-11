"""Keep the exam out of training: an exam image, its truck and its plate never train or validate.

An image is part of the exam when `ImageRecord.exam` is set. Anything that would let a model see
the same truck is held back too: the other images of its group (one truck on one day) and the
other images of a plate number that was typed or backend-confirmed for an exam image.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Sequence

from anpr_core.records import ImageRecord

_LEADING_DIGITS = re.compile(r"[0-9]+")


def _digits(record: ImageRecord) -> str | None:
    """The plate's digits as a person typed them, else as the backend confirmed them."""
    text = record.plate_text or ""
    match = _LEADING_DIGITS.match(text)
    return match.group(0) if match else record.backend_digits


class ExamKeys:
    """The groups and plate digits of the exam images, built once for a list of records."""

    def __init__(self, records: Iterable[ImageRecord]) -> None:
        exam = [r for r in records if r.exam]
        self.groups = frozenset(r.group for r in exam)
        self.digits = frozenset(d for d in map(_digits, exam) if d)

    def touches(self, record: ImageRecord) -> bool:
        """True when this record is in the exam or could show a model an exam truck or plate."""
        if record.exam or record.group in self.groups:
            return True
        digits = _digits(record)
        return digits is not None and digits in self.digits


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
