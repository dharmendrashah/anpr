"""Let the previous model propose boxes, so people only have to correct them."""

from __future__ import annotations

import logging
from collections.abc import Sequence
from dataclasses import dataclass

from anpr_core.front_rules import (
    has_truck_front,
    is_complete_front,
    keep_nearest_vehicle,
    plates_on_trucks,
)
from anpr_core.labels import Annotation
from anpr_core.ports import DetectionError, Detector, ObjectStore, RecordRepository
from anpr_core.rear_proposals import is_rear_proposal
from anpr_core.records import ImageRecord, ReviewStatus
from anpr_core.triage import can_auto_accept, is_audit_sample

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class TidyReport:
    checked: int
    changed: int
    demoted: int  # auto-accepted images sent back to a person
    promoted: int  # proposed images that now qualify for auto-accept
    rejected: int  # images with no vehicle front, taken out of use


@dataclass(frozen=True)
class PrelabelReport:
    proposed: int
    auto_accepted: int
    rejected: int
    failed: int


def prelabel(
    repo: RecordRepository,
    store: ObjectStore,
    detector: Detector,
    *,
    auto_accept_min_confidence: float | None = None,
    audit_fraction: float = 0.0,
    limit: int | None = None,
    redo_proposed: bool = False,
    best_plate_only: bool = True,
) -> PrelabelReport:
    """Run the detector over images that have no proposals yet.

    Every image is saved as soon as it is done, so an interrupted run can simply be started again.
    Images a person reviewed, or that were auto-accepted, are never touched.
    Only the truck front nearest the camera (the largest) is kept, and a vehicle that is too far
    away counts as none. Plates that are not on that truck front are dropped (the detector fires
    on kerb marks and lights), and with `best_plate_only` each truck keeps its most confident plate.
    An image where no vehicle front is found is rejected (status unusable): there is nothing to
    read a plate from. It stays visible in the "Rejected" queue so a person can overrule it.
    With `auto_accept_min_confidence`, images with a truck front, a plate on it, and every box
    confident enough are accepted without a person; a random `audit_fraction` of those is
    flagged for a double check.
    """
    wanted = [ReviewStatus.NEW] + ([ReviewStatus.PROPOSED] if redo_proposed else [])
    todo = [
        record
        for status in wanted
        for record in repo.list(status)
        if not is_rear_proposal(record)  # waiting for a person to confirm a rear or side box
    ]
    if limit is not None:
        todo = todo[: max(0, limit)]

    proposed = auto_accepted = rejected = failed = 0
    for record in todo:
        try:
            boxes = detector.detect(store.read_bytes(record.uri))
        except (DetectionError, FileNotFoundError) as error:
            logger.warning("could not pre-label %s: %s", record.uri, error)
            failed += 1
            continue
        boxes = plates_on_trucks(keep_nearest_vehicle(boxes), best_plate_only=best_plate_only)
        outcome = _apply(record, boxes, auto_accept_min_confidence, audit_fraction)
        repo.save(record)
        auto_accepted += outcome is ReviewStatus.AUTO_ACCEPTED
        rejected += outcome is ReviewStatus.UNUSABLE
        proposed += outcome is ReviewStatus.PROPOSED
    return PrelabelReport(
        proposed=proposed, auto_accepted=auto_accepted, rejected=rejected, failed=failed
    )


def _apply(
    record: ImageRecord,
    boxes: Sequence[Annotation],
    min_confidence: float | None,
    audit_fraction: float,
) -> ReviewStatus:
    """Store the proposals on the record and decide where it goes. Returns the new status."""
    record.proposals = list(boxes)
    record.annotations = []  # an image only keeps labels it still deserves
    record.audit_pending = False
    if not has_truck_front(boxes):
        record.status = ReviewStatus.UNUSABLE
    elif (
        min_confidence is not None
        and is_complete_front(boxes)
        and can_auto_accept(boxes, min_confidence=min_confidence)
    ):
        record.annotations = list(boxes)
        record.status = ReviewStatus.AUTO_ACCEPTED
        record.audit_pending = is_audit_sample(record.id, fraction=audit_fraction)
    else:
        record.status = ReviewStatus.PROPOSED
    return record.status


def tidy(
    repo: RecordRepository,
    *,
    auto_accept_min_confidence: float | None,
    audit_fraction: float,
    best_plate_only: bool = True,
) -> TidyReport:
    """Apply the plate rules to proposals that are already stored.

    Images a person reviewed or marked unusable are never touched. An auto-accepted image that no
    longer qualifies goes back to the review queue with its labels removed.
    """
    checked = changed = demoted = promoted = rejected = 0
    # Take both lists first: an image that changes status must not be visited a second time.
    to_check = [
        (status, record)
        for status in (ReviewStatus.PROPOSED, ReviewStatus.AUTO_ACCEPTED)
        for record in repo.list(status)
        if not is_rear_proposal(record)
    ]
    for status, record in to_check:
        checked += 1
        before = (record.status, record.proposals, record.annotations)
        boxes = plates_on_trucks(
            keep_nearest_vehicle(record.proposals), best_plate_only=best_plate_only
        )
        _apply(record, boxes, auto_accept_min_confidence, audit_fraction)
        if (record.status, record.proposals, record.annotations) == before:
            continue
        repo.save(record)
        changed += 1
        was_trusted = status is ReviewStatus.AUTO_ACCEPTED
        is_trusted = record.status is ReviewStatus.AUTO_ACCEPTED
        demoted += was_trusted and not is_trusted
        promoted += is_trusted and not was_trusted
        rejected += record.status is ReviewStatus.UNUSABLE
    return TidyReport(
        checked=checked, changed=changed, demoted=demoted, promoted=promoted, rejected=rejected
    )
