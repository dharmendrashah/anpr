"""Change the picture settings of the gate cameras from the dashboard.

The hub keeps each camera's settings as numbered versions (see `anpr_core.camera_control`). A save
makes a pending version; the gate, which can reach the camera, polls for it, applies it, reads the
camera back and reports. The camera login never comes here: the gate has it already.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass

from anpr_core.camera_control import (
    LIMITS,
    RANGE_SETTINGS,
    CameraControl,
    CameraReport,
    CameraValues,
    CameraVersion,
    CameraWork,
    CameraWorkItem,
    Conflict,
    PendingChange,
    SnapshotJob,
    Switch,
    VersionRef,
    VersionState,
    supports_control,
    supports_range,
    supports_snapshot,
)
from anpr_core.camera_schedule import CameraSchedule, has_place, missing_place
from anpr_core.edge import EdgeDevice
from anpr_core.ports import (
    CameraControlRepository,
    EdgeDeviceRepository,
    UploadSigner,
    UrlSigner,
)
from anpr_hub.http import HttpError, Request, Response
from pydantic import BaseModel, ConfigDict, Field

_Route = tuple[str, re.Pattern[str], Callable[..., Response], str]

CAMERA_ID = r"[A-Za-z0-9_.-]{1,64}"
IMAGE_TYPE = "image/jpeg"
ADMIN = "admin"  # the hub has one login today, so every change is by the admin


class Limit(BaseModel):
    min: int
    max: int


class CameraSave(BaseModel):
    model_config = ConfigDict(extra="forbid")

    values: CameraValues
    note: str = Field(default="", max_length=200)
    base_version: int | None = Field(default=None, ge=0)  # the version the person started from


class CameraReset(BaseModel):
    model_config = ConfigDict(extra="forbid")

    note: str = Field(default="", max_length=200)


class CameraCopy(BaseModel):
    model_config = ConfigDict(extra="forbid")

    from_device: str = Field(min_length=1, max_length=64)
    from_camera: str = Field(pattern=f"^{CAMERA_ID}$")
    from_version: int = Field(ge=0)
    note: str = Field(default="", max_length=200)


class CameraRow(BaseModel):
    device_id: str
    gate: str
    camera_id: str
    status: str  # see `_status`
    active_version: int | None
    pending_version: int | None
    drift: list[str]
    reachable: bool | None
    last_error: str | None
    last_change_at: str | None
    last_change_by: str | None
    last_change_note: str


class CameraPage(BaseModel):
    items: list[CameraRow]


class SnapshotView(BaseModel):
    taken_at: str
    settings_version: int | None  # what the camera had when the picture was taken
    error: str | None
    url: str | None  # a short-lived link to open the picture


class CameraDetail(BaseModel):
    camera: CameraRow
    active: CameraValues | None
    last_read: CameraValues | None
    versions: list[CameraVersion]  # newest first
    schedule: CameraSchedule
    switches: list[Switch]  # newest first
    has_place: bool  # whether sunrise and sunset can be used
    snapshot: SnapshotView | None
    snapshot_waiting: bool  # a picture was asked for and has not arrived yet
    limits: dict[str, Limit]


def _status(control: CameraControl | None, device: EdgeDevice) -> str:
    if not supports_control(device.software_version):
        return "update_gate"
    if control is None or control.active() is None:
        return "waiting"
    if not control.controllable:
        return "no_control"
    if control.pending() is not None:
        return "applying"
    if control.reachable is False:
        return "unreachable"
    if control.drift:
        return "drift"
    if max(control.versions, key=lambda v: v.version).state is VersionState.FAILED:
        return "failed"
    return "applied"


@dataclass
class CameraService:
    devices: EdgeDeviceRepository
    controls: CameraControlRepository
    clock: Callable[[], str]
    upload_signer: UploadSigner
    url_signer: UrlSigner
    bucket: str

    def routes(self) -> list[_Route]:
        device = r"(?P<device_id>[A-Za-z0-9_-]{1,64})"
        camera = rf"(?P<camera_id>{CAMERA_ID})"
        base = rf"/api/edge/devices/{device}/cameras/{camera}/settings"
        return [
            ("GET", re.compile(r"/api/edge/camera-work"), self._work, "device"),
            ("POST", re.compile(r"/api/edge/camera-report"), self._report, "device"),
            ("GET", re.compile(r"/api/edge/cameras"), self._list, "admin"),
            ("GET", re.compile(base), self._detail, "admin"),
            ("POST", re.compile(base), self._save, "admin"),
            (
                "PUT",
                re.compile(rf"/api/edge/devices/{device}/cameras/{camera}/schedule"),
                self._schedule,
                "admin",
            ),
            (
                "POST",
                re.compile(rf"/api/edge/devices/{device}/cameras/{camera}/snapshot"),
                self._ask_snapshot,
                "admin",
            ),
            ("POST", re.compile(base + r"/reset"), self._reset, "admin"),
            ("POST", re.compile(base + r"/copy"), self._copy, "admin"),
        ]

    # --- the gate's calls ---------------------------------------------------------------

    def _work(self, request: Request, device: EdgeDevice) -> Response:
        now = self.clock()
        items = []
        for stored in self.controls.list_for_device(device.id):
            control = self._expired(stored, now)
            items.append(self._item(control, device, now))
        return Response(200, CameraWork(cameras=items).model_dump(mode="json"))

    def _report(self, request: Request, device: EdgeDevice) -> Response:
        body = CameraReport.model_validate(request.body)
        now = self.clock()
        stored = self.controls.get(device.id, body.camera_id)
        control = stored or CameraControl(device_id=device.id, camera_id=body.camera_id)
        control = self._expired(control, now)
        if body.applied is not None and body.applied.scheduled:
            control = control.switch(
                body.applied.version, ok=body.applied.ok, error=body.applied.error, now=now
            )
        elif body.applied is not None:
            control = control.report(
                body.applied.version, ok=body.applied.ok, error=body.applied.error, now=now
            )
        control = control.observe(
            body.observed,
            reachable=body.reachable,
            error=body.error,
            controllable=body.controllable,
            now=now,
        )
        if body.snapshot is not None:
            control = control.take_snapshot(ok=body.snapshot.ok, error=body.snapshot.error, now=now)
        self.controls.save(control)
        return Response(200, self._item(control, device, now).model_dump(mode="json"))

    def _expired(self, control: CameraControl, now: str) -> CameraControl:
        checked = control.expire(now)
        if checked != control:
            self.controls.save(checked)
        return checked

    def _snapshot_uri(self, device_id: str, camera_id: str) -> str:
        return f"gs://{self.bucket}/camera-snapshots/{device_id}/{camera_id}.jpg"

    def _item(self, control: CameraControl, device: EdgeDevice, now: str) -> CameraWorkItem:
        waiting = control.pending()
        job = None
        if control.snapshot_waiting(now):
            uri = self._snapshot_uri(control.device_id, control.camera_id)
            job = SnapshotJob(upload_url=self.upload_signer.sign_upload(uri, IMAGE_TYPE))
        return CameraWorkItem(
            camera_id=control.camera_id,
            active_version=control.active_version,
            drift=control.drift,
            pending=None
            if waiting is None or waiting.expires_at is None
            else PendingChange(
                version=waiting.version, values=waiting.values, expires_at=waiting.expires_at
            ),
            schedule=control.schedule,
            site=device.site,
            scheduled_values={
                row.version: found.values
                for row in control.schedule.rows
                if (found := control.get(row.version)) is not None
            },
            snapshot=job,
        )

    # --- the dashboard's calls ----------------------------------------------------------

    def _device(self, device_id: str) -> EdgeDevice:
        device = self.devices.get(device_id)
        if device is None:
            raise HttpError(404, f"unknown gate {device_id!r}")
        return device

    def _control(self, device_id: str, camera_id: str) -> CameraControl:
        control = self.controls.get(device_id, camera_id)
        if control is None:
            raise HttpError(404, "the gate has not read this camera yet")
        return self._expired(control, self.clock())

    def _row(self, device: EdgeDevice, camera_id: str, control: CameraControl | None) -> CameraRow:
        shown = None if control is None else control.active()
        waiting = None if control is None else control.pending()
        return CameraRow(
            device_id=device.id,
            gate=device.gate,
            camera_id=camera_id,
            status=_status(control, device),
            active_version=None if control is None else control.active_version,
            pending_version=None if waiting is None else waiting.version,
            drift=[] if control is None else control.drift,
            reachable=None if control is None else control.reachable,
            last_error=None if control is None else control.last_error,
            last_change_at=None if shown is None else (shown.applied_at or shown.created_at),
            last_change_by=None if shown is None else shown.created_by,
            last_change_note="" if shown is None else shown.note,
        )

    def _list(self, request: Request) -> Response:
        now = self.clock()
        stored = {c.id: self._expired(c, now) for c in self.controls.list()}
        rows: list[CameraRow] = []
        for device in self.devices.list():
            names = {
                *device.camera_status,
                *(c.camera_id for c in stored.values() if c.device_id == device.id),
            }
            for camera_id in sorted(names):
                control = stored.get(f"{device.id}__{camera_id}")
                rows.append(self._row(device, camera_id, control))
        return Response(200, CameraPage(items=rows).model_dump(mode="json"))

    def _detail_of(self, device_id: str, camera_id: str, control: CameraControl) -> Response:
        device = self._device(device_id)
        active = control.active()
        detail = CameraDetail(
            camera=self._row(device, camera_id, control),
            active=None if active is None else active.values,
            last_read=control.last_values,
            versions=sorted(control.versions, key=lambda v: v.version, reverse=True),
            schedule=control.schedule,
            switches=list(reversed(control.switches)),
            has_place=has_place(device.site),
            snapshot=self._snapshot_view(control),
            snapshot_waiting=control.snapshot_waiting(self.clock()),
            limits={name: Limit(min=low, max=high) for name, (low, high) in LIMITS.items()},
        )
        return Response(200, detail.model_dump(mode="json"))

    def _snapshot_view(self, control: CameraControl) -> SnapshotView | None:
        shot = control.snapshot
        if shot is None:
            return None
        link = None
        if shot.error is None:
            link = self.url_signer.sign(self._snapshot_uri(control.device_id, control.camera_id))
        return SnapshotView(
            taken_at=shot.taken_at,
            settings_version=shot.settings_version,
            error=shot.error,
            url=link,
        )

    def _ask_snapshot(self, request: Request, device_id: str, camera_id: str) -> Response:
        device = self._device(device_id)
        if not supports_snapshot(device.software_version):
            raise HttpError(409, "Update the gate software to take pictures from the dashboard")
        control = self._control(device_id, camera_id)
        if not control.controllable:
            raise HttpError(409, "This is not a live camera")
        if control.snapshot_waiting(self.clock()):
            return self._detail_of(device_id, camera_id, control)
        asked = control.want_snapshot(self.clock())
        self.controls.save(asked)
        return Response(202, self._detail_of(device_id, camera_id, asked).body)

    def _detail(self, request: Request, device_id: str, camera_id: str) -> Response:
        self._device(device_id)
        return self._detail_of(device_id, camera_id, self._control(device_id, camera_id))

    def _change(
        self,
        device_id: str,
        camera_id: str,
        values: CameraValues,
        *,
        note: str,
        base_version: int | None = None,
        copied_from: VersionRef | None = None,
    ) -> Response:
        device = self._device(device_id)
        if not supports_control(device.software_version):
            raise HttpError(409, "Update the gate software to change camera settings")
        if not supports_range(device.software_version) and any(
            getattr(values, name) is not None for name in RANGE_SETTINGS
        ):
            raise HttpError(
                409, "Update the gate software to change the shutter and gain limits or day/night"
            )
        control = self._control(device_id, camera_id)
        try:
            changed = control.propose(
                values,
                note=note,
                by=ADMIN,
                now=self.clock(),
                base_version=base_version,
                copied_from=copied_from,
            )
        except Conflict as error:
            raise HttpError(409, str(error)) from error
        except ValueError as error:
            raise HttpError(422, str(error)) from error
        self.controls.save(changed)
        response = self._detail_of(device_id, camera_id, changed)
        return Response(202, response.body)

    def _save(self, request: Request, device_id: str, camera_id: str) -> Response:
        body = CameraSave.model_validate(request.body)
        return self._change(
            device_id, camera_id, body.values, note=body.note, base_version=body.base_version
        )

    def _schedule(self, request: Request, device_id: str, camera_id: str) -> Response:
        body = CameraSchedule.model_validate(request.body)
        device = self._device(device_id)
        control = self._control(device_id, camera_id)
        if missing_place(body, device.site):
            raise HttpError(
                422, "Set the gate's time zone and place before using sunrise or sunset"
            )
        for row in body.rows:
            found = control.get(row.version)
            if found is None or found.state is not VersionState.APPLIED:
                raise HttpError(422, f"v{row.version} has not been applied to this camera")
        saved = control.model_copy(update={"schedule": body})
        self.controls.save(saved)
        return self._detail_of(device_id, camera_id, saved)

    def _reset(self, request: Request, device_id: str, camera_id: str) -> Response:
        body = CameraReset.model_validate(request.body or {})
        self._device(device_id)
        first = self._control(device_id, camera_id).get(0)
        if first is None:
            raise HttpError(404, "the gate has not read this camera yet")
        return self._change(device_id, camera_id, first.values, note=body.note or "Reset to v0")

    def _copy(self, request: Request, device_id: str, camera_id: str) -> Response:
        body = CameraCopy.model_validate(request.body)
        source = self.controls.get(body.from_device, body.from_camera)
        found = None if source is None else source.get(body.from_version)
        if found is None:
            raise HttpError(404, "that version does not exist")
        if found.state is not VersionState.APPLIED:
            raise HttpError(422, "only a version that was applied can be copied")
        ref = VersionRef(
            device_id=body.from_device, camera_id=body.from_camera, version=body.from_version
        )
        note = body.note or f"Copied from {body.from_camera} v{body.from_version}"
        return self._change(device_id, camera_id, found.values, note=note, copied_from=ref)
