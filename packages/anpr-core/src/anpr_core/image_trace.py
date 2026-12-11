"""Copy what is known about a gate capture onto the image made from it."""

from __future__ import annotations

from collections.abc import Iterable

from anpr_core.edge import EdgeEvent
from anpr_core.ports import RecordRepository
from anpr_core.records import ImageRecord, image_id_for


def trace_event(record: ImageRecord, event: EdgeEvent) -> bool:
    """Set the fields a capture gives its image. True when anything changed.

    What the person said (`near_enough`, `not_front_kind`) comes from the capture's review, and is
    only set when the review has it, so an image is never made to look more checked than it is.
    """
    before = record.model_dump()
    record.event_id = event.id
    record.captured_at = event.captured_at
    record.front_area = event.vehicle_area
    record.settings_version = event.settings_version
    if event.review is not None:
        record.near_enough = event.review.near_enough
        record.not_front_kind = event.review.not_front_kind
    return record.model_dump() != before


def backfill(
    events: Iterable[EdgeEvent], records: RecordRepository, *, apply: bool
) -> tuple[int, int]:
    """Trace every capture onto the image it already became. Returns (images found, changed).

    Captures with no stored picture, or whose image was never made, are skipped. With `apply`
    False nothing is saved, so a run can be checked first. Running it twice changes nothing.
    """
    found = changed = 0
    for event in events:
        if event.image_uri is None:
            continue
        stored = records.get(image_id_for(event.image_uri))
        if stored is None:
            continue
        found += 1
        record = stored.model_copy(deep=True)  # a dry run must not change what it was given
        if trace_event(record, event):
            changed += 1
            if apply:
                records.save(record)
    return found, changed
