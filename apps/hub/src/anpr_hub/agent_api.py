"""The device agent's calls, and the dashboard's view of each machine's health.

The agent reports readings of the gate machine; the hub keeps the latest one per device and works
out a health status from it and from the gate software's own heartbeat. See `anpr_core.agent`.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass
from datetime import timedelta, timezone

from anpr_core.agent import (
    POLL_SECONDS,
    AgentRecord,
    AgentReport,
    Health,
    assess,
    clock_offset,
)
from anpr_core.commands import Command, agent_poll_seconds, current, hand_off
from anpr_core.edge import EdgeDevice, parse_time
from anpr_core.ports import (
    AgentRecordRepository,
    CommandRepository,
    EdgeDeviceRepository,
    EdgeEventRepository,
    SoftwareVersionRepository,
    UpdateTargetRepository,
)
from anpr_core.software import effective_target, stable_of
from anpr_hub.http import HttpError, Request, Response
from pydantic import BaseModel

_Route = tuple[str, re.Pattern[str], Callable[..., Response], str]

MAX_CLOCK_SKEW_S = 24 * 3600  # a clock further off than this is a broken reading, not a report


FAST_POLL_SECONDS = 2  # while a command is open or has just finished
QUIET_FOR = timedelta(minutes=5)  # a gate with no vehicle for this long may be updated


class UpdateOrder(BaseModel):
    """The version this gate is asked to run, and whether now is a good moment to switch."""

    target: str
    quiet: bool  # no vehicle pass was seen from this gate in the last few minutes


class GateSeen(BaseModel):
    """What the gate software itself last told the hub. The agent checks an update against it."""

    software_version: str | None
    last_seen_at: str | None
    models: dict[str, str]
    camera_status: dict[str, str]
    queue_depth: int | None


class CommandOrder(BaseModel):
    """One command for the agent to run now, and to answer with its output."""

    id: str
    device_id: str
    kind: str  # action, run or shell
    text: str
    not_after: str | None = None  # do not run it after this hub time
    signature: str | None = None  # the hub's signature over the command, when it signs


class AgentAck(BaseModel):
    ok: bool
    server_time: str
    poll_seconds: int  # how soon the agent should report again
    update: UpdateOrder | None = None
    gate: GateSeen | None = None
    command: CommandOrder | None = None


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
    events: EdgeEventRepository
    versions: SoftwareVersionRepository
    targets: UpdateTargetRepository
    commands: CommandRepository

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
        before = self.agents.get(device.id)
        self.agents.save(
            AgentRecord(
                id=device.id,
                received_at=now,
                clock_offset_s=round(offset, 1),
                seen_ip=_caller_address(request),
                console_seen_at=before.console_seen_at if before else None,
                shell_until=before.shell_until if before else None,
                report=report,
            )
        )
        order = hand_off(self.commands, device.id, now)
        ack = AgentAck(
            ok=True,
            server_time=now,
            poll_seconds=agent_poll_seconds(
                current(self.commands, device.id, now),
                now,
                POLL_SECONDS,
                FAST_POLL_SECONDS,
                before.console_seen_at if before else None,
            ),
            command=_order_of(order) if order else None,
            update=self._order(device, now),
            gate=GateSeen(
                software_version=device.software_version,
                last_seen_at=device.last_seen_at,
                models=device.models,
                camera_status=device.camera_status,
                queue_depth=device.queue_depth,
            ),
        )
        return Response(200, ack.model_dump())

    def _order(self, device: EdgeDevice, now: str) -> UpdateOrder | None:
        target = effective_target(self.targets.get(device.id), stable_of(self.versions.list()))
        if target is None:
            return None
        since = (parse_time(now) - QUIET_FOR).astimezone(timezone.utc)
        recent = self.events.list_since(since.strftime("%Y-%m-%dT%H:%M:%SZ"))
        return UpdateOrder(target=target, quiet=all(e.device_id != device.id for e in recent))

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


def _order_of(command: Command) -> CommandOrder:
    return CommandOrder(
        id=command.id,
        device_id=command.device_id,
        kind=command.kind,
        text=command.text,
        not_after=command.not_after,
        signature=command.signature,
    )


def _caller_address(request: Request) -> str | None:
    """The address the request came from: the first entry of the proxy's forwarded list."""
    forwarded = request.headers.get("x-forwarded-for", "").split(",")[0].strip()
    return forwarded if re.fullmatch(r"[0-9A-Fa-f:.]{3,45}", forwarded) else None
