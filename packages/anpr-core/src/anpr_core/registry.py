"""Register trained models and promote a candidate only when the gate allows it."""

from __future__ import annotations

import hashlib
import logging
from collections.abc import Iterable
from typing import Literal

from anpr_core.gate import Decision, GateConfig, Metrics, decide, decide_front
from anpr_core.models import ModelRecord, ModelStatus
from anpr_core.ocr import (
    DIGITS_TASK,
    OCR_TASK,
    READER_TASKS,
    OcrGateConfig,
    OcrMetrics,
    decide_ocr,
)
from anpr_core.ports import ModelRepository, ObjectStore
from anpr_core.tasks import TRUCK_FRONT, Task

logger = logging.getLogger(__name__)


def _model_id(task_name: str, weights: bytes) -> str:
    digest = hashlib.sha1(weights, usedforsecurity=False).hexdigest()[:10]
    return f"{task_name}-{digest}"


def model_id_for(task: Task, weights: bytes) -> str:
    """The same weights always get the same id, so registering twice cannot duplicate a model."""
    return _model_id(task.name, weights)


def register_model(
    models: ModelRepository,
    store: ObjectStore,
    *,
    task: Task,
    weights: bytes,
    models_prefix: str,
    created_at: str,
    status: ModelStatus = ModelStatus.CANDIDATE,
    parent_id: str | None = None,
    dataset_version: str | None = None,
    metrics: Metrics | None = None,
) -> ModelRecord:
    """Store the weights and record the model. Returns the existing record for known weights."""
    return _register(
        models,
        store,
        task.name,
        weights,
        models_prefix,
        created_at,
        status,
        parent_id,
        dataset_version,
        metrics,
        None,
    )


def register_ocr_model(
    models: ModelRepository,
    store: ObjectStore,
    *,
    weights: bytes,
    models_prefix: str,
    created_at: str,
    dataset_version: str | None = None,
    ocr: OcrMetrics | None = None,
    parent_id: str | None = None,
    task_name: str = OCR_TASK,
    status: ModelStatus = ModelStatus.CANDIDATE,
) -> ModelRecord:
    """Record a trained plate reader; a candidate is promoted by a person, through the gate.

    `task_name` is `plate_ocr` for the reader trained in the hub or `plate_digits` for the digit
    reader the gates run. A `status` other than candidate is for a model that is already in use,
    such as the reader the gates ran before the hub existed.
    """
    if task_name not in READER_TASKS:
        raise ValueError(f"{task_name!r} is not a reader task; use one of {READER_TASKS}")
    return _register(
        models,
        store,
        task_name,
        weights,
        models_prefix,
        created_at,
        status,
        parent_id,
        dataset_version,
        None,
        ocr,
    )


def _register(
    models: ModelRepository,
    store: ObjectStore,
    task_name: str,
    weights: bytes,
    models_prefix: str,
    created_at: str,
    status: ModelStatus,
    parent_id: str | None,
    dataset_version: str | None,
    metrics: Metrics | None,
    ocr: OcrMetrics | None,
) -> ModelRecord:
    model_id = _model_id(task_name, weights)
    existing = models.get(model_id)
    if existing is not None:
        logger.info("model %s is already registered", model_id)
        return existing
    uri = f"{models_prefix.rstrip('/')}/{task_name}/{model_id}/best.pt"
    store.write_bytes(uri, weights)
    record = ModelRecord(
        id=model_id,
        task=task_name,
        parent_id=parent_id,
        dataset_version=dataset_version,
        weights_uri=uri,
        created_at=created_at,
        status=status,
        metrics=metrics,
        ocr=ocr,
    )
    models.save(record)
    return record


def newest_chosen(models: Iterable[ModelRecord]) -> ModelRecord | None:
    """The chosen model. Two at once should not happen; the one chosen last wins."""
    chosen = [m for m in models if m.status is ModelStatus.CHAMPION]
    return max(chosen, key=_chosen_order) if chosen else None


def _chosen_order(model: ModelRecord) -> tuple[str, bool, str]:
    # At the same second, a model with a recorded choice beats one that has none.
    return (model.promoted_at or model.created_at, model.promoted_at is not None, model.id)


def champion_of(models: ModelRepository, task_name: str) -> ModelRecord | None:
    return newest_chosen(models.list(task_name))


def check_promotion(
    candidate: ModelRecord, champion: ModelRecord | None, config: GateConfig | None = None
) -> Decision:
    """May this candidate replace the champion? Changes nothing; `promote_if_better` acts on it."""
    if candidate.task in READER_TASKS:
        return _check_reader(candidate, champion)
    if champion is None:
        return Decision(promote=False, reasons=("there is no chosen model to compare against",))
    if candidate.metrics is None or champion.metrics is None:
        return Decision(promote=False, reasons=("both models need a golden-set score",))
    if candidate.task == TRUCK_FRONT.name:
        return decide_front(
            candidate.metrics,
            champion.metrics,
            champion.id,
            candidate.front_exam,
            candidate.front_exam_ref,
            config,
        )
    return decide(candidate.metrics, champion.metrics, config)


def _check_reader(candidate: ModelRecord, champion: ModelRecord | None) -> Decision:
    """The plate reader has no previous model to beat: the first only needs a big enough test."""
    if candidate.ocr is None:
        return Decision(promote=False, reasons=("the reader needs a golden-set score",))
    if champion is not None and champion.ocr is None:
        return Decision(promote=False, reasons=("the chosen reader has no golden-set score",))
    rules = OcrGateConfig(require_live=candidate.task == DIGITS_TASK)
    return decide_ocr(candidate.ocr, champion.ocr if champion is not None else None, rules)


def promote_if_better(
    models: ModelRepository,
    candidate_id: str,
    *,
    now: str,
    by: Literal["run", "person"],
    config: GateConfig | None = None,
) -> Decision:
    """Make the candidate the chosen model only if it passes the gate. Otherwise change nothing.

    Safe to repeat: choosing a model that is already chosen changes nothing, and a run that was cut
    off between its two writes is finished by running it again.
    """
    candidate = models.get(candidate_id)
    if candidate is None:
        raise KeyError(f"unknown model {candidate_id!r}")
    if candidate.status is ModelStatus.CHAMPION:
        _settle(models, candidate.task)
        return Decision(promote=True, reasons=())
    if candidate.status is not ModelStatus.CANDIDATE:
        raise ValueError(f"model {candidate_id!r} was replaced; put it back in use instead")

    decision = check_promotion(candidate, champion_of(models, candidate.task), config)
    if decision.promote:
        _choose(models, candidate, now, by)
    return decision


def put_back_in_use(models: ModelRepository, model_id: str, *, now: str) -> None:
    """A person makes a replaced model the chosen one again. No gate: this is their decision."""
    model = models.get(model_id)
    if model is None:
        raise KeyError(f"unknown model {model_id!r}")
    if model.status is not ModelStatus.RETIRED:
        raise ValueError(f"model {model_id!r} is not a replaced model")
    _choose(models, model, now, "person")


def choose_by_person(models: ModelRepository, model_id: str, *, now: str) -> None:
    """A person makes a candidate or a replaced model the chosen one. No gate: their decision."""
    model = models.get(model_id)
    if model is None:
        raise KeyError(f"unknown model {model_id!r}")
    if model.status is ModelStatus.CHAMPION:
        _settle(models, model.task)
        return
    _choose(models, model, now, "person")


def _choose(
    models: ModelRepository, model: ModelRecord, now: str, by: Literal["run", "person"]
) -> None:
    # The new model is written first, so a cut-off leaves two chosen models and never none.
    models.save(
        model.model_copy(
            update={"status": ModelStatus.CHAMPION, "promoted_at": now, "promoted_by": by}
        )
    )
    _settle(models, model.task)


def _settle(models: ModelRepository, task_name: str) -> None:
    """Keep the model chosen last and replace the others."""
    everything = models.list(task_name)
    keep = newest_chosen(everything)
    for model in everything:
        if model.status is ModelStatus.CHAMPION and keep is not None and model.id != keep.id:
            models.save(model.model_copy(update={"status": ModelStatus.RETIRED}))
