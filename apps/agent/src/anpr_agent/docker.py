"""What Docker says about the gate container. Docker is asked through the program, not a library."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from anpr_agent.shell import Running, Shell, ShellResult

DOCKER_TIMEOUT_S = 30.0
CHECK_TIMEOUT_S = 120.0  # the new image's own configuration check
UP_TIMEOUT_S = 120.0  # stopping the old container and starting the new one
REMOVE_TIMEOUT_S = 120.0  # removing a large image
NEVER_STARTED = "0001-01-01"  # what Docker writes for a container that has not run


@dataclass(frozen=True)
class ContainerInfo:
    state: str  # running, exited, restarting, paused, created, dead, or missing
    started_at: str | None = None
    image: str | None = None


class Docker(Protocol):
    def gate_container(self) -> ContainerInfo | None:
        """None when Docker did not answer: that says nothing about the gate."""
        ...


class GateDocker(Protocol):
    """What an update needs from Docker, besides looking at the container."""

    def gate_container(self) -> ContainerInfo | None: ...

    def start_pull(self, image: str) -> Running: ...

    def check(self, image: str) -> ShellResult:
        """Run the image's own configuration check against this gate's files. Changes nothing."""
        ...

    def up(self) -> ShellResult:
        """Start the gate as the compose file now describes it."""
        ...


class ComposeDocker:
    def __init__(self, shell: Shell, compose_file: Path, service: str = "edge") -> None:
        self._shell = shell
        self._compose_file = compose_file
        self._service = service

    def gate_container(self) -> ContainerInfo | None:
        listed = self._shell.run(
            ["docker", "compose", "-f", str(self._compose_file), "ps", "-a", "-q", self._service],
            DOCKER_TIMEOUT_S,
        )
        if not listed.ok:
            return None
        ids = listed.out.split()
        if not ids:
            return ContainerInfo("missing")
        inspected = self._shell.run(["docker", "inspect", ids[0]], DOCKER_TIMEOUT_S)
        if not inspected.ok:
            return None
        return parse_inspect(inspected.out)

    def start_pull(self, image: str) -> Running:
        return self._shell.start(["docker", "pull", image])

    def check(self, image: str) -> ShellResult:
        # The variable in the environment wins over the .env file, so this tries the new image
        # without touching the file the gate is started from.
        return self._shell.run(
            [
                "docker",
                "compose",
                "-f",
                str(self._compose_file),
                "run",
                "--rm",
                "-T",
                self._service,
                "--config",
                "/etc/anpr-edge/config.json",
                "--check",
            ],
            CHECK_TIMEOUT_S,
            env={"ANPR_IMAGE": image},
        )

    def up(self) -> ShellResult:
        return self._shell.run(
            ["docker", "compose", "-f", str(self._compose_file), "up", "-d", self._service],
            UP_TIMEOUT_S,
        )

    def restart(self) -> ShellResult:
        return self._shell.run(
            ["docker", "compose", "-f", str(self._compose_file), "restart", self._service],
            UP_TIMEOUT_S,
        )


class DockerImages:
    """The gate machine's images, asked of the docker program."""

    def __init__(self, shell: Shell) -> None:
        self._shell = shell

    def of_repo(self, repo: str) -> list[str] | None:
        listed = self._shell.run(
            ["docker", "image", "ls", repo, "--format", "{{.Repository}}:{{.Tag}}"],
            DOCKER_TIMEOUT_S,
        )
        return listed.out.split() if listed.ok else None

    def remove(self, image: str) -> bool:
        return self._shell.run(["docker", "rmi", image], REMOVE_TIMEOUT_S).ok

    def prune_unnamed(self) -> bool:
        return self._shell.run(["docker", "image", "prune", "-f"], REMOVE_TIMEOUT_S).ok


def parse_inspect(text: str) -> ContainerInfo | None:
    try:
        data = json.loads(text)
        state = data[0]["State"]
        image = data[0].get("Config", {}).get("Image")
        return ContainerInfo(
            str(state["Status"]),
            _python_time(state.get("StartedAt")),
            str(image) if image else None,
        )
    except (ValueError, KeyError, IndexError, TypeError, AttributeError):
        return None


def _python_time(value: object) -> str | None:
    """Docker writes nanoseconds ("...45.123456789Z"); older Pythons read at most six digits."""
    if not isinstance(value, str) or value.startswith(NEVER_STARTED):
        return None
    return re.sub(r"(\.\d{6})\d+", r"\1", value)
