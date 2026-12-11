"""The device agent's calls, and the dashboard's view of each machine's health.

The agent reports readings of the gate machine; the hub keeps the latest one per device and works
out a health status from it and from the gate software's own heartbeat. See `anpr_core.agent`.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass

from anpr_core.agent import (
    POLL_SECONDS,
    AgentRecord,
    AgentReport,
    Health,
    assess,
    clock_offset,
)
from anpr_core.edge import EdgeDevice
from anpr_core.ports import AgentRecordRepository, EdgeDeviceRepository
from anpr_hub.http import HttpError, Request, Response
from pydantic import BaseModel

_Route = tuple[str, re.Pattern[str], Callable[..., Response], str]

MAX_CLOCK_SKEW_S = 24 * 3600  # a clock further off than this is a broken reading, not a report


class AgentAck(BaseModel):
    ok: bool
    server_time: str
    poll_seconds: int  # how soon the agent should report again


class DeviceHealth(BaseModel):
    device_id: str
    health: Health
    report_at: str | None  # when the latest agent report arrived


class HealthPage(BaseModel):
    items: list[DeviceHealth]


class AgentDetail(BaseModel):
    device_id: str
    health: Health
    record: AgentRecord | None


@dataclass(frozen=True)
class AgentService:
    devices: EdgeDeviceRepository
    agents: AgentRecordRepository
    clock: Callable[[], str]

    def routes(self) -> list[_Route]:
        device_id = r"(?P<device_id>[A-Za-z0-9_-]{1,64})"
        return [
            ("POST", re.compile(r"/api/agent/report"), self._report, "device"),
            ("GET", re.compile(r"/api/agent/health"), self._health, "admin"),
            ("GET", re.compile(rf"/api/agent/devices/{device_id}"), self._detail, "admin"),
        ]

    def _report(self, request: Request, device: EdgeDevice) -> Response:
        report = AgentReport.model_validate(request.body)
        now = self.clock()
        offset = clock_offset(report, now)
        if abs(offset) > MAX_CLOCK_SKEW_S:
            raise HttpError(422, "sent_at is more than a day from the hub's time")
        self.agents.save(
            AgentRecord(
                id=device.id,
                received_at=now,
                clock_offset_s=round(offset, 1),
                seen_ip=_caller_address(request),
                report=report,
            )
        )
        return Response(
            200, AgentAck(ok=True, server_time=now, poll_seconds=POLL_SECONDS).model_dump()
        )

    def _health(self, request: Request) -> Response:
        now = self.clock()
        records = {r.id: r for r in self.agents.list()}
        items = [
            DeviceHealth(
                device_id=d.id,
                health=assess(d, records.get(d.id), now),
                report_at=records[d.id].received_at if d.id in records else None,
            )
            for d in self.devices.list()
        ]
        return Response(200, HealthPage(items=items).model_dump(mode="json"))

    def _detail(self, request: Request, device_id: str) -> Response:
        device = self.devices.get(device_id)
        if device is None:
            raise HttpError(404, f"unknown device {device_id!r}")
        record = self.agents.get(device_id)
        detail = AgentDetail(
            device_id=device_id, health=assess(device, record, self.clock()), record=record
        )
        return Response(200, detail.model_dump(mode="json"))


def _caller_address(request: Request) -> str | None:
    """The address the request came from: the first entry of the proxy's forwarded list."""
    forwarded = request.headers.get("x-forwarded-for", "").split(",")[0].strip()
    return forwarded if re.fullmatch(r"[0-9A-Fa-f:.]{3,45}", forwarded) else None
