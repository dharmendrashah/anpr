"""A trained model in the registry."""

from __future__ import annotations

from enum import Enum

from anpr_core.gate import Metrics
from anpr_core.ocr import OcrMetrics
from pydantic import BaseModel, ConfigDict


class ModelStatus(str, Enum):
    CANDIDATE = "candidate"  # trained, not yet allowed to replace the champion
    CHAMPION = "champion"  # the model currently in use for its task
    RETIRED = "retired"  # a former champion, kept so we can roll back


class ModelRecord(BaseModel):
    model_config = ConfigDict(frozen=True)

    id: str
    task: str
    parent_id: str | None  # the model it was fine-tuned from
    dataset_version: str | None
    weights_uri: str
    created_at: str  # ISO 8601, supplied by the caller so models stay free of the clock
    status: ModelStatus = ModelStatus.CANDIDATE
    metrics: Metrics | None = None  # detectors: measured on the golden set
    ocr: OcrMetrics | None = None  # the plate reader: measured on the typed golden plates
