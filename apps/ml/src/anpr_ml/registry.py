"""Register trained models and promote a candidate only when the gate allows it."""

from __future__ import annotations

import hashlib
import logging

from anpr_core.gate import Decision, GateConfig, Metrics, decide
from anpr_core.models import ModelRecord, ModelStatus
from anpr_core.ports import ModelRepository, ObjectStore
from anpr_core.tasks import Task

logger = logging.getLogger(__name__)


def model_id_for(task: Task, weights: bytes) -> str:
    """The same weights always get the same id, so registering twice cannot duplicate a model."""
    digest = hashlib.sha1(weights, usedforsecurity=False).hexdigest()[:10]
    return f"{task.name}-{digest}"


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
    model_id = model_id_for(task, weights)
    existing = models.get(model_id)
    if existing is not None:
        logger.info("model %s is already registered", model_id)
        return existing
    uri = f"{models_prefix.rstrip('/')}/{task.name}/{model_id}/best.pt"
    store.write_bytes(uri, weights)
    record = ModelRecord(
        id=model_id,
        task=task.name,
        parent_id=parent_id,
        dataset_version=dataset_version,
        weights_uri=uri,
        created_at=created_at,
        status=status,
        metrics=metrics,
    )
    models.save(record)
    return record


def champion_of(models: ModelRepository, task_name: str) -> ModelRecord | None:
    champions = [m for m in models.list(task_name) if m.status is ModelStatus.CHAMPION]
    if len(champions) > 1:
        raise RuntimeError(f"task {task_name!r} has {len(champions)} champions; expected one")
    return champions[0] if champions else None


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
    if champion is None:
        return Decision(promote=False, reasons=("there is no champion to compare against",))
    if candidate.metrics is None or champion.metrics is None:
        return Decision(promote=False, reasons=("both models need golden-set metrics",))

    decision = decide(candidate.metrics, champion.metrics, config)
    if decision.promote:
        models.save(champion.model_copy(update={"status": ModelStatus.RETIRED}))
        models.save(candidate.model_copy(update={"status": ModelStatus.CHAMPION}))
    return decision
