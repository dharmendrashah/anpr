"""Commands for a gate machine: the owner queues them, the agent runs them and posts the output.

The hub does not decide what a read-only line may do. It checks the shape of the request, and the
agent on the gate holds the list of lines it will run. See `anpr_core.commands`.
"""

from __future__ import annotations

import logging
import re
from collections.abc import Callable
from dataclasses import dataclass
from typing import Literal

from anpr_core.commands import (
    ACTIONS,
    HISTORY,
    LINE_LIMIT,
    OPEN,
    OUTPUT_LIMIT,
    Command,
    current,
    settled,
)
from anpr_core.edge import EdgeDevice
from anpr_core.ports import AgentRecordRepository, CommandRepository, EdgeDeviceRepository
from anpr_hub.http import HttpError, Request, Response
from pydantic import BaseModel, ConfigDict, Field

logger = logging.getLogger(__name__)

_Route = tuple[str, re.Pattern[str], Callable[..., Response], str]


class CommandBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    kind: Literal["action", "run"]
    text: str = Field(min_length=1, max_length=LINE_LIMIT, pattern=r"^[\x20-\x7e]+$")


class CommandResult(BaseModel):
    model_config = ConfigDict(extra="forbid")

    exit_code: int
    output: str = ""


class CommandPage(BaseModel):
    items: list[Command]


@dataclass(frozen=True)
class CommandService:
    devices: EdgeDeviceRepository
    commands: CommandRepository
    agents: AgentRecordRepository
    clock: Callable[[], str]
    new_id: Callable[[], str]

    def routes(self) -> list[_Route]:
        device = r"(?P<device_id>[A-Za-z0-9_-]{1,64})"
        command = r"(?P<command_id>[A-Za-z0-9_-]{1,64})"
        base = rf"/api/edge/devices/{device}/commands"
        return [
            ("POST", re.compile(base), self._queue, "admin"),
            ("GET", re.compile(base), self._list, "admin"),
            ("GET", re.compile(rf"{base}/{command}"), self._get, "admin"),
            ("POST", re.compile(rf"{base}/{command}/cancel"), self._cancel, "admin"),
            ("POST", re.compile(rf"/api/agent/commands/{command}/result"), self._result, "device"),
        ]

    def _queue(self, request: Request, device_id: str) -> Response:
        self._require_device(device_id)
        body = CommandBody.model_validate(request.body)
        text = body.text.strip()
        if body.kind == "action" and text not in ACTIONS:
            raise HttpError(422, f"unknown action {text!r}; use one of {', '.join(ACTIONS)}")
        for open_one in current(self.commands, device_id, self.clock()):
            if open_one.status in OPEN:
                raise HttpError(409, f"the gate is busy with command {open_one.id}")
        command = Command(
            id=self.new_id(),
            device_id=device_id,
            kind=body.kind,
            text=text,
            created_at=self.clock(),
        )
        self.commands.save(command)
        logger.info("command %s queued for %s: %s %s", command.id, device_id, body.kind, text)
        return Response(201, command.model_dump(mode="json"))

    def _list(self, request: Request, device_id: str) -> Response:
        self._require_device(device_id)
        now = self.clock()
        record = self.agents.get(device_id)
        if record is not None:  # the agent then calls the hub every 2 s while the page is open
            self.agents.save(record.model_copy(update={"console_seen_at": now}))
        items = current(self.commands, device_id, now)[:HISTORY]
        return Response(200, CommandPage(items=items).model_dump(mode="json"))

    def _get(self, request: Request, device_id: str, command_id: str) -> Response:
        return Response(200, self._command(device_id, command_id).model_dump(mode="json"))

    def _cancel(self, request: Request, device_id: str, command_id: str) -> Response:
        command = self._command(device_id, command_id)
        if command.status != "queued":
            raise HttpError(409, f"command {command_id} is {command.status}; only a waiting one")
        cancelled = command.model_copy(update={"status": "cancelled", "finished_at": self.clock()})
        self.commands.save(cancelled)
        return Response(200, cancelled.model_dump(mode="json"))

    def _result(self, request: Request, command_id: str, device: EdgeDevice) -> Response:
        body = CommandResult.model_validate(request.body)
        command = self.commands.get(command_id)
        if command is None or command.device_id != device.id:
            raise HttpError(404, f"unknown command {command_id!r}")
        if command.status != "running":
            return Response(200, command.model_dump(mode="json"))  # a repeat, or a late answer
        done = command.model_copy(
            update={
                "status": "done" if body.exit_code == 0 else "failed",
                "exit_code": body.exit_code,
                "output": body.output[:OUTPUT_LIMIT],
                "finished_at": self.clock(),
            }
        )
        self.commands.save(done)
        return Response(200, done.model_dump(mode="json"))

    def _require_device(self, device_id: str) -> None:
        if self.devices.get(device_id) is None:
            raise HttpError(404, f"unknown device {device_id!r}")

    def _command(self, device_id: str, command_id: str) -> Command:
        found = self.commands.get(command_id)
        if found is None or found.device_id != device_id:
            raise HttpError(404, f"unknown command {command_id!r}")
        return settled(found, self.clock())
