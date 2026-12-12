"""When enough new checks have piled up, a training run may start by itself.

A run only makes candidates. Putting a model into use stays behind the promotion gates.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime, timedelta

from anpr_core.records import ImageRecord, ReviewStatus

AUTO_TRAIN_TASKS = ("truck_front", "plate")  # the finders; the readers are trained by a person


@dataclass(frozen=True)
class AutoTrainRule:
    min_waiting: int  # checked pictures not yet seen by a run; 0 switches the rule off
    cooldown: timedelta  # least time between two automatic starts

    def __post_init__(self) -> None:
        if self.min_waiting < 0:
            raise ValueError("min_waiting cannot be negative")
        if self.cooldown < timedelta(0):
            raise ValueError("the cooldown cannot be negative")


def waiting_since(records: Iterable[ImageRecord], last_run: str) -> int:
    """Checked pictures a run has not seen. Golden and exam pictures never train."""
    return sum(
        r.status is ReviewStatus.REVIEWED
        and not (r.golden or r.exam)
        and (r.reviewed_at or "") > last_run
        for r in records
    )


def is_due(rule: AutoTrainRule, waiting: int, last_started: datetime | None, now: datetime) -> bool:
    if rule.min_waiting == 0 or waiting < rule.min_waiting:
        return False
    return last_started is None or now - last_started >= rule.cooldown
