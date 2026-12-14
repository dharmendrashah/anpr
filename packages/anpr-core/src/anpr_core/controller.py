"""The hardware controller of a gate: the barrier and the platform.

When the backend has confirmed a plate, the gate hands the vehicle to the controller. Where the
controller is and its token are kept on the hub; the gate pulls them. The token never leaves the
hub except to the gate that owns it, and the dashboard is never shown it again after saving.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

ADDRESS = r"^https?://[A-Za-z0-9.-]+(:\d{1,5})?$"  # no path: the gate adds /api/v1/vehicles

Side = Literal["LEFT", "RIGHT"]  # the side the vehicle arrives from


class ControllerLink(BaseModel):
    """What the gate needs. Kept on the device's record on the hub."""

    model_config = ConfigDict(extra="forbid")

    enabled: bool = False
    url: str = Field(pattern=ADDRESS, max_length=200)
    token: str = Field(min_length=1, max_length=300)
    side: Side


class ControllerView(BaseModel):
    """What the dashboard may see: everything but the token."""

    enabled: bool
    url: str
    side: Side


class ControllerSave(BaseModel):
    """A change from the dashboard. No token means keep the one already saved."""

    model_config = ConfigDict(extra="forbid")

    enabled: bool
    url: str = Field(pattern=ADDRESS, max_length=200)
    side: Side
    token: str | None = Field(default=None, min_length=1, max_length=300)

    @field_validator("url", mode="before")
    @classmethod
    def _address(cls, value: object) -> object:
        # People type "172.19.22.11:8080"; the gate needs the scheme and no trailing slash.
        if isinstance(value, str):
            text = value.strip().rstrip("/")
            return text if "://" in text else f"http://{text}"
        return value

    @field_validator("token", mode="before")
    @classmethod
    def _tidy(cls, value: object) -> object:
        # A pasted token often carries a newline; a blank box means "keep the saved one".
        if isinstance(value, str):
            return value.strip() or None
        return value


HandoverOutcome = Literal["sent", "refused", "not_sent"]


class HandoverReport(BaseModel):
    """How a pass went at the controller: kept on the pass, shown in the lists."""

    model_config = ConfigDict(extra="forbid")

    outcome: HandoverOutcome
    note: str = Field(default="", max_length=120)  # why it was refused or not sent


class ControllerWork(BaseModel):
    """The gate's answer from the hub: where to hand vehicles, or nothing."""

    controller: ControllerLink | None = None


def view_of(link: ControllerLink | None) -> ControllerView | None:
    if link is None:
        return None
    return ControllerView(enabled=link.enabled, url=link.url, side=link.side)
