"""Commands the owner sends to a gate machine, and what came back.

A command is a row in a queue. The agent on the gate takes the oldest one on its next call, runs it
and posts the output. The row is also the audit log. A command never runs twice: the hub marks it
running when it is handed over and never hands it over again.

There are three kinds. An `action` is one of a few fixed jobs by name. A `run` is one read-only
program line, and the agent alone decides whether it is on its list of allowed lines. A `shell` is
a free line for the machine's shell: it is only queued while the owner has armed the gate for a
short time, and it only runs if it carries the hub's signature.

When the hub has a signing key, every command carries a signature over what the agent needs to
trust: the command's id, the gate it is for, its kind and text, and the time after which it must
not run. The agent keeps the hub's public key and refuses anything that does not verify.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import timedelta
from typing import TYPE_CHECKING, Literal

from anpr_core.edge import ID_PATTERN, parse_time
from pydantic import BaseModel, Field

if TYPE_CHECKING:
    from anpr_core.ports import CommandRepository

ACTIONS = ("restart_gate", "reboot", "clean_images", "report", "update_agent")
OUTPUT_LIMIT = 64 * 1024
LINE_LIMIT = 500
SHELL_DEFAULT = timedelta(minutes=30)  # how long the free shell is armed, unless asked otherwise
SHELL_MAX = timedelta(minutes=120)
SHELL_VALID = timedelta(minutes=10)  # a signed free line is good for this long at most
QUEUE_EXPIRES = timedelta(minutes=10)  # not picked up by then: the gate is probably off
RUNNING_LOST = timedelta(minutes=5)  # no result by then: the agent stopped while running it
RECENT = timedelta(minutes=2)  # after a command, the agent calls the hub often
WATCHED = timedelta(seconds=15)  # the console page asks every few seconds while it is open
HISTORY = 50

Status = Literal["queued", "running", "done", "failed", "expired", "cancelled"]
OPEN: tuple[Status, ...] = ("queued", "running")


class Command(BaseModel):
    id: str = Field(pattern=ID_PATTERN)
    device_id: str = Field(pattern=ID_PATTERN)
    kind: Literal["action", "run", "shell"]
    text: str = Field(min_length=1, max_length=LINE_LIMIT)  # the action name, or the line to run
    status: Status = "queued"
    created_at: str
    started_at: str | None = None
    finished_at: str | None = None
    exit_code: int | None = None
    output: str = Field(default="", max_length=OUTPUT_LIMIT)
    not_after: str | None = None  # the agent must not run it after this time (hub time)
    signature: str | None = None  # base64 RSA signature over `command_message`, when signing is on


def command_message(
    command_id: str, device_id: str, kind: str, text: str, not_after: str | None
) -> bytes:
    """The exact bytes that are signed. The agent builds the same bytes to check a command."""
    return "\n".join(
        ["anpr-command-v1", command_id, device_id, kind, text, not_after or ""]
    ).encode()


def settled(command: Command, now: str) -> Command:
    """The command as it stands at `now`: a queued one that waited too long has expired, and a
    running one that never answered has failed."""
    moment = parse_time(now)
    if command.status == "queued" and moment - parse_time(command.created_at) > QUEUE_EXPIRES:
        return command.model_copy(update={"status": "expired", "finished_at": now})
    started = command.started_at
    if command.status == "running" and started and moment - parse_time(started) > RUNNING_LOST:
        return command.model_copy(
            update={
                "status": "failed",
                "finished_at": now,
                "output": "the agent did not report a result",
            }
        )
    return command


def current(commands: CommandRepository, device_id: str, now: str) -> list[Command]:
    """The device's commands, newest first, with expiries applied and saved."""
    result = []
    for command in commands.list_for_device(device_id, HISTORY):
        updated = settled(command, now)
        if updated != command:
            commands.save(updated)
        result.append(updated)
    return result


def hand_off(commands: CommandRepository, device_id: str, now: str) -> Command | None:
    """Give the agent the oldest waiting command, unless one is already running."""
    history = current(commands, device_id, now)
    if any(c.status == "running" for c in history):
        return None
    waiting = [c for c in history if c.status == "queued"]
    if not waiting:
        return None
    oldest = min(waiting, key=lambda c: (c.created_at, c.id))
    started = oldest.model_copy(update={"status": "running", "started_at": now})
    commands.save(started)
    return started


def agent_poll_seconds(
    history: Sequence[Command], now: str, normal: int, fast: int, watched_at: str | None = None
) -> int:
    """Call often while the console is open, or a command is open or has just finished, so a
    command is picked up and its output comes back fast."""
    moment = parse_time(now)
    if watched_at is not None and moment - parse_time(watched_at) <= WATCHED:
        return fast
    for command in history:
        touched = command.finished_at or command.started_at or command.created_at
        if command.status in OPEN or moment - parse_time(touched) <= RECENT:
            return fast
    return normal
