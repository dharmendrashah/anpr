"""Rules every route that changes a reviewed picture must follow, kept in one place."""

from __future__ import annotations

from anpr_core.records import ImageRecord


class ExamLocked(Exception):
    """The picture is in the exam, so its labels are fixed. Only `PUT .../exam` lets it out."""

    def __init__(self) -> None:
        super().__init__(
            "this picture is in the exam, so its labels are fixed; "
            "take it out of the exam first (PUT /api/images/<id>/exam)"
        )


def refuse_if_exam(record: ImageRecord | None) -> None:
    """Raise `ExamLocked` for an exam picture. No picture yet (None) is nothing to protect."""
    if record is not None and record.exam:
        raise ExamLocked
