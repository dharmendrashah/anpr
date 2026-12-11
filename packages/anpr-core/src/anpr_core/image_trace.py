"""Copy what is known about a gate capture onto the image made from it."""

from __future__ import annotations

from anpr_core.edge import EdgeEvent
from anpr_core.records import ImageRecord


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
