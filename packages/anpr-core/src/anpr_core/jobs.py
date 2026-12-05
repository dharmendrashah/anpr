"""A unit of work the hub runs on a worker machine."""

from __future__ import annotations

from enum import Enum

from pydantic import BaseModel, ConfigDict, Field, JsonValue


class JobKind(str, Enum):
    INGEST = "ingest"  # add new images from storage
    PRELABEL = "prelabel"  # let the previous models propose boxes
    TRAIN = "train"  # fine-tune a detector from its champion
    TIDY = "tidy"  # apply the plate-on-truck rule to the stored proposals, no detection


class JobStatus(str, Enum):
    QUEUED = "queued"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"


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
