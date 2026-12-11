"""The agent's calls to the hub. Every call has a timeout."""

from __future__ import annotations

import json
import urllib.error
import urllib.request
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Protocol

REQUEST_TIMEOUT_S = 20.0
DOWNLOAD_TIMEOUT_S = 60.0
DOWNLOAD_LIMIT = 20 * 1024 * 1024
DEFAULT_POLL_S = 30
POLL_LIMITS_S = (2, 300)


class HubError(Exception):
    """The hub could not be reached or refused the call."""


@dataclass(frozen=True)
class UpdateOrder:
    """The version the owner wants this gate to run; `quiet` is the hub's word that no vehicle
    has passed lately."""

    target: str
    quiet: bool


@dataclass(frozen=True)
class GateSeen:
    """What the gate software last told the hub. An update is checked against this."""

    software_version: str | None = None
    last_seen_at: str | None = None
    models: tuple[str, ...] = ()  # the tasks that have a model loaded
    camera_status: Mapping[str, str] = field(default_factory=dict)
    queue_depth: int | None = None


@dataclass(frozen=True)
class CommandOrder:
    """One command from the owner. `kind` is "action" (a fixed job by name), "run" (a read-only
    line) or "shell" (a free line, only when the owner armed it). The hub's signature and time
    limit come with it when the hub signs."""

    id: str
    kind: str
    text: str
    device_id: str = ""
    not_after: str | None = None
    signature: str | None = None


@dataclass(frozen=True)
class Ack:
    poll_seconds: int  # how soon to report again
    server_time: str | None = None
    update: UpdateOrder | None = None
    gate: GateSeen | None = None
    command: CommandOrder | None = None


class Hub(Protocol):
    def report(self, body: dict[str, object]) -> Ack: ...

    def send_result(self, command_id: str, exit_code: int, output: str) -> None: ...

    def command_key(self) -> str | None:
        """The hub's public key for commands, or None while the hub does not sign."""
        ...


class HttpHub:
    def __init__(self, base_url: str, token: str, timeout: float = REQUEST_TIMEOUT_S) -> None:
        self._base = base_url.rstrip("/")
        self._token = token
        self._timeout = timeout

    def report(self, body: dict[str, object]) -> Ack:
        return _ack(self._post("/api/agent/report", body))

    def send_result(self, command_id: str, exit_code: int, output: str) -> None:
        self._post(
            f"/api/agent/commands/{command_id}/result",
            {"exit_code": exit_code, "output": output},
        )

    def command_key(self) -> str | None:
        try:
            answer = self._get("/api/agent/command-key")
        except HubError as problem:
            if "404" in str(problem):
                return None
            raise
        key = answer.get("public_key") if isinstance(answer, dict) else None
        return key if isinstance(key, str) else None

    def fetch(self, path: str) -> bytes:
        """A public file the hub serves, such as the agent itself. Raises OSError if it fails."""
        request = urllib.request.Request(self._base + path, headers={"User-Agent": "anpr-agent"})
        try:
            with urllib.request.urlopen(request, timeout=DOWNLOAD_TIMEOUT_S) as reply:
                data: bytes = reply.read(DOWNLOAD_LIMIT + 1)
        except urllib.error.HTTPError as problem:
            raise OSError(f"the hub answered {problem.code} for {path}") from problem
        if len(data) > DOWNLOAD_LIMIT:
            raise OSError(f"{path} is larger than {DOWNLOAD_LIMIT // 1024 // 1024} MB")
        return data

    def _post(self, path: str, body: dict[str, object]) -> object:
        return self._call(path, json.dumps(body).encode())

    def _get(self, path: str) -> object:
        return self._call(path, None)

    def _call(self, path: str, data: bytes | None) -> object:
        request = urllib.request.Request(
            self._base + path,
            data=data,
            headers={
                "Authorization": f"Bearer {self._token}",
                "Content-Type": "application/json",
                "User-Agent": "anpr-agent",
            },
            method="GET" if data is None else "POST",
        )
        try:
            with urllib.request.urlopen(request, timeout=self._timeout) as reply:
                return json.loads(reply.read())
        except urllib.error.HTTPError as problem:
            raise HubError(f"the hub answered {problem.code}") from problem
        except (urllib.error.URLError, OSError, ValueError) as problem:
            raise HubError(f"could not reach the hub: {problem}") from problem


def _poll_seconds(answer: object) -> int:
    value = answer.get("poll_seconds") if isinstance(answer, dict) else None
    if not isinstance(value, int) or isinstance(value, bool):
        return DEFAULT_POLL_S
    return min(POLL_LIMITS_S[1], max(POLL_LIMITS_S[0], value))


def _ack(answer: object) -> Ack:
    """Read the hub's answer. Anything odd in the update parts means no order, never a guess."""
    if not isinstance(answer, dict):
        return Ack(DEFAULT_POLL_S)
    server_time = answer.get("server_time")
    return Ack(
        _poll_seconds(answer),
        server_time if isinstance(server_time, str) else None,
        _order(answer.get("update")),
        _gate(answer.get("gate")),
        _command(answer.get("command")),
    )


def _command(value: object) -> CommandOrder | None:
    if not isinstance(value, dict):
        return None
    ident, kind, text = value.get("id"), value.get("kind"), value.get("text")
    if not (isinstance(ident, str) and isinstance(kind, str) and isinstance(text, str)):
        return None
    device_id, not_after, signature = (
        value.get("device_id"),
        value.get("not_after"),
        value.get("signature"),
    )
    return CommandOrder(
        ident,
        kind,
        text,
        device_id if isinstance(device_id, str) else "",
        not_after if isinstance(not_after, str) else None,
        signature if isinstance(signature, str) else None,
    )


def _order(value: object) -> UpdateOrder | None:
    if not isinstance(value, dict):
        return None
    target, quiet = value.get("target"), value.get("quiet")
    if not isinstance(target, str) or not isinstance(quiet, bool):
        return None
    return UpdateOrder(target, quiet)


def _gate(value: object) -> GateSeen | None:
    if not isinstance(value, dict):
        return None
    models, cameras = value.get("models"), value.get("camera_status")
    queue = value.get("queue_depth")
    return GateSeen(
        software_version=_text(value.get("software_version")),
        last_seen_at=_text(value.get("last_seen_at")),
        models=tuple(str(k) for k in models) if isinstance(models, dict) else (),
        camera_status=(
            {str(k): str(v) for k, v in cameras.items()} if isinstance(cameras, dict) else {}
        ),
        queue_depth=queue if isinstance(queue, int) and not isinstance(queue, bool) else None,
    )


def _text(value: object) -> str | None:
    return value if isinstance(value, str) else None
