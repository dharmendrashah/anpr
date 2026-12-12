"""Register trained models and promote a candidate only when the gate allows it."""

from __future__ import annotations

import hashlib
import logging

from anpr_core.gate import Decision, GateConfig, Metrics, decide
from anpr_core.models import ModelRecord, ModelStatus
from anpr_core.ocr import OCR_TASK, READER_TASKS, OcrMetrics, decide_ocr
from anpr_core.ports import ModelRepository, ObjectStore
from anpr_core.tasks import Task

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


def champion_of(models: ModelRepository, task_name: str) -> ModelRecord | None:
    champions = [m for m in models.list(task_name) if m.status is ModelStatus.CHAMPION]
    if len(champions) > 1:
        raise RuntimeError(f"task {task_name!r} has {len(champions)} champions; expected one")
    return champions[0] if champions else None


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
    return decide(candidate.metrics, champion.metrics, config)


def _check_reader(candidate: ModelRecord, champion: ModelRecord | None) -> Decision:
    """The plate reader has no previous model to beat: the first only needs a big enough test."""
    if candidate.ocr is None:
        return Decision(promote=False, reasons=("the reader needs a golden-set score",))
    if champion is not None and champion.ocr is None:
        return Decision(promote=False, reasons=("the chosen reader has no golden-set score",))
    return decide_ocr(candidate.ocr, champion.ocr if champion is not None else None)


def promote_if_better(
    models: ModelRepository, candidate_id: str, config: GateConfig | None = None
) -> Decision:
    """Make the candidate the champion only if it passes the gate. Otherwise change nothing."""
    candidate = models.get(candidate_id)
    if candidate is None:
        raise KeyError(f"unknown model {candidate_id!r}")
    if candidate.status is not ModelStatus.CANDIDATE:
        raise ValueError(f"model {candidate_id!r} is {candidate.status.value}, not a candidate")

    champion = champion_of(models, candidate.task)
    decision = check_promotion(candidate, champion, config)
    if decision.promote:
        if champion is not None:
            models.save(champion.model_copy(update={"status": ModelStatus.RETIRED}))
        models.save(candidate.model_copy(update={"status": ModelStatus.CHAMPION}))
    return decision
