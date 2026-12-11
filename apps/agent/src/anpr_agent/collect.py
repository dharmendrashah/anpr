"""One report: the host's readings, the gate container, round trips to the places it talks to."""

from __future__ import annotations

import socket
import time
from collections import deque
from collections.abc import Callable, Mapping
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from typing import Protocol

from anpr_agent.docker import Docker
from anpr_agent.host import HostReader
from anpr_agent.report import Report

Targets = Mapping[str, tuple[str, int]]  # a name, then the host and port to try
CONNECT_TIMEOUT_S = 3.0
RESTART_WINDOW = timedelta(hours=1)


class Prober(Protocol):
    def rtt_ms(self, targets: Targets) -> dict[str, float | None]: ...


class TcpProber:
    """How long a connection takes to open. None means nothing answered."""

    def rtt_ms(self, targets: Targets) -> dict[str, float | None]:
        return {name: self._connect(host, port) for name, (host, port) in targets.items()}

    @staticmethod
    def _connect(host: str, port: int) -> float | None:
        started = time.perf_counter()
        try:
            with socket.create_connection((host, port), timeout=CONNECT_TIMEOUT_S):
                pass
        except OSError:
            return None
        return round((time.perf_counter() - started) * 1000, 1)


class RestartCounter:
    """Counts how often the container's start time changed in the last hour. It is kept in memory,
    so it starts again from zero when the agent restarts."""

    def __init__(self) -> None:
        self._last: str | None = None
        self._changes: deque[datetime] = deque()

    def observe(self, started_at: str | None, now: datetime) -> int:
        if started_at is not None and self._last is not None and started_at != self._last:
            self._changes.append(now)
        if started_at is not None:
            self._last = started_at
        while self._changes and now - self._changes[0] > RESTART_WINDOW:
            self._changes.popleft()
        return len(self._changes)


class Collector:
    def __init__(
        self,
        version: str,
        host: HostReader,
        docker: Docker,
        prober: Prober,
        targets: Targets,
        now: Callable[[], datetime] = lambda: datetime.now(timezone.utc),
    ) -> None:
        self._version = version
        self._host = host
        self._docker = docker
        self._prober = prober
        self._targets = targets
        self._now = now
        self._restarts = RestartCounter()

    def collect(self) -> Report:
        now = self._now()
        container = self._docker.gate_container()
        base = replace(
            self._host.read(),
            agent_version=self._version,
            sent_at=now.strftime("%Y-%m-%dT%H:%M:%SZ"),
            rtt_ms=self._prober.rtt_ms(self._targets),
        )
        if container is None:
            return base
        return replace(
            base,
            gate_image=container.image,
            container_state=container.state,
            container_started_at=container.started_at,
            container_restarts_hour=self._restarts.observe(container.started_at, now),
        )
