"""What each kind of job does. Each handler returns a small JSON result for the dashboard."""

from __future__ import annotations

import logging
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from anpr_core.gate import AUTO_PROMOTE_GATE, Metrics, decide
from anpr_core.job_params import (
    IngestParams,
    PrelabelParams,
    TidyParams,
    TrainJobParams,
    TrainOcrParams,
)
from anpr_core.jobs import JobKind, JobProgress, JobRecord
from anpr_core.model_types import model_type
from anpr_core.models import ModelRecord
from anpr_core.ocr import OCR_TASK, OcrMetrics, Read, score_reads
from anpr_core.ports import Detector, JobRepository, ModelRepository, ObjectStore, RecordRepository
from anpr_core.registry import (
    champion_of,
    promote_if_better,
    register_model,
    register_ocr_model,
)
from anpr_core.tasks import TASKS, Task, get_task
from pydantic import JsonValue

from anpr_ml.composite import CompositeDetector
from anpr_ml.dataset import export_dataset
from anpr_ml.engine import TrainParams, ValModel, YoloModel, evaluate_model, train_model
from anpr_ml.ingest import ingest_images
from anpr_ml.ocr_dataset import export_ocr_dataset
from anpr_ml.ocr_engine import OcrEngine, OcrTrainParams
from anpr_ml.prelabel import prelabel, tidy

logger = logging.getLogger(__name__)


class JobError(RuntimeError):
    """The job cannot run as asked (for example there is no champion model to start from)."""


@dataclass(frozen=True)
class Services:
    """Everything a job needs, passed in so tests can replace the cloud and the GPU."""

    store: ObjectStore
    records: RecordRepository
    models: ModelRepository
    jobs: JobRepository
    clock: Callable[[], str]
    work_dir: Path
    models_prefix: str
    make_detector: Callable[[Task, Path, int, str], Detector]
    load_model: Callable[[Path], YoloModel]
    ocr: OcrEngine


def ingest_handler(job: JobRecord, services: Services) -> dict[str, JsonValue]:
    params = IngestParams.model_validate(job.params)
    report = ingest_images(services.store, services.records, params.prefix)
    return {
        "added": report.added,
        "existing": report.existing,
        "skipped": report.skipped,
        "failed": report.failed,
    }


def _champion_weights(services: Services, task: Task) -> tuple[ModelRecord, Path]:
    champion = champion_of(services.models, task.name)
    if champion is None:
        raise JobError(f"task {task.name!r} has no champion model to start from")
    path = services.work_dir / "weights" / f"{champion.id}.pt"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(services.store.read_bytes(champion.weights_uri))
    return champion, path


def train_ocr_handler(job: JobRecord, services: Services) -> dict[str, JsonValue]:
    """Teach the plate reader from the typed plates, then measure it on the golden plates."""
    params = TrainOcrParams.model_validate(job.params)
    dataset_dir = services.work_dir / "ocr"
    manifest = export_ocr_dataset(
        services.records.list(), services.store, dataset_dir, val_fraction=params.val_fraction
    )
    started = services.clock()

    def report(done: int, total: int) -> None:
        progress = JobProgress(
            stage="training",
            step=done,
            total=total,
            stage_started_at=started,
            updated_at=services.clock(),
        )
        services.jobs.save(job.model_copy(update={"progress": progress}))

    train_params = OcrTrainParams(
        epochs=params.epochs,
        batch=params.batch,
        device=params.device,
        augmentation=params.augmentation,
        pretrain_epochs=params.pretrain_epochs,
    )
    weights = services.ocr.train(
        dataset_dir,
        manifest.of_split("train"),
        manifest.of_split("val"),
        train_params,
        report,
        weak=[*manifest.of_split("verified"), *manifest.of_split("weak")],
    )

    metrics: OcrMetrics | None = None
    golden = manifest.of_split("golden")
    if golden and manifest.golden_version is not None:
        predictions = services.ocr.read(
            weights, [dataset_dir / item.file for item in golden], params.device
        )
        reads = [
            Read(
                truth=item.text,
                text=prediction.text,
                confidence=prediction.confidence,
                edge_strength=item.edge_strength,
            )
            for item, prediction in zip(golden, predictions, strict=True)
        ]
        metrics = score_reads(reads, manifest.golden_version)

    champion = champion_of(services.models, OCR_TASK)
    candidate = register_ocr_model(
        services.models,
        services.store,
        weights=weights.read_bytes(),
        models_prefix=services.models_prefix,
        created_at=services.clock(),
        dataset_version=manifest.version,
        ocr=metrics,
        parent_id=champion.id if champion else None,
    )
    result: dict[str, JsonValue] = {
        "model_id": candidate.id,
        "dataset_version": manifest.version,
        "golden_version": manifest.golden_version,
        "counts": dict(manifest.counts),
    }
    if metrics is not None:
        result.update(
            exact=metrics.exact,
            digits_exact=metrics.digits_exact,
            letters_exact=metrics.letters_exact,
            sure_reads=metrics.sure_reads,
            sure_exact=metrics.sure_exact,
        )
    return result


def tidy_handler(job: JobRecord, services: Services) -> dict[str, JsonValue]:
    params = TidyParams.model_validate(job.params)
    report = tidy(
        services.records,
        auto_accept_min_confidence=params.auto_accept_min_confidence,
        audit_fraction=params.audit_fraction,
        best_plate_only=params.best_plate_only,
    )
    return {
        "checked": report.checked,
        "changed": report.changed,
        "demoted": report.demoted,
        "promoted": report.promoted,
        "rejected": report.rejected,
    }


def prelabel_handler(job: JobRecord, services: Services) -> dict[str, JsonValue]:
    params = PrelabelParams.model_validate(job.params)
    detectors: list[Detector] = []
    for task in TASKS.values():
        _, weights = _champion_weights(services, task)
        imgsz = params.plate_imgsz if task.name == "plate" else task.imgsz
        detectors.append(services.make_detector(task, weights, imgsz, params.device))
    report = prelabel(
        services.records,
        services.store,
        CompositeDetector(detectors),
        auto_accept_min_confidence=params.auto_accept_min_confidence,
        audit_fraction=params.audit_fraction,
        limit=params.limit,
        redo_proposed=params.redo_proposed,
        best_plate_only=params.best_plate_only,
    )
    return {
        "proposed": report.proposed,
        "auto_accepted": report.auto_accepted,
        "rejected": report.rejected,
        "failed": report.failed,
    }


def train_handler(job: JobRecord, services: Services) -> dict[str, JsonValue]:
    params = TrainJobParams.model_validate(job.params)
    task = get_task(params.task)
    imgsz = params.imgsz or task.imgsz
    champion, base_weights = _champion_weights(services, task)

    records = services.records.list()
    golden_ids = [r.id for r in records if r.golden]
    dataset_dir = services.work_dir / "dataset"
    manifest = export_dataset(
        records,
        services.store,
        dataset_dir,
        task,
        golden_ids=golden_ids,
        val_fraction=params.val_fraction,
        negative_repeat=params.negative_repeat,
    )

    train_params = TrainParams(
        epochs=params.epochs,
        imgsz=imgsz,
        batch=params.batch,
        device=params.device,
        seed=params.seed,
    )
    started = services.clock()

    def report(done: int, total: int) -> None:
        progress = JobProgress(
            stage="training",
            step=done,
            total=total,
            stage_started_at=started,
            updated_at=services.clock(),
        )
        services.jobs.save(job.model_copy(update={"progress": progress}))

    logger.info(
        "training on %d pictures per epoch, %d of them repeated not-front copies (%.0f%%)",
        manifest.training_size,
        manifest.negative_copies,
        100 * manifest.negative_share,
    )
    best = train_model(
        services.load_model(base_weights),
        dataset_dir / "data.yaml",
        services.work_dir / "runs",
        train_params,
        on_epoch=report,
    )

    candidate_metrics: Metrics | None = None
    gate: dict[str, JsonValue] = {"promote": False, "reasons": ["no golden set yet"]}
    if manifest.golden_version is not None:
        golden_yaml = dataset_dir / "golden.yaml"
        names = dict(enumerate(task.class_names))
        measure = _measurer(
            golden_yaml,
            names,
            imgsz,
            manifest.golden_version,
            manifest.counts["golden"],
            params.device,
        )
        candidate_metrics = measure(services.load_model(best))
        champion = _with_metrics_on(
            champion, services, base_weights, measure, manifest.golden_version
        )
        decision = decide(candidate_metrics, champion.metrics) if champion.metrics else None
        if decision is not None:
            gate = {"promote": decision.promote, "reasons": list(decision.reasons)}

    candidate = register_model(
        services.models,
        services.store,
        task=task,
        weights=best.read_bytes(),
        models_prefix=services.models_prefix,
        created_at=services.clock(),
        parent_id=champion.id,
        dataset_version=manifest.version,
        metrics=candidate_metrics,
    )
    result: dict[str, JsonValue] = {
        "model_id": candidate.id,
        "dataset_version": manifest.version,
        "golden_version": manifest.golden_version,
        "counts": dict(manifest.counts),
        "negative_copies": manifest.negative_copies,
        "training_size": manifest.training_size,
        "negative_share": round(manifest.negative_share, 3),
        "seed": params.seed,
        "map50_95": candidate_metrics.map50_95 if candidate_metrics else None,
        "gate": gate,
    }
    if params.auto_promote:
        promoted, reasons = _promote_by_itself(services, candidate)
        result["auto_promote"] = {"promoted": promoted, "reasons": reasons}
    return result


def _promote_by_itself(services: Services, candidate: ModelRecord) -> tuple[bool, list[JsonValue]]:
    """Choose the new model if it clears the stricter bar. It never fails the job."""
    if not model_type(candidate.task).auto_promote:
        return False, ["a person chooses this model"]
    try:
        decision = promote_if_better(
            services.models,
            candidate.id,
            now=services.clock(),
            by="run",
            config=AUTO_PROMOTE_GATE,
        )
    except (KeyError, ValueError) as error:
        logger.warning("could not choose %s by itself: %s", candidate.id, error)
        return False, [str(error)]
    return decision.promote, list(decision.reasons)


def _measurer(
    golden_yaml: Path,
    names: dict[int, str],
    imgsz: int,
    golden_version: str,
    images: int,
    device: str,
) -> Callable[[ValModel], Metrics]:
    def measure(model: ValModel) -> Metrics:
        return evaluate_model(
            model,
            golden_yaml,
            names,
            imgsz=imgsz,
            golden_version=golden_version,
            images=images,
            device=device,
        )

    return measure


def _with_metrics_on(
    champion: ModelRecord,
    services: Services,
    weights: Path,
    measure: Callable[[ValModel], Metrics],
    golden_version: str,
) -> ModelRecord:
    """Make sure the champion was measured on this exact golden set, measuring it if not."""
    if champion.metrics is not None and champion.metrics.golden_version == golden_version:
        return champion
    updated = champion.model_copy(update={"metrics": measure(services.load_model(weights))})
    services.models.save(updated)
    return updated


HANDLERS: dict[JobKind, Callable[[JobRecord, Services], dict[str, JsonValue]]] = {
    JobKind.INGEST: ingest_handler,
    JobKind.PRELABEL: prelabel_handler,
    JobKind.TRAIN: train_handler,
    JobKind.TIDY: tidy_handler,
    JobKind.TRAIN_OCR: train_ocr_handler,
}
