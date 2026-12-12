"""When enough new checks have piled up, a training run may start by itself.

A run only makes candidates. Putting a model into use stays behind the promotion gates.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime, timedelta

from anpr_core.edge import parse_time
from anpr_core.model_types import MODEL_TYPES
from anpr_core.rear_proposals import is_rear_proposal
from anpr_core.records import ImageRecord, ReviewStatus

AUTO_TRAIN_TASKS = tuple(t.task for t in MODEL_TYPES if t.auto_train)  # the finders


@dataclass(frozen=True)
class AutoTrainRule:
    min_waiting: int  # checked pictures not yet seen by a run; 0 switches the rule off
    cooldown: timedelta  # least time between two automatic starts

    def __post_init__(self) -> None:
        if self.min_waiting < 0:
            raise ValueError("min_waiting cannot be negative")
        if self.cooldown < timedelta(0):
            raise ValueError("the cooldown cannot be negative")


def _confirmed_after(record: ImageRecord, last_run: str) -> bool:
    """A capture the backend confirmed, that nobody checked, taken after the last run began."""
    if record.backend_digits is None or record.status not in (
        ReviewStatus.PROPOSED,
        ReviewStatus.NEW,
    ):
        return False
    if record.captured_at is None or is_rear_proposal(record):
        return False
    return not last_run or parse_time(record.captured_at) > parse_time(last_run)


def waiting_since(records: Iterable[ImageRecord], last_run: str) -> int:
    """Pictures a run has not seen: checked ones, and captures the backend confirmed.

    Golden and exam pictures never train.
    """
    return sum(
        not (r.golden or r.exam)
        and (
            (r.status is ReviewStatus.REVIEWED and (r.reviewed_at or "") > last_run)
            or _confirmed_after(r, last_run)
        )
        for r in records
    )


def is_due(rule: AutoTrainRule, waiting: int, last_started: datetime | None, now: datetime) -> bool:
    if rule.min_waiting == 0 or waiting < rule.min_waiting:
        return False
    return last_started is None or now - last_started >= rule.cooldown
