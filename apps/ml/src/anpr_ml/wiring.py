"""Connect the jobs to the real cloud and YOLO. Covered by the real cloud run, not unit tests."""

from __future__ import annotations

import importlib
import os
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

from anpr_core.ports import Detector
from anpr_core.tasks import Task
from anpr_gcp.clients import create_object_store, create_repositories
from anpr_gcp.compute import VmLauncher
from anpr_gcp.launch import Launcher

from anpr_ml.digit_engine import DigitEngine, DigitTrainParams
from anpr_ml.engine import UltralyticsDetector, load_yolo
from anpr_ml.handlers import Services
from anpr_ml.ocr_dataset import OcrItem
from anpr_ml.ocr_engine import OcrEngine, OcrPrediction, OcrTrainParams


@dataclass(frozen=True)
class CloudConfig:
    project: str = "lh-jss"
    database: str = "anpr-hub"
    bucket: str = "anpr-hub-lh-jss"
    work_dir: Path = Path("/tmp/anpr-work")


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _make_detector(task: Task, weights: Path, imgsz: int, device: str) -> Detector:
    return UltralyticsDetector(load_yolo(weights), task.model_classes, imgsz=imgsz, device=device)


def _local_credentials() -> object | None:
    """On a laptop, `ANPR_GCP_TOKEN` (from `gcloud auth print-access-token`) is used.

    On Google Cloud this returns None and the machine's own service account is used.
    """
    token = os.environ.get("ANPR_GCP_TOKEN")
    if not token:
        return None
    module = importlib.import_module("google.oauth2.credentials")
    credentials: object = module.Credentials(token=token)
    return credentials


class _LazyOcr:
    """The PyTorch reader, loaded on first use so commands that need no GPU work without PyTorch."""

    def _engine(self) -> OcrEngine:
        module = importlib.import_module("anpr_ml.torch_ocr")
        engine: OcrEngine = module.TorchOcr()
        return engine

    def train(
        self,
        root: Path,
        train: Sequence[OcrItem],
        val: Sequence[OcrItem],
        params: OcrTrainParams,
        on_epoch: Callable[[int, int], None] | None = None,
        weak: Sequence[OcrItem] = (),
    ) -> Path:
        return self._engine().train(root, train, val, params, on_epoch, weak)

    def read(self, weights: Path, files: Sequence[Path], device: str) -> list[OcrPrediction]:
        return self._engine().read(weights, files, device)


class _LazyDigits:
    """The PyTorch digit reader, loaded on first use like the plate reader."""

    def _engine(self) -> DigitEngine:
        module = importlib.import_module("anpr_ml.torch_digits")
        engine: DigitEngine = module.TorchDigits()
        return engine

    def train(
        self,
        start: Path,
        root: Path,
        typed: Sequence[OcrItem],
        extra: Sequence[OcrItem],
        params: DigitTrainParams,
        on_epoch: Callable[[int, int], None] | None = None,
    ) -> Path:
        return self._engine().train(start, root, typed, extra, params, on_epoch)

    def read(self, weights: Path, files: Sequence[Path], device: str) -> list[OcrPrediction]:
        return self._engine().read(weights, files, device)


def build_cloud_services(config: CloudConfig) -> Services:
    credentials = _local_credentials()
    records, models, jobs = create_repositories(config.project, config.database, credentials)
    return Services(
        store=create_object_store(config.project, credentials),
        records=records,
        models=models,
        jobs=jobs,
        clock=utc_now_iso,
        work_dir=config.work_dir,
        models_prefix=f"gs://{config.bucket}/models",
        make_detector=_make_detector,
        load_model=load_yolo,
        ocr=_LazyOcr(),
        digits=_LazyDigits(),
    )


def build_cloud_launcher() -> Launcher:
    """A launcher that calls Compute Engine as the local token or the machine's own account."""
    session_module = importlib.import_module("google.auth.transport.requests")
    credentials = _local_credentials()
    if credentials is None:
        auth = importlib.import_module("google.auth")
        credentials, _ = auth.default(scopes=["https://www.googleapis.com/auth/cloud-platform"])
    return VmLauncher(session_module.AuthorizedSession(credentials))
