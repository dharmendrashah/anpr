"""A trained model in the registry."""

from __future__ import annotations

from enum import Enum
from typing import Literal

from anpr_core.front_exam import FrontExamResult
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
    # The front finder scored against the gate champion on the exam, and what it was scored against
    # (for example `front-v1 vs truck_front-34e7fa900e`). A pass lets it ride to one pilot gate.
    front_exam: FrontExamResult | None = None
    front_exam_ref: str | None = None
    # When it was made the chosen model and by whom. Empty for models chosen before this was kept.
    promoted_at: str | None = None
    promoted_by: Literal["run", "person"] | None = None
