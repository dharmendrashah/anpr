"""Start training runs by itself when enough new checks have piled up.

It runs after a review is saved, at most once in a while, so the hub needs no timer. A start that
is blocked (a run of that model is already going) is skipped, never queued.

This class only starts runs. Whether a run may choose its own result is a separate switch
(`ANPR_AUTO_PROMOTE`, off by default) that the hub puts in the job; see `_train_params`.
"""

from __future__ import annotations

from collections.abc import Callable

from anpr_core.auto_train import AUTO_TRAIN_TASKS, AutoTrainRule, is_due, waiting_since
from anpr_core.edge import parse_time
from anpr_core.jobs import CHECK_USING_KINDS, newest_training_job
from anpr_core.ports import JobRepository, RecordRepository

CHECK_EVERY_SECONDS = 300.0


class AutoTrain:
    def __init__(
        self,
        rule: AutoTrainRule,
        records: RecordRepository,
        jobs: JobRepository,
        start: Callable[[str], bool],
        clock: Callable[[], str],
        monotonic: Callable[[], float],
    ) -> None:
        self.rule = rule
        self._records = records
        self._jobs = jobs
        self._start = start  # starts a run of one model; False when it was blocked or failed
        self._clock = clock
        self._monotonic = monotonic
        self._checked_at: float | None = None

    def tick(self) -> list[str]:
        """The models a run was started for just now."""
        if self.rule.min_waiting == 0:
            return []
        seen = self._monotonic()
        if self._checked_at is not None and seen - self._checked_at < CHECK_EVERY_SECONDS:
            return []
        self._checked_at = seen
        jobs = self._jobs.list()
        trained = newest_training_job(jobs)
        waiting = waiting_since(
            self._records.list(), (trained.started_at or trained.created_at) if trained else ""
        )
        tried = [
            j.created_at for j in jobs if j.kind in CHECK_USING_KINDS
        ]  # a failed start counts too
        last_try = parse_time(max(tried)) if tried else None
        if not is_due(self.rule, waiting, last_try, parse_time(self._clock())):
            return []
        return [task for task in AUTO_TRAIN_TASKS if self._start(task)]
