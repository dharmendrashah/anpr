"""Commands for a gate machine: the owner queues them, the agent runs them and posts the output.

The hub does not decide what a read-only line may do. It checks the shape of the request, and the
agent on the gate holds the list of lines it will run. It does decide whether the free shell may be
used: only while the owner has armed the gate, and only when it can sign. See `anpr_core.commands`.
"""

from __future__ import annotations

import logging
import re
from collections.abc import Callable
from dataclasses import dataclass
from datetime import timedelta, timezone
from typing import Literal, Protocol

from anpr_core.commands import (
    ACTIONS,
    HISTORY,
    LINE_LIMIT,
    OPEN,
    OUTPUT_LIMIT,
    QUEUE_EXPIRES,
    SHELL_DEFAULT,
    SHELL_MAX,
    SHELL_VALID,
    Command,
    command_message,
    current,
    settled,
)
from anpr_core.edge import ID_PATTERN, EdgeDevice, parse_time
from anpr_core.ports import AgentRecordRepository, CommandRepository, EdgeDeviceRepository
from anpr_hub.http import HttpError, Request, Response
from pydantic import BaseModel, ConfigDict, Field

logger = logging.getLogger(__name__)

_Route = tuple[str, re.Pattern[str], Callable[..., Response], str]


class Signer(Protocol):
    def sign(self, message: bytes) -> str: ...

    def public_key_pem(self) -> str: ...


class CommandBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    kind: Literal["action", "run", "shell"]
    text: str = Field(min_length=1, max_length=LINE_LIMIT, pattern=r"^[\x20-\x7e]+$")


class CommandResult(BaseModel):
    model_config = ConfigDict(extra="forbid")

    exit_code: int
    output: str = ""


class ShellBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    confirm: str = Field(pattern=ID_PATTERN)  # the gate's name, typed by the owner
    minutes: int | None = Field(default=None, ge=0)  # 0 turns the free shell off


class CommandPage(BaseModel):
    items: list[Command]
    shell_available: bool  # the hub can sign, so the free shell can be armed
    shell_until: str | None  # armed until then, or None


@dataclass(frozen=True)
class CommandService:
    devices: EdgeDeviceRepository
    commands: CommandRepository
    agents: AgentRecordRepository
    clock: Callable[[], str]
    new_id: Callable[[], str]
    signer: Signer | None = None

    def routes(self) -> list[_Route]:
        device = r"(?P<device_id>[A-Za-z0-9_-]{1,64})"
        command = r"(?P<command_id>[A-Za-z0-9_-]{1,64})"
        base = rf"/api/edge/devices/{device}/commands"
        return [
            ("POST", re.compile(base), self._queue, "admin"),
            ("POST", re.compile(rf"/api/edge/devices/{device}/shell"), self._arm, "admin"),
            ("GET", re.compile(r"/api/agent/command-key"), self._key, "device"),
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
        now = self.clock()
        armed_until = self._armed_until(device_id, now)
        if body.kind == "shell":
            if self.signer is None:
                raise HttpError(409, "the hub has no command signing key, so the shell is off")
            if armed_until is None:
                raise HttpError(409, "the free shell is not armed for this gate")
        for open_one in current(self.commands, device_id, now):
            if open_one.status in OPEN:
                raise HttpError(409, f"the gate is busy with command {open_one.id}")
        command = self._signed(
            Command(
                id=self.new_id(), device_id=device_id, kind=body.kind, text=text, created_at=now
            ),
            armed_until,
        )
        self.commands.save(command)
        logger.info("command %s queued for %s: %s %s", command.id, device_id, body.kind, text)
        return Response(201, command.model_dump(mode="json"))

    def _signed(self, command: Command, armed_until: str | None) -> Command:
        """The command with its deadline and signature, when the hub can sign."""
        if self.signer is None:
            return command
        deadline = parse_time(command.created_at) + (
            SHELL_VALID if command.kind == "shell" else QUEUE_EXPIRES
        )
        if command.kind == "shell" and armed_until is not None:
            deadline = min(deadline, parse_time(armed_until))
        not_after = deadline.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        message = command_message(
            command.id, command.device_id, command.kind, command.text, not_after
        )
        return command.model_copy(
            update={"not_after": not_after, "signature": self.signer.sign(message)}
        )

    def _armed_until(self, device_id: str, now: str) -> str | None:
        record = self.agents.get(device_id)
        if record is None or record.shell_until is None:
            return None
        return record.shell_until if parse_time(record.shell_until) > parse_time(now) else None

    def _list(self, request: Request, device_id: str) -> Response:
        self._require_device(device_id)
        now = self.clock()
        record = self.agents.get(device_id)
        if record is not None:  # the agent then calls the hub every 2 s while the page is open
            self.agents.save(record.model_copy(update={"console_seen_at": now}))
        page = CommandPage(
            items=current(self.commands, device_id, now)[:HISTORY],
            shell_available=self.signer is not None,
            shell_until=self._armed_until(device_id, now),
        )
        return Response(200, page.model_dump(mode="json"))

    def _arm(self, request: Request, device_id: str) -> Response:
        self._require_device(device_id)
        body = ShellBody.model_validate(request.body)
        if body.confirm != device_id:
            raise HttpError(422, "type the gate's name exactly to confirm")
        record = self.agents.get(device_id)
        if record is None:
            raise HttpError(409, "the agent on this gate has not reported yet")
        now = self.clock()
        minutes = SHELL_DEFAULT if body.minutes is None else timedelta(minutes=body.minutes)
        if minutes > SHELL_MAX:
            raise HttpError(422, f"at most {int(SHELL_MAX.total_seconds() // 60)} minutes")
        if minutes > timedelta(0) and self.signer is None:
            raise HttpError(409, "the hub has no command signing key, so the shell is off")
        until = (
            (parse_time(now) + minutes).astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
            if minutes > timedelta(0)
            else None
        )
        self.agents.save(record.model_copy(update={"shell_until": until}))
        logger.warning(
            "free shell for %s %s", device_id, f"armed until {until}" if until else "off"
        )
        return Response(200, {"shell_until": until})

    def _key(self, request: Request, device: EdgeDevice) -> Response:
        if self.signer is None:
            raise HttpError(404, "this hub does not sign commands")
        return Response(200, {"public_key": self.signer.public_key_pem()})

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
