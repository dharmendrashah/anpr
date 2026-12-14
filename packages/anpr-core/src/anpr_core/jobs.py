"""A unit of work the hub runs on a worker machine."""

from __future__ import annotations

from collections.abc import Iterable
from enum import Enum

from pydantic import BaseModel, ConfigDict, Field, JsonValue


class JobKind(str, Enum):
    INGEST = "ingest"  # add new images from storage
    PRELABEL = "prelabel"  # let the previous models propose boxes
    TRAIN = "train"  # fine-tune a detector from its champion
    TRAIN_OCR = "train_ocr"  # teach the plate reader from the typed plate numbers
    TRAIN_DIGITS = "train_digits"  # fine-tune the gates' digit reader from its chosen version
    TIDY = "tidy"  # apply the plate-on-truck rule to the stored proposals, no detection
    RESCORE = "rescore"  # measure existing versions of one model again on the golden set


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


TRAIN_KINDS = frozenset({JobKind.TRAIN, JobKind.TRAIN_OCR, JobKind.TRAIN_DIGITS})
# The runs that mark which checked pictures a model has seen. The digit reader's run is a
# fine-tune of one reader and leaves that count, and the finders' cooldown, alone.
CHECK_USING_KINDS = frozenset({JobKind.TRAIN, JobKind.TRAIN_OCR})


def newest_training_job(jobs: Iterable[JobRecord]) -> JobRecord | None:
    """The training job whose start decides which checks no run has seen yet.

    Only a running or succeeded `train` or `train_ocr` job counts: a queued or failed one trained
    on nothing, and a digit reader run does not decide what the finders have seen. "Newest" is by
    the time it started, else the time it was created.
    """
    counted = [
        j
        for j in jobs
        if j.kind in CHECK_USING_KINDS and j.status in (JobStatus.RUNNING, JobStatus.SUCCEEDED)
    ]
    return max(counted, key=lambda j: j.started_at or j.created_at, default=None)
