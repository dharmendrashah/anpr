"""Which gate software version each gate should run, as the owner chose it.

Publishing a version does not move any gate. A gate moves only when its own target says so: a
named version, or "follow stable", which means the one version the owner marked stable.
"""

from __future__ import annotations

from collections.abc import Iterable

from anpr_core.edge import ID_PATTERN
from anpr_core.releases import VERSION_PATTERN
from pydantic import BaseModel, Field


class SoftwareVersion(BaseModel):
    """A gate software version the owner has listed as available to install."""

    version: str = Field(pattern=VERSION_PATTERN)
    note: str = Field(default="", max_length=300)
    published_at: str
    stable_since: str | None = None  # set when the owner marks it stable


class UpdateTarget(BaseModel):
    """What one gate is asked to run. `id` is the device id."""

    id: str = Field(pattern=ID_PATTERN)
    target: str | None = Field(default=None, pattern=VERSION_PATTERN)
    follow_stable: bool = False
    updated_at: str


def stable_of(versions: Iterable[SoftwareVersion]) -> SoftwareVersion | None:
    """The version most recently marked stable."""
    marked = [v for v in versions if v.stable_since is not None]
    return max(marked, key=lambda v: str(v.stable_since), default=None)


def effective_target(target: UpdateTarget | None, stable: SoftwareVersion | None) -> str | None:
    """The version the gate is asked to run, or None when it is left as it is."""
    if target is None:
        return None
    if target.follow_stable:
        return stable.version if stable is not None else None
    return target.target
