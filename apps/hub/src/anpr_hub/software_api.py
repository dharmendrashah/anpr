"""The owner's choice of gate software version, one gate at a time.

Publishing a version only lists it. A gate moves when its own target is set to a published
version, or set to follow the version marked stable. The agent on the gate does the update.
"""

from __future__ import annotations

import logging
import re
from collections.abc import Callable
from dataclasses import dataclass

from anpr_core.agent import AgentRecord
from anpr_core.edge import EdgeDevice
from anpr_core.ports import (
    AgentRecordRepository,
    EdgeDeviceRepository,
    SoftwareVersionRepository,
    UpdateTargetRepository,
)
from anpr_core.releases import VERSION_PATTERN
from anpr_core.software import (
    SoftwareVersion,
    UpdateTarget,
    effective_target,
    stable_of,
)
from anpr_hub.http import HttpError, Request, Response
from pydantic import BaseModel, ConfigDict, Field

logger = logging.getLogger(__name__)

_Route = tuple[str, re.Pattern[str], Callable[..., Response], str]


class SoftwareCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    version: str = Field(pattern=VERSION_PATTERN)
    note: str = Field(default="", max_length=300)


class UpdateTargetBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    target: str | None = Field(default=None, pattern=VERSION_PATTERN)
    follow_stable: bool = False


class GateUpdate(BaseModel):
    device_id: str
    running: str | None  # the version the gate software last reported
    target: str | None
    follow_stable: bool
    effective: str | None  # what the gate is being asked to run now
    update_state: str | None  # from the agent: idle, updating, done, failed, rolled_back, ...
    update_note: str | None


class SoftwareView(BaseModel):
    stable: str | None
    versions: list[SoftwareVersion]
    gates: list[GateUpdate]


@dataclass(frozen=True)
class SoftwareService:
    devices: EdgeDeviceRepository
    versions: SoftwareVersionRepository
    targets: UpdateTargetRepository
    agents: AgentRecordRepository
    clock: Callable[[], str]

    def routes(self) -> list[_Route]:
        version = r"(?P<version>[0-9]{1,4}\.[0-9]{1,4}\.[0-9]{1,4})"
        device_id = r"(?P<device_id>[A-Za-z0-9_-]{1,64})"
        return [
            ("GET", re.compile(r"/api/software"), self._list, "admin"),
            ("POST", re.compile(r"/api/software"), self._publish, "admin"),
            ("POST", re.compile(rf"/api/software/{version}/stable"), self._mark_stable, "admin"),
            ("PUT", re.compile(rf"/api/software/devices/{device_id}"), self._set_target, "admin"),
        ]

    def _list(self, request: Request) -> Response:
        return Response(200, self._view().model_dump(mode="json"))

    def _publish(self, request: Request) -> Response:
        body = SoftwareCreate.model_validate(request.body)
        if self.versions.get(body.version) is not None:
            raise HttpError(409, f"version {body.version} is already published")
        self.versions.save(
            SoftwareVersion(version=body.version, note=body.note, published_at=self.clock())
        )
        logger.info("software %s published", body.version)
        return Response(201, self._view().model_dump(mode="json"))

    def _mark_stable(self, request: Request, version: str) -> Response:
        found = self.versions.get(version)
        if found is None:
            raise HttpError(404, f"version {version} is not published")
        self.versions.save(found.model_copy(update={"stable_since": self.clock()}))
        logger.info("software %s marked stable", version)
        return Response(200, self._view().model_dump(mode="json"))

    def _set_target(self, request: Request, device_id: str) -> Response:
        if self.devices.get(device_id) is None:
            raise HttpError(404, f"unknown device {device_id!r}")
        body = UpdateTargetBody.model_validate(request.body)
        if body.target is not None and self.versions.get(body.target) is None:
            raise HttpError(409, f"version {body.target} is not published")
        if body.follow_stable and body.target is not None:
            raise HttpError(422, "give a version or follow stable, not both")
        self.targets.save(
            UpdateTarget(
                id=device_id,
                target=body.target,
                follow_stable=body.follow_stable,
                updated_at=self.clock(),
            )
        )
        logger.info("update target of %s set to %s", device_id, body)
        return Response(200, self._view().model_dump(mode="json"))

    def _view(self) -> SoftwareView:
        versions = self.versions.list()
        stable = stable_of(versions)
        targets = {t.id: t for t in self.targets.list()}
        records = {r.id: r for r in self.agents.list()}
        return SoftwareView(
            stable=stable.version if stable is not None else None,
            versions=versions,
            gates=[
                _gate_update(d, targets.get(d.id), records.get(d.id), stable)
                for d in self.devices.list()
            ],
        )


def _gate_update(
    device: EdgeDevice,
    target: UpdateTarget | None,
    record: AgentRecord | None,
    stable: SoftwareVersion | None,
) -> GateUpdate:
    report = record.report if record is not None else None
    return GateUpdate(
        device_id=device.id,
        running=device.software_version,
        target=target.target if target is not None else None,
        follow_stable=target.follow_stable if target is not None else False,
        effective=effective_target(target, stable),
        update_state=report.update_state if report is not None else None,
        update_note=report.update_note if report is not None else None,
    )
