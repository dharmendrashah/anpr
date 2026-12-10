"""Camera picture settings as numbered versions, changed from the hub and done by a gate.

The hub cannot reach the cameras, only the gate can. So the hub keeps the wanted settings as a new
version in state `pending`, the gate applies it and reports, and the hub marks it `applied` or
`failed`. Version 0 is the camera as the gate first found it, and is what "reset" goes back to.
These are pure rules: no storage and no network here.
"""

from __future__ import annotations

from datetime import timedelta
from enum import Enum
from typing import Literal

from anpr_core.camera_schedule import CameraSchedule
from anpr_core.edge import parse_time
from anpr_core.site import Site
from pydantic import BaseModel, ConfigDict, Field

PENDING_FOR = timedelta(seconds=60)  # the gate must pick a change up and report within this time
MAX_VERSIONS = 500
MAX_SWITCHES = 50
MIN_CONTROL_SOFTWARE = (1, 1, 0)  # the first gate release that can carry out camera changes

SHUTTER = (30, 100_000)  # 250 means 1/250 s
GAIN = (0, 100)
LEVEL = (0, 255)
BITRATE = (256, 16_384)  # Kbps, main stream
LIMITS: dict[str, tuple[int, int]] = {
    "shutter": SHUTTER,
    "gain": GAIN,
    "noise_2d": LEVEL,
    "noise_3d": LEVEL,
    "sharpness": LEVEL,
    "bitrate": BITRATE,
}


class CameraProfile(BaseModel):
    """Settings wanted. Anything left out is not touched."""

    model_config = ConfigDict(extra="forbid")

    exposure_mode: Literal["automatic", "manual"] | None = None
    shutter: int | None = Field(default=None, ge=SHUTTER[0], le=SHUTTER[1])
    gain: int | None = Field(default=None, ge=GAIN[0], le=GAIN[1])
    noise_2d: int | None = Field(default=None, ge=LEVEL[0], le=LEVEL[1])
    noise_3d: int | None = Field(default=None, ge=LEVEL[0], le=LEVEL[1])
    sharpness: int | None = Field(default=None, ge=LEVEL[0], le=LEVEL[1])
    bitrate: int | None = Field(default=None, ge=BITRATE[0], le=BITRATE[1])


class CameraValues(BaseModel):
    """The whole set of settings this tool manages. A version is always a whole set."""

    model_config = ConfigDict(extra="forbid")

    exposure_mode: Literal["automatic", "manual"]
    shutter: int = Field(ge=SHUTTER[0], le=SHUTTER[1])
    gain: int = Field(ge=GAIN[0], le=GAIN[1])
    noise_2d: int = Field(ge=LEVEL[0], le=LEVEL[1])
    noise_3d: int = Field(ge=LEVEL[0], le=LEVEL[1])
    sharpness: int = Field(ge=LEVEL[0], le=LEVEL[1])
    bitrate: int = Field(ge=BITRATE[0], le=BITRATE[1])


class VersionState(str, Enum):
    PENDING = "pending"  # saved on the hub, the gate has not reported yet
    APPLIED = "applied"  # the gate changed the camera and read the values back
    FAILED = "failed"  # the camera was left as it was; `error` says why


class VersionRef(BaseModel):
    model_config = ConfigDict(extra="forbid")

    device_id: str
    camera_id: str
    version: int = Field(ge=0)


class CameraVersion(BaseModel):
    model_config = ConfigDict(extra="forbid")

    version: int = Field(ge=0)
    values: CameraValues
    note: str = Field(default="", max_length=200)
    created_by: str = Field(max_length=64)
    created_at: str
    copied_from: VersionRef | None = None
    state: VersionState
    error: str | None = Field(default=None, max_length=300)
    applied_at: str | None = None
    expires_at: str | None = None  # only while pending


CAMERA_ID_PATTERN = r"^[A-Za-z0-9_.-]{1,64}$"


class PendingChange(BaseModel):
    version: int
    values: CameraValues
    expires_at: str


class CameraWorkItem(BaseModel):
    """What the gate needs to know about one camera: the active version, and any change to make."""

    camera_id: str
    active_version: int | None
    drift: list[str]
    pending: PendingChange | None
    schedule: CameraSchedule = Field(default_factory=CameraSchedule)
    site: Site | None = None
    scheduled_values: dict[int, CameraValues] = Field(default_factory=dict)  # what each row needs


class CameraWork(BaseModel):
    cameras: list[CameraWorkItem]


class Applied(BaseModel):
    model_config = ConfigDict(extra="forbid")

    version: int = Field(ge=0)
    ok: bool
    scheduled: bool = False  # the schedule switched to an existing version; nothing was pending
    error: str | None = Field(default=None, max_length=300)


class CameraReport(BaseModel):
    """What a gate saw on one camera, and the outcome of a change it was asked to make."""

    model_config = ConfigDict(extra="forbid")

    camera_id: str = Field(pattern=CAMERA_ID_PATTERN)
    reachable: bool
    controllable: bool = True
    error: str | None = Field(default=None, max_length=300)
    observed: CameraValues | None = None
    applied: Applied | None = None


class Switch(BaseModel):
    """The schedule moved the camera to an existing version, or tried and failed."""

    model_config = ConfigDict(extra="forbid")

    version: int = Field(ge=0)
    at: str
    ok: bool
    error: str | None = Field(default=None, max_length=300)


class Conflict(Exception):
    """The request is fine, but the camera is in a state that does not allow it now."""


def differences(wanted: CameraValues, found: CameraValues) -> list[str]:
    """The names of the settings whose values differ."""
    a, b = wanted.model_dump(), found.model_dump()
    return [name for name in a if a[name] != b[name]]


def control_id(device_id: str, camera_id: str) -> str:
    return f"{device_id}__{camera_id}"


def supports_control(software_version: str | None) -> bool:
    """Whether a gate's software is new enough to carry out camera changes."""
    parts: list[int] = []
    for piece in (software_version or "").split("-")[0].split("."):
        if not piece.isdigit():
            return False
        parts.append(int(piece))
    return tuple(parts) >= MIN_CONTROL_SOFTWARE


class CameraControl(BaseModel):
    """Everything the hub knows about one camera's settings. Changes return a new object."""

    model_config = ConfigDict(extra="forbid")

    device_id: str
    camera_id: str
    versions: list[CameraVersion] = Field(default_factory=list)
    active_version: int | None = None  # the last version the gate confirmed on the camera
    controllable: bool = True  # false for a recording or a folder of pictures
    reachable: bool | None = None
    last_error: str | None = Field(default=None, max_length=300)
    last_read_at: str | None = None
    last_values: CameraValues | None = None
    drift: list[str] = Field(default_factory=list)  # settings changed outside the hub
    schedule: CameraSchedule = Field(default_factory=CameraSchedule)
    switches: list[Switch] = Field(default_factory=list)  # newest last, the last few kept

    @property
    def id(self) -> str:
        return control_id(self.device_id, self.camera_id)

    def get(self, version: int) -> CameraVersion | None:
        return next((v for v in self.versions if v.version == version), None)

    def active(self) -> CameraVersion | None:
        return None if self.active_version is None else self.get(self.active_version)

    def pending(self) -> CameraVersion | None:
        return next((v for v in self.versions if v.state is VersionState.PENDING), None)

    def expire(self, now: str) -> CameraControl:
        """A change the gate did not report on in time becomes a failure, so nothing hangs."""
        late = self.pending()
        if late is None or late.expires_at is None or parse_time(now) < parse_time(late.expires_at):
            return self
        failed = late.model_copy(
            update={
                "state": VersionState.FAILED,
                "error": "The gate did not answer in time. The camera was not changed.",
                "expires_at": None,
            }
        )
        return self._replace(failed)

    def propose(
        self,
        values: CameraValues,
        *,
        note: str,
        by: str,
        now: str,
        base_version: int | None = None,
        copied_from: VersionRef | None = None,
    ) -> CameraControl:
        """Add a new pending version. The camera is not changed until the gate reports."""
        current = self.expire(now)
        if not current.controllable:
            raise ValueError("This camera cannot be controlled from here")
        active = current.active()
        if active is None:
            raise Conflict("The gate has not read this camera yet")
        if current.reachable is False:
            raise Conflict(f"The camera is not reachable: {current.last_error or 'no answer'}")
        if current.pending() is not None:
            raise Conflict("A change is still being applied to this camera")
        if base_version is not None and base_version != current.active_version:
            raise Conflict(
                f"This camera changed to v{current.active_version} while you were editing"
            )
        if not differences(values, active.values):
            raise ValueError(
                f"Nothing changed: the camera already has these settings (v{active.version})"
            )
        if len(current.versions) >= MAX_VERSIONS:
            raise ValueError(f"At most {MAX_VERSIONS} versions are kept per camera")
        made = CameraVersion(
            version=max(v.version for v in current.versions) + 1,
            values=values,
            note=note,
            created_by=by,
            created_at=now,
            copied_from=copied_from,
            state=VersionState.PENDING,
            expires_at=(parse_time(now) + PENDING_FOR).strftime("%Y-%m-%dT%H:%M:%SZ"),
        )
        return current.model_copy(update={"versions": [*current.versions, made]})

    def report(
        self,
        version: int,
        *,
        ok: bool,
        error: str | None,
        now: str,
    ) -> CameraControl:
        """The gate's outcome for a change. A report for anything not pending is ignored."""
        found = self.get(version)
        if found is None or found.state is not VersionState.PENDING:
            return self
        if ok:
            done = found.model_copy(
                update={"state": VersionState.APPLIED, "applied_at": now, "expires_at": None}
            )
            return self._replace(done).model_copy(update={"active_version": version})
        failed = found.model_copy(
            update={
                "state": VersionState.FAILED,
                "error": (error or "The camera did not keep the change")[:300],
                "expires_at": None,
            }
        )
        return self._replace(failed)

    def switch(self, version: int, *, ok: bool, error: str | None, now: str) -> CameraControl:
        """The gate's outcome for a scheduled move to an existing version."""
        found = self.get(version)
        if found is None or found.state is not VersionState.APPLIED or self.pending() is not None:
            return self
        made = Switch(
            version=version, at=now, ok=ok, error=None if ok else (error or "failed")[:300]
        )
        kept = [*self.switches, made][-MAX_SWITCHES:]
        return self.model_copy(
            update={"switches": kept, "active_version": version if ok else self.active_version}
        )

    def observe(
        self,
        values: CameraValues | None,
        *,
        reachable: bool,
        error: str | None,
        controllable: bool,
        now: str,
        by: str = "gate",
    ) -> CameraControl:
        """What the gate read from the camera. The first good read becomes version 0."""
        changes: dict[str, object] = {
            "controllable": controllable,
            "reachable": reachable,
            "last_error": None if reachable else (error or "no answer")[:300],
        }
        versions = list(self.versions)
        active_version = self.active_version
        if values is not None:
            changes["last_values"] = values
            changes["last_read_at"] = now
            if not versions:
                versions.append(
                    CameraVersion(
                        version=0,
                        values=values,
                        note="As found",
                        created_by=by,
                        created_at=now,
                        state=VersionState.APPLIED,
                        applied_at=now,
                    )
                )
                active_version = 0
        updated = self.model_copy(
            update={**changes, "versions": versions, "active_version": active_version}
        )
        active = updated.active()
        if values is None or active is None or updated.pending() is not None:
            return updated  # nothing to compare yet: the drift stays as it was
        return updated.model_copy(update={"drift": differences(active.values, values)})

    def _replace(self, version: CameraVersion) -> CameraControl:
        return self.model_copy(
            update={
                "versions": [version if v.version == version.version else v for v in self.versions]
            }
        )
