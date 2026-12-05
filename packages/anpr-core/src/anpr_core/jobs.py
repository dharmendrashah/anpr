"""A unit of work the hub runs on a worker machine."""

from __future__ import annotations

from enum import Enum

from pydantic import BaseModel, ConfigDict, Field, JsonValue


class JobKind(str, Enum):
    INGEST = "ingest"  # add new images from storage
    PRELABEL = "prelabel"  # let the previous models propose boxes
    TRAIN = "train"  # fine-tune a detector from its champion
    TRAIN_OCR = "train_ocr"  # teach the plate reader from the typed plate numbers
    TIDY = "tidy"  # apply the plate-on-truck rule to the stored proposals, no detection


class JobStatus(str, Enum):
    QUEUED = "queued"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"


class JobProgress(BaseModel):
    """Where a running job is, so the dashboard can show a bar and estimate the finish time."""

    model_config = ConfigDict(frozen=True)

    stage: str  # for example "training"
    step: int = Field(ge=0)  # steps done (epochs finished)
    total: int = Field(ge=1)
    stage_started_at: str  # ISO time the stage began; with `updated_at` it gives the pace
    updated_at: str


class JobRecord(BaseModel):
    """`params` is checked against the kind's parameter model by whoever runs the job."""

    model_config = ConfigDict(frozen=True)

    id: str
    kind: JobKind
    params: dict[str, JsonValue] = Field(default_factory=dict)
    status: JobStatus = JobStatus.QUEUED
    created_at: str
    started_at: str | None = None
    finished_at: str | None = None
    message: str = ""
    result: dict[str, JsonValue] = Field(default_factory=dict)
    progress: JobProgress | None = None
    # A spot machine can be reclaimed while it works; the hub then starts the job again.
    attempts: int = Field(default=1, ge=1)
    launched_at: str | None = None  # when the current worker machine was asked for
