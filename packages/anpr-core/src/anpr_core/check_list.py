"""One list of things to check: gate captures and training pictures that came from no capture.

A picture that was made from a gate capture is shown through the capture, so it is not listed twice.
The picture side reuses the image queues; this module only decides which queues a view means.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from datetime import datetime
from typing import Literal

from anpr_core.edge import CaptureOutcome, EdgeEvent, parse_time
from anpr_core.exam import taken_at
from anpr_core.image_query import ImageQuery, select
from anpr_core.rear_proposals import is_rear_proposal
from anpr_core.records import ImageRecord, ReviewStatus, suggest_plate
from pydantic import BaseModel

Source = Literal["all", "gate", "pictures"]
SOURCES: tuple[Source, ...] = ("all", "gate", "pictures")

# What each capture view means for a picture. "wrong" has no picture meaning: nothing compares a
# picture with a device read.
VIEW_QUEUES: dict[str, tuple[str, ...] | None] = {
    "needs-look": ("proposed", "new", "needs_plate"),
    "checked": ("reviewed",),
    "wrong": (),
    "audit": ("audit",),
    "all": None,
}

# Filters that only mean something for a gate capture, and for a picture.
GATE_ONLY = (
    "camera",
    "decision",
    "backend",
    "version",
    "release",
    "reason",
    "near",
    "exam",
    "dedupe",
)
GATE_ONLY_SORTS = ("least-sure", "random")
PICTURE_ONLY = ("queue", "rear")


class CheckRow(BaseModel):
    kind: Literal["gate", "picture"]
    id: str  # the capture id or the image id: what the popup opens
    at: str | None  # when the picture was taken
    device: str
    state: Literal["needs_look", "checked", "corrected", "rejected"]
    reasons: list[str]  # why a person should look; a gate capture only
    plate: str | None  # the typed plate, else what the gate read; hidden for a blind check
    blind: bool  # the plate is typed without seeing the read, so it is not shown
    golden: bool
    exam: bool
    image_id: str | None
    image_url: str | None = None
    queue: str | None = None  # a picture only: the image queue it sits in
    backend_confirmed: bool = False  # nobody checked it, the backend confirmed the plate: it trains


def is_standalone(record: ImageRecord) -> bool:
    """A picture no gate capture explains, so the list has to show it itself."""
    return record.event_id is None


def pictures(
    records: Iterable[ImageRecord],
    view: str,
    query: ImageQuery,
    queue: str | None,
    window: tuple[datetime | None, datetime | None] | None,
) -> list[ImageRecord]:
    """The standalone pictures a view holds. A `queue` wins over the view.

    "Needs a look" leaves out a picture the backend confirmed: nobody has to check it to train it.
    """
    own = [r for r in records if is_standalone(r) and _in_window(r, window)]
    if queue is not None:
        return select(own, query.model_copy(update={"status": queue}))
    queues = VIEW_QUEUES[view]
    if queues is None:
        return select(own, query.model_copy(update={"status": None}))
    chosen: dict[str, ImageRecord] = {}
    for name in queues:
        for record in select(own, query.model_copy(update={"status": name})):
            chosen[record.id] = record
    if view == "needs-look":  # the backend confirmed these and they train as they are
        return [r for r in chosen.values() if not backend_confirmed(r)]
    return list(chosen.values())


def picture_counts(
    records: Sequence[ImageRecord],
    query: ImageQuery,
    window: tuple[datetime | None, datetime | None] | None,
) -> dict[str, int]:
    return {view: len(pictures(records, view, query, None, window)) for view in VIEW_QUEUES}


def _in_window(record: ImageRecord, window: tuple[datetime | None, datetime | None] | None) -> bool:
    if window is None:
        return True
    start, end = window
    taken = taken_at(record)
    if taken is None:
        return False
    return (start is None or taken >= start) and (end is None or taken < end)


def picture_state(record: ImageRecord) -> Literal["needs_look", "checked", "rejected"]:
    if record.status is ReviewStatus.UNUSABLE:
        return "rejected"
    if record.status in (ReviewStatus.PROPOSED, ReviewStatus.NEW):
        return "needs_look"
    needs_plate = (
        record.status is ReviewStatus.REVIEWED
        and record.plate_text is None
        and not record.plate_unreadable
        and not record.background
        and not record.exam
    )
    return "needs_look" if needs_plate or record.audit_pending else "checked"


def picture_queue(record: ImageRecord) -> str:
    """The image queue a picture is shown in, so a row can open the right list."""
    if record.status is ReviewStatus.UNUSABLE:
        return "unusable"
    if record.status is ReviewStatus.PROPOSED:
        return "proposed"
    if record.status is ReviewStatus.NEW:
        return "new"
    if record.status is ReviewStatus.AUTO_ACCEPTED:
        return "audit" if record.audit_pending else "auto_accepted"
    return "needs_plate" if picture_state(record) == "needs_look" else "reviewed"


def backend_confirmed(record: ImageRecord | None) -> bool:
    """True when no person checked the picture and the backend confirmed its digits.

    Such a picture trains the finders as it is (golden and exam pictures never do).
    """
    return (
        record is not None
        and record.backend_digits is not None
        and record.status in (ReviewStatus.PROPOSED, ReviewStatus.NEW)
        and not (record.golden or record.exam or is_rear_proposal(record))
    )


def picture_plate(record: ImageRecord) -> str | None:
    """The typed plate, else the gate's read, as a gate capture row does. Unreadable has none."""
    if record.plate_text is not None or record.plate_unreadable:
        return record.plate_text
    return record.backend_digits or suggest_plate(record.uri)


def picture_row(record: ImageRecord) -> CheckRow:
    taken = taken_at(record)
    hidden = record.exam or record.audit_pending  # typed blind: never shown in a list
    return CheckRow(
        kind="picture",
        id=record.id,
        at=taken.isoformat() if taken else None,
        device=record.device,
        state=picture_state(record),
        reasons=[],
        plate=None if hidden else picture_plate(record),
        blind=hidden,
        golden=record.golden,
        exam=record.exam,
        image_id=record.id,
        queue=picture_queue(record),
        backend_confirmed=backend_confirmed(record),
    )


def gate_row(
    event: EdgeEvent,
    reasons: list[str],
    image: ImageRecord | None,
    blind: bool,
) -> CheckRow:
    review = event.review
    state: Literal["needs_look", "checked", "corrected"] = "needs_look"
    if review is not None:
        state = "checked" if review.outcome is CaptureOutcome.RIGHT else "corrected"
    read = f"{event.digits}{event.letters or ''}" if event.digits else None
    plate = None if blind else (review.plate if review and review.plate else read)
    return CheckRow(
        kind="gate",
        id=event.id,
        at=event.captured_at,
        device=event.device_id,
        state=state,
        reasons=reasons,
        plate=plate,
        blind=blind,
        golden=bool(image and image.golden),
        exam=bool(image and image.exam),
        image_id=image.id if image else None,
        backend_confirmed=backend_confirmed(image),
    )


def merged(rows: Iterable[CheckRow], oldest_first: bool) -> list[CheckRow]:
    """By the time of the picture; a row with no time goes last in both directions. A rare kind of
    plate comes before the rest: people type it first because the reader has few like it."""

    def key(row: CheckRow) -> tuple[bool, bool, float, str]:
        rare = "rare_plate" not in row.reasons
        if row.at is None:
            return (rare, True, 0.0, row.id)
        seconds = parse_time(row.at).timestamp()
        return (rare, False, seconds if oldest_first else -seconds, row.id)

    return sorted(rows, key=key)
