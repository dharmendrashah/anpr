"""What the backend passed, and how fast each step and model was.

A capture "passed" when the backend found a vehicle for the plate the gate read. An exact match is
a pass where the backend matched every digit. Times come from the gate's own timings, so a missing
timing is left out of that step's numbers, never counted as zero.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable, Sequence

from anpr_core.capture_filter import BackendGroup, backend_group
from anpr_core.edge import CaptureOutcome, EdgeEvent, backend_confirms_digits
from pydantic import BaseModel

# The model tasks the gate times, and the timing each one owns. Other tasks (the plate_ocr trial)
# and a capture that names no model for a task are left out of the model rows.
STEP_OF_TASK = {"truck_front": "vehicle_ms", "plate": "plate_ms", "plate_digits": "ocr_ms"}
ANSWERED = (BackendGroup.FOUND, BackendGroup.NOT_FOUND, BackendGroup.REJECTED)
SLOW_PERCENT = 95


class StepTimes(BaseModel):
    n: int  # captures that have this timing
    median_ms: int | None  # None when n is 0
    p95_ms: int | None


class ModelRow(BaseModel):
    task: str
    model_id: str
    answered: int  # captures that used this model and got a backend answer
    exact: int  # of those, the backend matched every digit
    times: StepTimes  # of the passed captures that used it


class PassedSteps(BaseModel):
    vehicle: StepTimes
    plate: StepTimes
    digits: StepTimes
    backend: StepTimes
    whole: StepTimes  # `total_ms`, the gate's work on the best frame plus the backend call


class PassedSummary(BaseModel):
    captures: int  # every capture in the period, passed or not
    answered: int  # the backend said found, not found or refused
    exact: int
    partial: int  # passed, but not an exact match
    no_answer: int  # the backend was not asked, was skipped, or failed
    checked: int  # exact matches a person also checked
    checked_not_front: int  # of those, the person said it was not a vehicle front
    models: list[ModelRow]
    steps: PassedSteps


def is_passed(event: EdgeEvent) -> bool:
    return backend_group(event) is BackendGroup.FOUND


def percentile(values: Sequence[int], percent: int) -> int | None:
    """Nearest rank: the smallest value that `percent` of the values are at or below."""
    if not 1 <= percent <= 100:
        raise ValueError("percent must be 1 to 100")
    if not values:
        return None
    rank = -(-percent * len(values) // 100)
    return sorted(values)[rank - 1]


def step_times(values: Iterable[int | None]) -> StepTimes:
    present = [v for v in values if v is not None]
    return StepTimes(
        n=len(present), median_ms=percentile(present, 50), p95_ms=percentile(present, SLOW_PERCENT)
    )


def _timing(event: EdgeEvent, name: str) -> int | None:
    timings = event.timings
    value: int | None = None if timings is None else getattr(timings, name)
    return value


def summarise(events: Iterable[EdgeEvent]) -> PassedSummary:
    everything = list(events)
    answered = [e for e in everything if backend_group(e) in ANSWERED]
    passed = [e for e in everything if is_passed(e)]
    exact = [e for e in passed if backend_confirms_digits(e)]
    checked = [e for e in exact if e.review is not None]

    asked: dict[tuple[str, str], list[EdgeEvent]] = defaultdict(list)
    for event in answered:
        for task, model_id in event.models.items():
            if task in STEP_OF_TASK:
                asked[(task, model_id)].append(event)
    order = list(STEP_OF_TASK)
    models = [
        ModelRow(
            task=task,
            model_id=model_id,
            answered=len(group),
            exact=sum(1 for e in group if backend_confirms_digits(e)),
            times=step_times(_timing(e, STEP_OF_TASK[task]) for e in group if is_passed(e)),
        )
        for (task, model_id), group in sorted(
            asked.items(), key=lambda i: (order.index(i[0][0]), i[0][1])
        )
    ]
    return PassedSummary(
        captures=len(everything),
        answered=len(answered),
        exact=len(exact),
        partial=len(passed) - len(exact),
        no_answer=sum(1 for e in everything if backend_group(e) not in ANSWERED),
        checked=len(checked),
        checked_not_front=sum(
            1 for e in checked if e.review and e.review.outcome is CaptureOutcome.NOT_FRONT
        ),
        models=models,
        steps=PassedSteps(
            vehicle=step_times(_timing(e, "vehicle_ms") for e in passed),
            plate=step_times(_timing(e, "plate_ms") for e in passed),
            digits=step_times(_timing(e, "ocr_ms") for e in passed),
            backend=step_times(_timing(e, "backend_ms") for e in passed),
            whole=step_times(_timing(e, "total_ms") for e in passed),
        ),
    )
