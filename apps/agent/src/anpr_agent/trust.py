"""Decides whether a command from the hub may run on this gate.

The first time the hub offers a public key, the gate keeps it in a file. From then on every command
must carry a valid signature for this gate, within its time limit. A gate that has never been
given a key accepts the old, unsigned commands, but never the free shell. To change the key, delete
the file by hand on the gate.
"""

from __future__ import annotations

import logging
import os
from collections.abc import Callable
from datetime import datetime, timezone
from pathlib import Path
from typing import Protocol

from anpr_agent.hub import CommandOrder
from anpr_agent.signature import PublicKey, PublicKeyError, parse_public_key, verify

log = logging.getLogger("anpr_agent")

KEY_NAME = "command-key.pem"
LOOK_EVERY_S = 300.0  # how often a gate without a key asks the hub for one
_TIME = "%Y-%m-%dT%H:%M:%SZ"


class KeySource(Protocol):
    def command_key(self) -> str | None: ...


def command_message(order: CommandOrder) -> bytes:
    """The bytes the hub signed. This must stay the same as `anpr_core.commands.command_message`."""
    return "\n".join(
        [
            "anpr-command-v1",
            order.id,
            order.device_id,
            order.kind,
            order.text,
            order.not_after or "",
        ]
    ).encode()


class Trust:
    def __init__(
        self, state_dir: Path, device_id: str, source: KeySource, monotonic: Callable[[], float]
    ) -> None:
        self._path = state_dir / KEY_NAME
        self._device_id = device_id
        self._source = source
        self._monotonic = monotonic
        self._looked_at: float | None = None

    def _key(self) -> PublicKey | None:
        try:
            return parse_public_key(self._path.read_text())
        except OSError:
            return None
        except PublicKeyError:
            log.error("%s cannot be read as a key; every command is refused", self._path)
            raise

    def pin_if_absent(self) -> None:
        """Keep the hub's public key the first time it is offered. Never replaces a kept key."""
        if self._path.exists():
            return
        now = self._monotonic()
        if self._looked_at is not None and now - self._looked_at < LOOK_EVERY_S:
            return
        self._looked_at = now
        try:
            pem = self._source.command_key()
            if pem is None:
                return
            parse_public_key(pem)  # only a usable key is kept
            temporary = self._path.with_name(KEY_NAME + ".tmp")
            temporary.write_text(pem)
            os.replace(temporary, self._path)
            log.info("kept the hub's command key; commands must now be signed")
        except (OSError, PublicKeyError) as problem:
            log.warning("could not take the hub's command key: %s", problem)

    def refusal(self, order: CommandOrder, hub_time: str | None) -> str | None:
        """Why the command must not run, or None if it may."""
        try:
            key = self._key()
        except PublicKeyError:
            return "the key kept on this gate cannot be read"
        if key is None:
            if order.kind == "shell":
                return "the free shell needs the hub's command key on this gate, and there is none"
            return None
        if not order.signature or not order.not_after:
            return "the command is not signed"
        if order.device_id != self._device_id:
            return "the command is signed for another gate"
        if not verify(key, command_message(order), order.signature):
            return "the signature does not match the command"
        now = _moment(hub_time) if hub_time else None
        limit = _moment(order.not_after)
        if now is None or limit is None:
            return "the command has no usable time limit"
        if now >= limit:
            return "the command is past its time limit"
        return None


def _moment(text: str) -> datetime | None:
    try:
        return datetime.strptime(text, _TIME).replace(tzinfo=timezone.utc)
    except ValueError:
        return None
