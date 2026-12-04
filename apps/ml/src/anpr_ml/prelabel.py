"""Let the previous model propose boxes, so people only have to correct them."""

from __future__ import annotations

import logging
from collections.abc import Sequence
from dataclasses import dataclass

from anpr_core.labels import Annotation
from anpr_core.ports import DetectionError, Detector, ObjectStore, RecordRepository
from anpr_core.records import ImageRecord, ReviewStatus
from anpr_core.triage import can_auto_accept, is_audit_sample

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class PrelabelReport:
    proposed: int
    auto_accepted: int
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
) -> PrelabelReport:
    """Run the detector over images that have no proposals yet.

    Every image is saved as soon as it is done, so an interrupted run can simply be started again.
    Images a person reviewed, or that were auto-accepted, are never touched.
    With `auto_accept_min_confidence`, images whose boxes are all confident enough are accepted
    without a person; a random `audit_fraction` of those is flagged for a double check.
    """
    wanted = [ReviewStatus.NEW] + ([ReviewStatus.PROPOSED] if redo_proposed else [])
    todo = [record for status in wanted for record in repo.list(status)]
    if limit is not None:
        todo = todo[: max(0, limit)]

    proposed = auto_accepted = failed = 0
    for record in todo:
        try:
            boxes = detector.detect(store.read_bytes(record.uri))
        except (DetectionError, FileNotFoundError) as error:
            logger.warning("could not pre-label %s: %s", record.uri, error)
            failed += 1
            continue
        accepted = _apply(record, boxes, auto_accept_min_confidence, audit_fraction)
        repo.save(record)
        auto_accepted += accepted
        proposed += not accepted
    return PrelabelReport(proposed=proposed, auto_accepted=auto_accepted, failed=failed)


def _apply(
    record: ImageRecord,
    boxes: Sequence[Annotation],
    min_confidence: float | None,
    audit_fraction: float,
) -> bool:
    """Store the proposals on the record. Returns True when they were auto-accepted."""
    record.proposals = list(boxes)
    if min_confidence is not None and can_auto_accept(boxes, min_confidence=min_confidence):
        record.annotations = list(boxes)
        record.status = ReviewStatus.AUTO_ACCEPTED
        record.audit_pending = is_audit_sample(record.id, fraction=audit_fraction)
        return True
    record.status = ReviewStatus.PROPOSED
    return False
