"""What each kind of job does. Each handler returns a small JSON result for the dashboard."""

from __future__ import annotations

import logging
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass
from pathlib import Path

from anpr_core.gate import AUTO_PROMOTE_GATE, Metrics
from anpr_core.job_params import (
    IngestParams,
    PrelabelParams,
    RescoreParams,
    TidyParams,
    TrainDigitsParams,
    TrainJobParams,
    TrainOcrParams,
)
from anpr_core.jobs import JobKind, JobProgress, JobRecord
from anpr_core.model_types import model_type
from anpr_core.models import ModelRecord
from anpr_core.ocr import (
    DIGITS_TASK,
    OCR_TASK,
    OcrBucket,
    OcrMetrics,
    Read,
    score_reads,
    split_plate,
)
from anpr_core.ports import Detector, JobRepository, ModelRepository, ObjectStore, RecordRepository
from anpr_core.registry import (
    champion_of,
    check_promotion,
    promote_if_better,
    register_model,
    register_ocr_model,
)
from anpr_core.tasks import TASKS, Task, get_task
from PIL import Image
from pydantic import JsonValue

from anpr_ml.composite import CompositeDetector
from anpr_ml.dataset import export_dataset
from anpr_ml.digit_engine import DigitEngine, DigitTrainParams
from anpr_ml.engine import TrainParams, ValModel, YoloModel, evaluate_model, train_model
from anpr_ml.ingest import ingest_images
from anpr_ml.ocr_dataset import OcrItem, export_ocr_dataset
from anpr_ml.ocr_engine import OcrEngine, OcrTrainParams
from anpr_ml.plate_groups import plate_group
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
    digits: DigitEngine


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


MIN_DIGITS = 3  # the gates' digit reader reads three to five digits
MAX_DIGITS = 5
SURE_ENOUGH = 0.9  # a device read is used as a label only when the chosen reader is this sure
GOLDEN_FOR_DIGITS = "digits-"


def _digit_item(item: OcrItem) -> OcrItem | None:
    """The plate with just its digits as the text, or None when the reader cannot read it."""
    digits = split_plate(item.text)[0]
    if not MIN_DIGITS <= len(digits) <= MAX_DIGITS:
        return None
    return item.model_copy(update={"text": digits})


def _digit_items(items: Sequence[OcrItem]) -> list[OcrItem]:
    return [kept for item in items if (kept := _digit_item(item)) is not None]


def _reader_weights(services: Services, model: ModelRecord) -> Path:
    path = services.work_dir / "weights" / f"{model.id}.pt"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(services.store.read_bytes(model.weights_uri))
    return path


def _digit_metrics(
    services: Services,
    weights: Path,
    golden: Sequence[OcrItem],
    root: Path,
    golden_version: str,
    device: str,
) -> OcrMetrics:
    """Digits exactly right on the golden plates. The letters are not read, so not scored."""
    predictions = services.digits.read(weights, [root / item.file for item in golden], device)
    reads = [
        Read(
            truth=item.text,
            text=prediction.text,
            confidence=prediction.confidence,
            edge_strength=item.edge_strength,
        )
        for item, prediction in zip(golden, predictions, strict=True)
    ]
    return score_reads(reads, golden_version).model_copy(update={"letters_exact": 0.0})


def _with_live(
    services: Services,
    weights: Path,
    metrics: OcrMetrics,
    live: Sequence[OcrItem],
    live_version: str | None,
    root: Path,
    device: str,
) -> OcrMetrics:
    """Add the exact share on the newest backend-confirmed passes. Unchanged when there are none."""
    if not live or live_version is None:
        return metrics
    predictions = services.digits.read(weights, [root / item.file for item in live], device)
    right = sum(p.text == item.text for item, p in zip(live, predictions, strict=True))
    return metrics.model_copy(
        update={
            "live_version": live_version,
            "live_images": len(live),
            "live_exact": right / len(live),
        }
    )


def _with_groups(
    services: Services,
    weights: Path,
    metrics: OcrMetrics,
    plates: Sequence[OcrItem],
    root: Path,
    device: str,
) -> OcrMetrics:
    """Add the exact share for each kind of plate, on plates the reader was never trained on."""
    if not plates:
        return metrics
    predictions = services.digits.read(weights, [root / item.file for item in plates], device)
    kinds: dict[str, list[bool]] = {}
    for item, prediction in zip(plates, predictions, strict=True):
        with Image.open(root / item.file) as picture:
            kinds.setdefault(plate_group(picture), []).append(prediction.text == item.text)
    return metrics.model_copy(
        update={
            "by_group": {
                name: OcrBucket(images=len(hits), exact=sum(hits) / len(hits))
                for name, hits in kinds.items()
            }
        }
    )


def _score_digits(
    services: Services,
    weights: Path,
    golden: Sequence[OcrItem],
    live: Sequence[OcrItem],
    live_version: str | None,
    root: Path,
    golden_version: str,
    device: str,
) -> OcrMetrics:
    """The golden score, the live score and the score by plate colour of one reader."""
    metrics = _digit_metrics(services, weights, golden, root, golden_version, device)
    metrics = _with_live(services, weights, metrics, live, live_version, root, device)
    return _with_groups(services, weights, metrics, [*golden, *live], root, device)


def train_digits_handler(job: JobRecord, services: Services) -> dict[str, JsonValue]:
    """Fine-tune the chosen digit reader, then measure it and the chosen one on the golden plates.

    The extra plates are the ones with backend-confirmed digits, and device reads that the chosen
    reader is sure of and agrees with. Golden, exam and validation pictures are never among them,
    nor are the newest backend-confirmed passes: those are a second test (the live set).
    """
    params = TrainDigitsParams.model_validate(job.params)
    chosen = champion_of(services.models, DIGITS_TASK)
    if chosen is None:
        raise JobError("the digit reader has no chosen version to start from")
    start = _reader_weights(services, chosen)
    root = services.work_dir / "digits"
    manifest = export_ocr_dataset(
        services.records.list(), services.store, root, val_fraction=params.val_fraction
    )
    typed = _digit_items(manifest.of_split("train"))
    if not typed:
        raise JobError("there are no typed plates with three to five digits to train on yet")
    extra = _digit_items(manifest.of_split("verified")) if params.weak_share > 0 else []
    device_reads = _digit_items(manifest.of_split("weak")) if params.weak_share > 0 else []
    agreed = _agreed(services, start, root, device_reads, params.device)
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

    weights = services.digits.train(
        start,
        root,
        typed,
        [*extra, *agreed],
        DigitTrainParams(
            epochs=params.epochs,
            batch=params.batch,
            device=params.device,
            seed=params.seed,
            learning_rate=params.learning_rate,
            augmentation=params.augmentation,
            weak_share=params.weak_share,
        ),
        report,
    )

    metrics: OcrMetrics | None = None
    golden = _digit_items(manifest.of_split("golden"))
    golden_version = f"{GOLDEN_FOR_DIGITS}{manifest.golden_version}"
    live = _digit_items(manifest.of_split("live"))
    if golden and manifest.golden_version is not None:
        metrics = _score_digits(
            services,
            weights,
            golden,
            live,
            manifest.live_version,
            root,
            golden_version,
            params.device,
        )
        if (
            chosen.ocr is None
            or chosen.ocr.golden_version != golden_version
            or chosen.ocr.live_version != metrics.live_version
            or not chosen.ocr.by_group
        ):
            chosen = chosen.model_copy(
                update={
                    "ocr": _score_digits(
                        services,
                        start,
                        golden,
                        live,
                        manifest.live_version,
                        root,
                        golden_version,
                        params.device,
                    )
                }
            )
            services.models.save(chosen)
    candidate = register_ocr_model(
        services.models,
        services.store,
        weights=weights.read_bytes(),
        models_prefix=services.models_prefix,
        created_at=services.clock(),
        dataset_version=manifest.version,
        ocr=metrics,
        parent_id=chosen.id,
        task_name=DIGITS_TASK,
    )
    decision = check_promotion(candidate, chosen)
    result: dict[str, JsonValue] = {
        "model_id": candidate.id,
        "dataset_version": manifest.version,
        "golden_version": golden_version if metrics else None,
        "counts": {
            **manifest.counts,
            "typed_for_digits": len(typed),
            "extra_for_digits": len(extra) + len(agreed),
            "golden_for_digits": len(golden),
            "live_for_digits": len(live),
        },
        "seed": params.seed,
        "gate": {"promote": decision.promote, "reasons": list(decision.reasons)},
    }
    if metrics is not None:
        result.update(
            exact=metrics.exact,
            sure_reads=metrics.sure_reads,
            sure_exact=metrics.sure_exact,
        )
        if chosen.ocr is not None:
            result["chosen_exact"] = chosen.ocr.exact
        if metrics.live_exact is not None:
            result["live_exact"] = metrics.live_exact
            if chosen.ocr is not None and chosen.ocr.live_exact is not None:
                result["chosen_live_exact"] = chosen.ocr.live_exact
    return result


def _agreed(
    services: Services, weights: Path, root: Path, reads: Sequence[OcrItem], device: str
) -> list[OcrItem]:
    """Device reads the chosen reader reads the same way and is sure about."""
    if not reads:
        return []
    predictions = services.digits.read(weights, [root / item.file for item in reads], device)
    return [
        item
        for item, prediction in zip(reads, predictions, strict=True)
        if prediction.text == item.text and prediction.confidence >= SURE_ENOUGH
    ]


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
            champion, services, base_weights, measure, manifest.golden_version, task.class_names
        )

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
    if candidate_metrics is not None:
        decision = check_promotion(candidate, champion)
        gate = {"promote": decision.promote, "reasons": list(decision.reasons)}
    result: dict[str, JsonValue] = {
        "model_id": candidate.id,
        "dataset_version": manifest.version,
        "golden_version": manifest.golden_version,
        "counts": dict(manifest.counts),
        "negative_copies": manifest.negative_copies,
        "left_out": dict(manifest.left_out),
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
    class_names: Iterable[str],
) -> ModelRecord:
    """Make sure the champion was measured on this exact golden set, measuring it if not.

    A chosen model that finds fewer kinds than the task (the one-class front finder) is not
    measured on the larger golden file: its old score stays, and the gate says the golden sets
    differ.
    """
    if champion.metrics is not None:
        if champion.metrics.golden_version == golden_version:
            return champion
        if champion.metrics.per_class_map50_95.keys() != set(class_names):
            logger.warning("%s finds fewer kinds than the task; not measured again", champion.id)
            return champion
    updated = champion.model_copy(update={"metrics": measure(services.load_model(weights))})
    services.models.save(updated)
    return updated


def _rescore_digits(
    services: Services, params: RescoreParams, targets: list[ModelRecord]
) -> dict[str, JsonValue]:
    root = services.work_dir / "digits"
    manifest = export_ocr_dataset(services.records.list(), services.store, root)
    golden = _digit_items(manifest.of_split("golden"))
    if not golden or manifest.golden_version is None:
        raise JobError("there are no golden plates with three to five digits to measure on")
    live = _digit_items(manifest.of_split("live"))
    golden_version = f"{GOLDEN_FOR_DIGITS}{manifest.golden_version}"
    done: list[JsonValue] = []
    for model in targets:
        ocr = _score_digits(
            services,
            _reader_weights(services, model),
            golden,
            live,
            manifest.live_version,
            root,
            golden_version,
            params.device,
        )
        _save_score(services, model.id, {"ocr": ocr})
        done.append(model.id)
    return {
        "rescored": done,
        "skipped": {},
        "golden_version": golden_version,
        "images": len(golden),
    }


def _rescore_finders(
    services: Services, params: RescoreParams, targets: list[ModelRecord]
) -> dict[str, JsonValue]:
    task = get_task(params.task)
    records = services.records.list()
    dataset_dir = services.work_dir / "dataset"
    manifest = export_dataset(
        records,
        services.store,
        dataset_dir,
        task,
        golden_ids=[r.id for r in records if r.golden],
    )
    if manifest.golden_version is None:
        raise JobError("there is no golden set to measure on")
    measure = _measurer(
        dataset_dir / "golden.yaml",
        dict(enumerate(task.class_names)),
        task.imgsz,
        manifest.golden_version,
        manifest.counts["golden"],
        params.device,
    )
    done: list[JsonValue] = []
    skipped: dict[str, JsonValue] = {}
    for model in targets:
        if model.metrics is not None and model.metrics.per_class_map50_95.keys() != set(
            task.class_names
        ):
            skipped[model.id] = "it finds fewer kinds than the golden set holds"
            continue
        path = services.work_dir / "weights" / f"{model.id}.pt"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(services.store.read_bytes(model.weights_uri))
        _save_score(services, model.id, {"metrics": measure(services.load_model(path))})
        done.append(model.id)
    return {
        "rescored": done,
        "skipped": skipped,
        "golden_version": manifest.golden_version,
        "images": manifest.counts["golden"],
    }


def _save_score(services: Services, model_id: str, score: dict[str, object]) -> None:
    """Write the new score on the record as it is now: a choice made meanwhile is kept."""
    current = services.models.get(model_id)
    if current is not None:
        services.models.save(current.model_copy(update=score))


def rescore_handler(job: JobRecord, services: Services) -> dict[str, JsonValue]:
    """Measure versions of one model again on the golden set as it is now. Changes no choice."""
    params = RescoreParams.model_validate(job.params)
    versions = services.models.list(params.task)
    targets = [m for m in versions if not params.model_ids or m.id in params.model_ids]
    if not targets:
        raise JobError(f"there is no version of {params.task!r} to measure")
    if params.task == DIGITS_TASK:
        return _rescore_digits(services, params, targets)
    return _rescore_finders(services, params, targets)


HANDLERS: dict[JobKind, Callable[[JobRecord, Services], dict[str, JsonValue]]] = {
    JobKind.INGEST: ingest_handler,
    JobKind.PRELABEL: prelabel_handler,
    JobKind.TRAIN: train_handler,
    JobKind.TIDY: tidy_handler,
    JobKind.TRAIN_OCR: train_ocr_handler,
    JobKind.TRAIN_DIGITS: train_digits_handler,
    JobKind.RESCORE: rescore_handler,
}
