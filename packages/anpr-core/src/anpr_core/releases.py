"""Releases: a named, versioned set of models that every gate device should run.

A release bundles one model for each task the gate uses. Gate devices download the current
release themselves, so a better model reaches the gates without building a new Docker image.

Versions are `MAJOR.MINOR.PATCH`, independent of the software version of the gate container.
A new set of models is a MINOR step, a re-release with a small change a PATCH, and a change in
the *shape* of the bundle (a new task) a MAJOR. Each model keeps its content id, so a release
lists exactly which weights it contains.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from enum import Enum

from anpr_core.model_types import MODEL_TYPES
from pydantic import BaseModel, ConfigDict, Field, field_validator

# What a gate needs to judge one vehicle: find its front, find the plate, read the digits.
BUNDLE_TASKS = tuple(t.task for t in MODEL_TYPES if t.in_bundle)
VERSION_PATTERN = r"^(0|[1-9][0-9]{0,3})\.(0|[1-9][0-9]{0,3})\.(0|[1-9][0-9]{0,3})$"
_VERSION = re.compile(VERSION_PATTERN)


def version_key(version: str) -> tuple[int, int, int]:
    match = _VERSION.fullmatch(version)
    if match is None:
        raise ValueError(f"{version!r} is not a version like 1.4.2")
    major, minor, patch = match.groups()
    return int(major), int(minor), int(patch)


class ReleaseStatus(str, Enum):
    DRAFT = "draft"  # put together, not yet offered to the gates
    RELEASED = "released"  # gates download and run it
    WITHDRAWN = "withdrawn"  # taken back: the gates go back to the previous release


class ReleasedModel(BaseModel):
    model_config = ConfigDict(frozen=True)

    model_id: str
    weights_uri: str  # where the hub keeps the file; never sent to a device
    sha256: str = Field(pattern=r"^[0-9a-f]{64}$")  # the device checks the download against it
    size_bytes: int = Field(gt=0)


class Release(BaseModel):
    model_config = ConfigDict(validate_assignment=True)

    version: str = Field(pattern=VERSION_PATTERN)
    notes: str = Field(default="", max_length=1000)
    models: dict[str, ReleasedModel]
    # Device ids this release is for. Empty: every gate. One id: a pilot, which that gate runs
    # instead of the fleet release until the pilot is withdrawn.
    pinned_to: list[str] = Field(default_factory=list, max_length=1)
    status: ReleaseStatus = ReleaseStatus.DRAFT
    created_at: str
    released_at: str | None = None
    withdrawn_at: str | None = None

    @field_validator("models")
    @classmethod
    def _one_model_per_task(cls, models: dict[str, ReleasedModel]) -> dict[str, ReleasedModel]:
        if set(models) != set(BUNDLE_TASKS):
            raise ValueError(f"a release needs exactly one model for each of {list(BUNDLE_TASKS)}")
        return models


def _newest_released(releases: Iterable[Release]) -> Release | None:
    released = [r for r in releases if r.status is ReleaseStatus.RELEASED and r.released_at]
    if not released:
        return None
    return max(released, key=lambda r: (r.released_at or "", version_key(r.version)))


def current_release(releases: Iterable[Release]) -> Release | None:
    """The release the fleet should run: the most recently released one that is not withdrawn.

    Withdrawing the newest release therefore sends the gates back to the one before it. A pilot
    (a release pinned to one gate) is never the fleet release.
    """
    return _newest_released(r for r in releases if not r.pinned_to)


def release_for(releases: Iterable[Release], device_id: str) -> Release | None:
    """The release one gate should run: its own pilot if it has one, else the fleet release."""
    everything = list(releases)
    pilot = _newest_released(r for r in everything if device_id in r.pinned_to)
    return pilot or current_release(everything)


def newest_version(releases: Iterable[Release]) -> str | None:
    versions = [r.version for r in releases]
    return max(versions, key=version_key) if versions else None


# --- what a device is told: the files, how to check them, and a short-lived link to each -------


class OfferedModel(BaseModel):
    model_config = ConfigDict(extra="forbid")

    model_id: str
    sha256: str
    size_bytes: int
    url: str


class ReleaseOffer(BaseModel):
    model_config = ConfigDict(extra="forbid")

    version: str
    notes: str = ""
    models: dict[str, OfferedModel]


class OfferResponse(BaseModel):
    release: ReleaseOffer | None
