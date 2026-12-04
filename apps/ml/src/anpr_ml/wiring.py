"""Connect the jobs to the real cloud and YOLO. Covered by the real cloud run, not unit tests."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

from anpr_core.ports import Detector
from anpr_core.tasks import HUB_CLASSES, Task
from anpr_gcp.clients import create_object_store, create_repositories

from anpr_ml.engine import UltralyticsDetector, load_yolo
from anpr_ml.handlers import Services


@dataclass(frozen=True)
class CloudConfig:
    project: str = "lh-jss"
    database: str = "anpr-hub"
    bucket: str = "anpr-hub-lh-jss"
    work_dir: Path = Path("/tmp/anpr-work")


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _make_detector(task: Task, weights: Path, imgsz: int, device: str) -> Detector:
    class_ids = {0: HUB_CLASSES.id_of(task.class_name)}
    return UltralyticsDetector(load_yolo(weights), class_ids, imgsz=imgsz, device=device)


def build_cloud_services(config: CloudConfig) -> Services:
    records, models, jobs = create_repositories(config.project, config.database)
    return Services(
        store=create_object_store(config.project),
        records=records,
        models=models,
        jobs=jobs,
        clock=utc_now_iso,
        work_dir=config.work_dir,
        models_prefix=f"gs://{config.bucket}/models",
        make_detector=_make_detector,
        load_model=load_yolo,
    )
