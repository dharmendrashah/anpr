"""A number for each model inside its type, by the order the models were made: v1, v2, v3."""

from __future__ import annotations

from collections.abc import Iterable

from anpr_core.models import ModelRecord


def version_numbers(models: Iterable[ModelRecord]) -> dict[str, int]:
    """Model id to its number inside its type. Ties in time go by id, so the order is stable.

    Models are never deleted, so a number does not change once it is shown.
    """
    by_task: dict[str, list[ModelRecord]] = {}
    for model in models:
        by_task.setdefault(model.task, []).append(model)
    numbers: dict[str, int] = {}
    for group in by_task.values():
        for number, model in enumerate(sorted(group, key=lambda m: (m.created_at, m.id)), start=1):
            numbers[model.id] = number
    return numbers
