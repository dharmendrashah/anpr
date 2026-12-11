from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import datetime, timedelta, timezone

from anpr_agent.collect import Targets
from anpr_agent.docker import ContainerInfo
from anpr_agent.hub import Ack, HubError
from anpr_agent.report import Report
from anpr_agent.shell import NOT_RUN, Running, ShellResult


class FakeShell:
    """Answers by the program name and its first argument; anything else did not run."""

    def __init__(self, answers: dict[str, ShellResult] | None = None) -> None:
        self.answers = answers or {}
        self.calls: list[tuple[str, ...]] = []
        self.envs: list[Mapping[str, str] | None] = []

    def run(
        self, args: Sequence[str], timeout: float, env: Mapping[str, str] | None = None
    ) -> ShellResult:
        self.calls.append(tuple(args))
        self.envs.append(env)
        assert timeout > 0
        return self.answers.get(" ".join(args), ShellResult(NOT_RUN, ""))

    def start(self, args: Sequence[str], env: Mapping[str, str] | None = None) -> Running:
        self.calls.append(tuple(args))
        self.envs.append(env)
        return FakeRunning(self.answers.get(" ".join(args), ShellResult(NOT_RUN, "")))


class FakeRunning:
    def __init__(self, result: ShellResult | None) -> None:
        self.result = result
        self.killed = False

    def poll(self) -> ShellResult | None:
        return self.result

    def kill(self) -> None:
        self.killed = True


class FakeHost:
    def __init__(self, report: Report | None = None) -> None:
        self.report = report or Report(hostname="jetson-wb1", ram_total_mb=7600)

    def read(self) -> Report:
        return self.report


class FakeDocker:
    def __init__(self, *infos: ContainerInfo | None) -> None:
        self._infos = list(infos)

    def gate_container(self) -> ContainerInfo | None:
        return self._infos.pop(0) if len(self._infos) > 1 else self._infos[0]


class FakeProber:
    def __init__(self, answers: dict[str, float | None] | None = None) -> None:
        self.answers = answers or {}
        self.asked: Targets = {}

    def rtt_ms(self, targets: Targets) -> dict[str, float | None]:
        self.asked = targets
        return {name: self.answers.get(name) for name in targets}


class FakeClock:
    def __init__(self) -> None:
        self.at = datetime(2026, 12, 11, 10, 0, 0, tzinfo=timezone.utc)

    def now(self) -> datetime:
        return self.at

    def advance(self, **delta: float) -> None:
        self.at += timedelta(**delta)


class FakeHub:
    def __init__(self, *outcomes: Ack | HubError) -> None:
        self._outcomes = list(outcomes)
        self.sent: list[dict[str, object]] = []
        self.results: list[tuple[str, int, str]] = []
        self.result_errors: list[HubError] = []
        self.key: str | None = None
        self.key_asked = 0

    def report(self, body: dict[str, object]) -> Ack:
        self.sent.append(body)
        outcome = self._outcomes.pop(0) if len(self._outcomes) > 1 else self._outcomes[0]
        if isinstance(outcome, HubError):
            raise outcome
        return outcome

    def command_key(self) -> str | None:
        self.key_asked += 1
        return self.key

    def send_result(self, command_id: str, exit_code: int, output: str) -> None:
        if self.result_errors:
            raise self.result_errors.pop(0)
        self.results.append((command_id, exit_code, output))
