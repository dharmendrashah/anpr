"""Which images a review queue holds, in what order, and what sits next to an image in it.

Pure functions over image records, so the hub and the tests use the same rules. A new queue is a
new entry in `_QUEUES`, not a longer `if` chain.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from typing import Literal

from anpr_core.exam import taken_at
from anpr_core.front_rules import REAR_SIDE
from anpr_core.records import ImageRecord, ReviewStatus
from anpr_core.triage import review_priority
from pydantic import BaseModel, ConfigDict, field_validator

Key = Callable[[ImageRecord], tuple[object, ...]]


class ImageQuery(BaseModel):
    """What a person asked to see: one queue, and filters inside it."""

    model_config = ConfigDict(extra="forbid")

    status: str | None = None  # a queue name; None means every image
    device: str | None = None  # exact gate name
    rear: bool | None = None  # only true: has a rear or side box that a person drew
    q: str | None = None  # plate text contains it, or it is the whole image id
    # By the time the picture was taken. None: the queue's own order.
    sort: Literal["newest", "oldest"] | None = None

    @field_validator("rear")
    @classmethod
    def _only_true(cls, value: bool | None) -> bool | None:
        if value is False:
            raise ValueError("rear can only be true")
        return value

    @field_validator("status", "device", "q")
    @classmethod
    def _empty_means_unset(cls, value: str | None) -> str | None:
        return value or None


class UnknownQueue(ValueError):
    pass


def _by_id(r: ImageRecord) -> tuple[object, ...]:
    return (r.id,)


def _picture_time(r: ImageRecord, newest_first: bool) -> tuple[object, ...]:
    """Pictures with no time go last in both directions, then by id."""
    taken = taken_at(r)
    if taken is None:
        return (True, 0.0, r.id)
    seconds = taken.timestamp()
    return (False, -seconds if newest_first else seconds, r.id)


def _newest_picture(r: ImageRecord) -> tuple[object, ...]:
    return _picture_time(r, True)


def _golden_first_then_newest(r: ImageRecord) -> tuple[object, ...]:
    return (not r.golden, *_picture_time(r, True))


def _most_unsure_first(r: ImageRecord) -> tuple[object, ...]:
    return (-review_priority(r.proposals), r.id)


def _status_is(status: ReviewStatus) -> Callable[[ImageRecord], bool]:
    return lambda r: r.status is status


def _needs_plate(r: ImageRecord) -> bool:
    return (
        r.status is ReviewStatus.REVIEWED
        and r.plate_text is None
        and not r.plate_unreadable
        and not r.background
        and not r.exam  # exam plates are typed blind elsewhere
    )


def _auditable(r: ImageRecord) -> bool:
    return r.status is ReviewStatus.AUTO_ACCEPTED and r.audit_pending


def _golden(r: ImageRecord) -> bool:
    return r.status is ReviewStatus.REVIEWED and r.golden


# name -> (is it in the queue, how the queue is ordered, newest decision first?)
_QUEUES: dict[str, tuple[Callable[[ImageRecord], bool], Key, bool]] = {
    "proposed": (_status_is(ReviewStatus.PROPOSED), _most_unsure_first, False),
    "audit": (_auditable, _by_id, False),
    "new": (_status_is(ReviewStatus.NEW), _newest_picture, False),
    "needs_plate": (
        _needs_plate,
        _golden_first_then_newest,
        False,
    ),  # golden plates mark the reader
    "reviewed": (_status_is(ReviewStatus.REVIEWED), lambda r: (r.reviewed_at or "", r.id), True),
    "golden": (_golden, _newest_picture, False),
    "auto_accepted": (_status_is(ReviewStatus.AUTO_ACCEPTED), _newest_picture, False),
    "unusable": (_status_is(ReviewStatus.UNUSABLE), lambda r: (r.reviewed_at or "", r.id), True),
}

QUEUE_NAMES: tuple[str, ...] = tuple(_QUEUES)


def _has_human_rear(r: ImageRecord) -> bool:
    return any(a.class_id == REAR_SIDE and a.origin == "human" for a in r.annotations)


def _matches_search(r: ImageRecord, needle: str) -> bool:
    if r.id.lower() == needle:
        return True
    # Exam and audit plates are typed blind, so a search must not reveal them.
    if r.exam or r.audit_pending or r.plate_text is None:
        return False
    return needle in r.plate_text.lower()


def _passes_filters(r: ImageRecord, query: ImageQuery) -> bool:
    if query.device is not None and r.device != query.device:
        return False
    if query.rear and not _has_human_rear(r):
        return False
    return query.q is None or _matches_search(r, query.q.lower())


def _everything(r: ImageRecord) -> bool:
    return True


# the sample queues keep their own order whatever `sort` says: time must not change who is shown
_FIXED_ORDER = frozenset({"audit"})


def _queue(name: str) -> tuple[Callable[[ImageRecord], bool], Key, bool]:
    try:
        return _QUEUES[name]
    except KeyError as error:
        raise UnknownQueue(f"unknown status {name!r}") from error


def select(records: Sequence[ImageRecord], query: ImageQuery) -> list[ImageRecord]:
    """The images the query asks for, in the order the queue shows them."""
    kept = [r for r in records if _passes_filters(r, query)]
    member: Callable[[ImageRecord], bool] = _everything
    key: Key = _by_id
    newest_first = False
    if query.status is not None:
        member, key, newest_first = _queue(query.status)
    if query.sort is not None and query.status not in _FIXED_ORDER:
        newest = query.sort == "newest"
        return sorted((r for r in kept if member(r)), key=lambda r: _picture_time(r, newest))
    return sorted((r for r in kept if member(r)), key=key, reverse=newest_first)


def queue_counts(records: Sequence[ImageRecord], query: ImageQuery) -> dict[str, int]:
    """How many images each queue holds under the filters (the query's own status is ignored)."""
    kept = [r for r in records if _passes_filters(r, query)]
    return {name: sum(member(r) for r in kept) for name, (member, _, _) in _QUEUES.items()}


def devices_of(records: Sequence[ImageRecord]) -> list[str]:
    return sorted({r.device for r in records})


class Neighbours(BaseModel):
    previous_id: str | None
    next_id: str | None
    in_list: bool


def neighbours(ordered: Sequence[ImageRecord], image_id: str) -> Neighbours:
    """The ids on either side of an image in an ordered list; `in_list` is false if it is absent."""
    for index, record in enumerate(ordered):
        if record.id == image_id:
            before = ordered[index - 1].id if index > 0 else None
            after = ordered[index + 1].id if index + 1 < len(ordered) else None
            return Neighbours(previous_id=before, next_id=after, in_list=True)
    return Neighbours(previous_id=None, next_id=None, in_list=False)
