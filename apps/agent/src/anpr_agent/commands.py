"""Commands from the owner. A fixed job by name, or one read-only line from a short list.

A read-only line is never given to a shell. It is split into words and must match a rule below
exactly, so there are no pipes, no redirects and no other programs. Anything not matched is
refused.

A `shell` command is different: it is a free line for `/bin/sh`, and it runs as the agent's user.
It only arrives while the owner has armed the gate, and it only runs when it carries the hub's
signature. The refusal of a few risky lines (`FORBIDDEN`) stops accidents, not a determined user.
"""

from __future__ import annotations

import json
import logging
import re
import shlex
from collections.abc import Callable, Sequence
from typing import Protocol

from anpr_agent.collect import Collector
from anpr_agent.hub import CommandOrder
from anpr_agent.shell import NOT_RUN, Shell, ShellResult
from anpr_agent.trust import Trust

log = logging.getLogger("anpr_agent")

RUN_TIMEOUT_S = 30.0
SHELL_TIMEOUT_S = 60.0
MASK = "***"
OUTPUT_LIMIT = 60_000  # the end of the output is kept; the hub keeps 64 KiB
REFUSED = 126
FAILED = 1

_COUNT = r"[1-9][0-9]{0,2}"
_NAME = r"[A-Za-z0-9][A-Za-z0-9_.-]{0,63}"
# Each rule is a list of word patterns; every word must match, and the count must be the same.
ALLOWED: tuple[tuple[str, ...], ...] = (
    ("df", "-h"),
    ("free", "-m"),
    ("uptime",),
    ("date",),
    ("uname", "-a"),
    ("timedatectl",),
    ("lsblk",),
    ("ip", "-br", "addr"),
    ("nvidia-smi",),
    ("nvpmodel", "-q"),
    ("top", "-b", "-n", "1"),
    ("docker", "ps"),
    ("docker", "ps", "-a"),
    ("docker", "images"),
    ("docker", "system", "df"),
    ("docker", "stats", "--no-stream"),
    ("docker", "logs", "--tail", _COUNT, _NAME),
    ("systemctl", "status", "anpr-agent", "--no-pager"),
    ("systemctl", "status", "docker", "--no-pager"),
    ("journalctl", "-u", "anpr-agent", "-n", _COUNT, "--no-pager"),
    ("journalctl", "-u", "docker", "-n", _COUNT, "--no-pager"),
    ("journalctl", "-k", "-n", _COUNT, "--no-pager"),
)
FORBIDDEN: tuple[tuple[re.Pattern[str], str], ...] = (
    (
        re.compile(r"(?:^|[\s;&|(`/])(?:sudo\s+)?(?:reboot|shutdown|poweroff|halt)(?:\s|$|[;&|)])"),
        "use the Reboot action to restart the machine",
    ),
    (
        re.compile(
            r"docker(?:-|\s+)compose\s+(?:\S+\s+)*(?:up|pull)\b|docker\s+(?:image\s+)?pull\b"
        ),
        "image changes go through the Software page",
    ),
)
BUSY_ACTIONS = ("restart_gate", "clean_images", "update_agent")


class Restarter(Protocol):
    def restart(self) -> ShellResult: ...


class ImageCleaner(Protocol):
    def run_now(self) -> tuple[str, ...]: ...


class AgentUpdate(Protocol):
    def update(self) -> tuple[int, str]: ...


def allowed_args(line: str) -> list[str] | None:
    """The words of the line if it matches a rule, else None."""
    try:
        words = shlex.split(line)
    except ValueError:
        return None
    for rule in ALLOWED:
        if len(rule) == len(words) and all(
            re.fullmatch(p, w) for p, w in zip(rule, words, strict=True)
        ):
            return words
    return None


class CommandRunner:
    def __init__(
        self,
        shell: Shell,
        collector: Collector,
        gate: Restarter,
        cleaner: ImageCleaner,
        agent: AgentUpdate,
        busy: Callable[[], bool],
        trust: Trust | None = None,
        secrets: Sequence[str] = (),
    ) -> None:
        """`busy` says an image update is under way, when the gate must not be touched. `trust`
        checks the hub's signature; `secrets` are values to hide in a free line's output."""
        self._shell = shell
        self._collector = collector
        self._gate = gate
        self._cleaner = cleaner
        self._agent = agent
        self._busy = busy
        self._trust = trust
        self._secrets = tuple(secrets)

    def learn_key(self) -> None:
        """Keep the hub's command key the first time it is offered."""
        if self._trust is not None:
            self._trust.pin_if_absent()

    def run(self, order: CommandOrder, hub_time: str | None = None) -> tuple[int, str]:
        """The exit code and the output to send back. Never raises."""
        log.info("command %s: %s %s", order.id, order.kind, order.text)
        try:
            refusal = self._trust.refusal(order, hub_time) if self._trust is not None else None
            if refusal is None and order.kind == "shell" and self._trust is None:
                refusal = "the free shell needs the hub's command key on this gate"
            code, output = (REFUSED, refusal) if refusal else self._dispatch(order)
        except Exception as problem:  # whatever happens, the owner gets an answer
            log.exception("command %s failed", order.id)
            code, output = FAILED, f"the agent could not run it: {problem}"
        return code, output[-OUTPUT_LIMIT:]

    def _dispatch(self, order: CommandOrder) -> tuple[int, str]:
        if order.kind == "run":
            return self._line(order.text)
        if order.kind == "shell":
            return self._free_line(order.text)
        if order.kind != "action":
            return REFUSED, f"unknown kind {order.kind!r}"
        if order.text in BUSY_ACTIONS and self._busy():
            return FAILED, "an update is under way; try again when it has finished"
        if order.text == "report":
            return 0, json.dumps(self._collector.collect().to_json(), indent=2)
        if order.text == "restart_gate":
            return self._restart()
        if order.text == "clean_images":
            removed = self._cleaner.run_now()
            return 0, ("removed: " + ", ".join(removed) if removed else "nothing to remove")
        if order.text == "reboot":
            return self._reboot()
        if order.text == "update_agent":
            return self._agent.update()
        return REFUSED, f"unknown action {order.text!r}"

    def _line(self, line: str) -> tuple[int, str]:
        words = allowed_args(line)
        if words is None:
            return REFUSED, "not on the allowed list"
        done = self._shell.run(words, RUN_TIMEOUT_S)
        return done.code, done.out + done.err

    def _free_line(self, line: str) -> tuple[int, str]:
        for pattern, hint in FORBIDDEN:
            if pattern.search(line):
                return REFUSED, f"not run: {hint}"
        done = self._shell.run(["/bin/sh", "-c", "exec 2>&1\n" + line], SHELL_TIMEOUT_S)
        if done.code == NOT_RUN:
            return FAILED, done.err or "the line took too long"
        return done.code, self._hide(done.out + done.err)

    def _hide(self, text: str) -> str:
        for secret in self._secrets:
            text = text.replace(secret, MASK)
        return text

    def _restart(self) -> tuple[int, str]:
        done = self._gate.restart()
        text = done.out + done.err
        return (
            (0, text or "restarted") if done.ok else (FAILED, text or "docker did not restart it")
        )

    def _reboot(self) -> tuple[int, str]:
        done = self._shell.run(["shutdown", "-r", "+1"], RUN_TIMEOUT_S)
        if done.code == NOT_RUN or not done.ok:
            return FAILED, done.err or "could not schedule the reboot"
        return 0, "the machine reboots in about a minute"
