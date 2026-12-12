"""Propose a rear or side box on a picture a person already said is not a front.

The gate kept the wrong vehicle as a "front", so its own front box sits on the rear or side. That
box, relabelled, is a good first guess for what the front finder must learn to ignore. It is only
a proposal: a person confirms it on the review screen before any model trains on it.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass

from anpr_core.edge import CaptureOutcome, EdgeEvent
from anpr_core.front_rules import REAR_SIDE, TRUCK_FRONT
from anpr_core.labels import Annotation
from anpr_core.ports import RecordRepository
from anpr_core.records import ImageRecord, NotFrontKind, ReviewStatus, image_id_for

PROPOSED_KINDS = (NotFrontKind.REAR, NotFrontKind.SIDE)


def is_rear_proposal(record: ImageRecord) -> bool:
    """True for a not-front picture waiting for a person to confirm its rear or side box.

    Such a picture must never be treated as a front: not re-proposed by the plate-step tidy, not
    trained as a front from its backend digits, not counted as a new capture.
    """
    return (
        record.status is ReviewStatus.PROPOSED
        and record.background
        and bool(record.proposals)
        and all(box.class_id == REAR_SIDE for box in record.proposals)
    )


def rear_box_from(event: EdgeEvent) -> Annotation | None:
    """The gate's front box on this capture, relabelled rear or side. None when it kept none."""
    front = next((box for box in event.detections if box.class_id == TRUCK_FRONT), None)
    if front is None:
        return None
    return Annotation(class_id=REAR_SIDE, box=front.box, origin="ai")


@dataclass(frozen=True)
class ProposalReport:
    proposed: int = 0
    already: int = 0
    no_image: int = 0
    no_box: int = 0
    skipped_kind: int = 0  # the person gave no kind, or said no vehicle: a person must decide
    skipped_state: int = 0  # golden, exam, or already carries a person's box


def propose_rear_boxes(
    events: Iterable[EdgeEvent], records: RecordRepository, *, apply: bool
) -> ProposalReport:
    """Turn each checked rear or side capture's picture into a proposal. Safe to run twice."""
    counts = {"proposed": 0, "already": 0, "no_image": 0, "no_box": 0}
    skipped_kind = skipped_state = 0
    for event in events:
        review = event.review
        if review is None or review.outcome is not CaptureOutcome.NOT_FRONT:
            continue
        if review.not_front_kind not in PROPOSED_KINDS:
            skipped_kind += 1
            continue
        stored = records.get(image_id_for(event.image_uri)) if event.image_uri else None
        if stored is None:
            counts["no_image"] += 1
            continue
        if is_rear_proposal(stored):
            counts["already"] += 1
            continue
        waiting = stored.status is ReviewStatus.REVIEWED and stored.background
        if not waiting or stored.golden or stored.exam or stored.annotations:
            skipped_state += 1
            continue
        box = rear_box_from(event)
        if box is None:
            counts["no_box"] += 1
            continue
        counts["proposed"] += 1
        if apply:
            record = stored.model_copy(deep=True)
            record.proposals = [box]
            record.status = ReviewStatus.PROPOSED
            records.save(record)
    return ProposalReport(**counts, skipped_kind=skipped_kind, skipped_state=skipped_state)
