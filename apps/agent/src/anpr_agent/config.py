"""What the agent learns from the gate's own files: the same hub address and token the gate uses."""

from __future__ import annotations

import json
import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from urllib.parse import unquote, urlsplit

from anpr_agent.collect import Targets

TOKEN_NAME = "ANPR_EDGE_TOKEN"
SECRET_NAME = re.compile(r"TOKEN|PASS|SECRET|KEY", re.IGNORECASE)
MIN_SECRET = 4  # shorter values would blot out ordinary words
DEFAULT_PORTS = {"http": 80, "https": 443, "rtsp": 554}


class ConfigError(ValueError):
    """The gate's files cannot be used. The message says what is wrong."""


@dataclass(frozen=True)
class AgentConfig:
    hub_url: str
    device_id: str
    token: str
    compose_file: Path
    state_dir: Path
    targets: Targets
    secrets: tuple[str, ...] = field(
        default=(), repr=False
    )  # values to hide in what a free shell line prints


def load_config(install_dir: Path) -> AgentConfig:
    try:
        settings = json.loads((install_dir / "config.json").read_text())
    except (OSError, ValueError) as problem:
        raise ConfigError(f"cannot read {install_dir / 'config.json'}: {problem}") from problem
    env = _read_env(install_dir / "edge.env")
    token = env.get(TOKEN_NAME, "")
    if not token:
        raise ConfigError(f"{TOKEN_NAME} is missing from {install_dir / 'edge.env'}")
    try:
        hub_url = str(settings["hub_url"]).rstrip("/")
        targets: dict[str, tuple[str, int]] = {"hub": _address(hub_url)}
        for camera in settings.get("cameras", []):
            if camera.get("kind") == "rtsp":
                targets[f"camera-{camera['id']}"] = _address(str(camera["source"]))
        verification = settings.get("verification")
        if verification:
            targets["backend"] = _address(str(verification["url"]))
    except (KeyError, TypeError, AttributeError, ValueError) as problem:
        raise ConfigError(f"config.json is not what the gate writes: {problem!r}") from problem
    return AgentConfig(
        hub_url=hub_url,
        device_id=str(settings.get("device_id", "")),
        token=token,
        compose_file=install_dir / "compose.yml",
        state_dir=Path(str(settings.get("spool_dir", "/var/lib/anpr-edge/spool"))).parent,
        targets=targets,
        secrets=_secrets(env, settings),
    )


def _secrets(env: Mapping[str, str], settings: Mapping[str, Any]) -> tuple[str, ...]:
    """Values that must not leave the gate in command output: the gate's own secrets and the
    passwords inside camera addresses."""
    found = {v for k, v in env.items() if SECRET_NAME.search(k)}
    for camera in settings.get("cameras", []):
        try:
            password = urlsplit(str(camera.get("source", ""))).password
        except (AttributeError, ValueError):
            continue
        if password:
            found.add(unquote(password))
            found.add(password)
    return tuple(sorted((v for v in found if len(v) >= MIN_SECRET), key=len, reverse=True))


def _read_env(path: Path) -> dict[str, str]:
    try:
        text = path.read_text()
    except OSError as problem:
        raise ConfigError(f"cannot read {path}: {problem}") from problem
    values: dict[str, str] = {}
    for line in text.splitlines():
        name, separator, value = line.partition("=")
        if separator and not name.startswith("#"):
            values[name.strip()] = value.strip().strip("\"'")
    return values


def _address(url: str) -> tuple[str, int]:
    """The host and port of a URL. The rest of it (a camera's password) is dropped here."""
    parts = urlsplit(url)
    if not parts.hostname:
        raise ValueError("no host in an address")
    port = parts.port or DEFAULT_PORTS.get(parts.scheme)
    if port is None:
        raise ValueError(f"no port for {parts.scheme}")
    return parts.hostname, port
