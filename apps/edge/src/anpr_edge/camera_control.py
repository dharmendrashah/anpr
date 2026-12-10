"""Do what the hub asks of the cameras, and tell it what the cameras are really set to.

The hub cannot reach the cameras, so the gate asks it for work every few seconds. The camera login
is taken from the camera's own stream address in the configuration; nobody types it again. A change
is read back from the camera, and if the camera did not keep it the old settings are put back.
"""

from __future__ import annotations

import logging
import threading
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Protocol
from urllib.parse import unquote, urlsplit

from anpr_core.camera_control import (
    Applied,
    CameraReport,
    CameraValues,
    CameraWork,
    CameraWorkItem,
    SnapshotJob,
    SnapshotResult,
)
from anpr_core.camera_schedule import in_effect

from anpr_edge.camera_settings import Camera, CameraError, Profile, Session, make_session
from anpr_edge.config import CameraConfig
from anpr_edge.hub_client import AuthError, RejectedError, TransientError

logger = logging.getLogger(__name__)

POLL_SECONDS = 5.0
READ_EVERY_SECONDS = 300.0  # how often a camera is read to notice changes made by hand
MAX_ERROR_CHARS = 300
RETRY_SCHEDULE_SECONDS = 60.0
GIVE_UP_SCHEDULE_SECONDS = 600.0


class CameraHub(Protocol):
    def camera_work(self) -> CameraWork: ...

    def camera_report(self, report: CameraReport) -> CameraWorkItem: ...


SessionFactory = Callable[[str, str], Session]


@dataclass(frozen=True)
class Login:
    host: str
    user: str
    password: str


def login_from(source: str) -> Login | None:
    """The camera's address and login out of its stream address, or None when there is none."""
    parts = urlsplit(source)
    if not parts.hostname or not parts.username or parts.password is None:
        return None
    return Login(parts.hostname, unquote(parts.username), unquote(parts.password))


class CameraController:
    def __init__(
        self,
        *,
        cameras: list[CameraConfig],
        client: CameraHub,
        clock: Callable[[], float],
        undo_dir: Path,
        session_factory: SessionFactory = make_session,
        picture: Callable[[str], bytes | None] = lambda camera_id: None,
        upload: Callable[[str, bytes], None] = lambda url, jpeg: None,
        now: Callable[[], datetime] = lambda: datetime.now(timezone.utc),
    ) -> None:
        self._now = now
        self._picture = picture
        self._upload = upload
        self._slots: dict[str, tuple[str, float, float]] = {}  # slot id, first try, last try
        self._slot_done: dict[str, str] = {}
        self._client = client
        self._clock = clock
        self._undo_dir = undo_dir
        self._factory = session_factory
        self._logins = {c.id: login_from(c.source) if c.kind == "rtsp" else None for c in cameras}
        self._next_read: dict[str, float] = {}
        self._versions: dict[str, int | None] = {}
        self._lock = threading.Lock()

    def version_of(self, camera_id: str) -> int | None:
        """The version the camera was last confirmed to have; None if unknown or changed by hand."""
        with self._lock:
            return self._versions.get(camera_id)

    def step(self) -> None:
        """One round: fetch the hub's work and carry it out. Never raises for a bad camera."""
        try:
            work = self._client.camera_work()
        except (TransientError, AuthError, RejectedError) as error:
            logger.warning("camera work not fetched: %s", error)
            return
        by_camera = {item.camera_id: item for item in work.cameras}
        for camera_id in self._logins:
            self._one(camera_id, by_camera.get(camera_id))

    def _one(self, camera_id: str, item: CameraWorkItem | None) -> None:
        login = self._logins[camera_id]
        if login is None:
            self._read_once(camera_id)
            return
        waiting = None if item is None else item.pending
        switch = self._switch_due(camera_id, item) if waiting is None else None
        photo = None if item is None else item.snapshot
        due = self._clock() >= self._next_read.get(camera_id, 0.0)
        if waiting is None and switch is None and photo is None and not due:
            return
        camera = Camera(login.host, self._factory(login.user, login.password))
        applied: Applied | None = None
        if waiting is not None:
            applied = self._apply(camera, waiting.version, waiting.values)
        elif switch is not None:
            slot_id, version, values = switch
            applied = self._apply(camera, version, values, scheduled=True)
            if applied.ok:
                self._slot_done[camera_id] = slot_id
        taken = None if photo is None else self._take(camera_id, photo)
        report = self._observe(camera, camera_id, applied).model_copy(update={"snapshot": taken})
        self._next_read[camera_id] = self._clock() + READ_EVERY_SECONDS
        self._send(report)

    def _switch_due(
        self, camera_id: str, item: CameraWorkItem | None
    ) -> tuple[str, int, CameraValues] | None:
        """The version the schedule wants on the camera now, if it is not there yet."""
        if item is None or item.schedule.paused or item.site is None or item.active_version is None:
            return None
        slot = in_effect(item.schedule, item.site, self._now())
        if slot is None or self._slot_done.get(camera_id) == slot.id:
            return None
        if slot.version == item.active_version and not item.drift:
            self._slot_done[camera_id] = slot.id
            return None
        values = item.scheduled_values.get(slot.version)
        if values is None:
            return None
        now = self._clock()
        first = self._slots.get(camera_id)
        if first is None or first[0] != slot.id:
            self._slots[camera_id] = (slot.id, now, now)
        else:
            if now - first[1] > GIVE_UP_SCHEDULE_SECONDS or now - first[2] < RETRY_SCHEDULE_SECONDS:
                return None
            self._slots[camera_id] = (slot.id, first[1], now)
        return slot.id, slot.version, values

    def _read_once(self, camera_id: str) -> None:
        """A recording or a folder: say so once, and never ask again."""
        if camera_id in self._next_read:
            return
        self._next_read[camera_id] = float("inf")
        self._send(CameraReport(camera_id=camera_id, reachable=True, controllable=False))

    def _apply(
        self, camera: Camera, version: int, values: CameraValues, *, scheduled: bool = False
    ) -> Applied:
        before: dict[str, object] | None = None
        try:
            before = camera.current()
            camera.apply(
                camera.changes(Profile.model_validate(values.model_dump())), self._undo_dir
            )
            return Applied(version=version, ok=True, scheduled=scheduled)
        except CameraError as error:
            logger.warning("camera change v%d failed: %s", version, error)
            self._put_back(camera, before)
            return Applied(version=version, ok=False, error=_short(str(error)), scheduled=scheduled)

    def _take(self, camera_id: str, job: SnapshotJob) -> SnapshotResult:
        """Send the newest picture the gate has from this camera, after any change was applied."""
        jpeg = self._picture(camera_id)
        if jpeg is None:
            return SnapshotResult(ok=False, error="The gate has no recent picture from this camera")
        try:
            self._upload(job.upload_url, jpeg)
        except TransientError as error:
            return SnapshotResult(ok=False, error=_short(f"The picture was not sent: {error}"))
        return SnapshotResult(ok=True)

    def _put_back(self, camera: Camera, before: dict[str, object] | None) -> None:
        if before is None:
            return
        try:
            camera.apply(camera.changes(Profile.model_validate(before)), self._undo_dir)
        except CameraError as error:
            logger.error("could not put the old settings back: %s", error)

    def _observe(self, camera: Camera, camera_id: str, applied: Applied | None) -> CameraReport:
        try:
            seen = CameraValues.model_validate(camera.current())
        except (CameraError, ValueError) as error:
            return CameraReport(
                camera_id=camera_id, reachable=False, error=_short(str(error)), applied=applied
            )
        return CameraReport(camera_id=camera_id, reachable=True, observed=seen, applied=applied)

    def _send(self, report: CameraReport) -> None:
        try:
            reply = self._client.camera_report(report)
        except (TransientError, AuthError, RejectedError) as error:
            logger.warning("camera report not delivered: %s", error)
            self._next_read[report.camera_id] = 0.0  # try again next round
            return
        with self._lock:
            self._versions[report.camera_id] = None if reply.drift else reply.active_version


def _short(text: str) -> str:
    return text[:MAX_ERROR_CHARS]
