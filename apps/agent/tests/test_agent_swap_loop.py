"""The agent's loop around a replaced file: leave after the swap, confirm, and undo."""

from pathlib import Path

from agent_support import FakeClock, FakeDocker, FakeHost, FakeHub, FakeProber, FakeShell
from anpr_agent.collect import Collector
from anpr_agent.commands import CommandRunner
from anpr_agent.docker import ContainerInfo
from anpr_agent.hub import Ack, CommandOrder
from anpr_agent.loop import Agent
from anpr_agent.selfupdate import CONFIRM_WITHIN_S, SelfUpdater, Swap, SwapState
from test_agent_commands import FakeCleaner, FakeGate
from test_agent_selfupdate import NEW, OLD, FakeFetcher

RUNNING = ContainerInfo("running", "2026-12-10T08:00:00Z", "ghcr.io/x/anpr-edge:1.7.0")


class Time:
    def __init__(self) -> None:
        self.at = 0.0

    def __call__(self) -> float:
        return self.at


def _collector() -> Collector:
    return Collector("0.2.0", FakeHost(), FakeDocker(RUNNING), FakeProber(), {}, FakeClock().now)


def _swap(tmp_path: Path, time: Time, shell: FakeShell | None = None) -> SelfUpdater:
    file = tmp_path / "anpr-agent.pyz"
    if not file.exists():
        file.write_bytes(OLD)
    return SelfUpdater(
        FakeFetcher(NEW),
        shell or FakeShell(),
        file,
        tmp_path,
        SwapState(tmp_path / "agent-swap.json"),
        "0.2.0",
        time,
    )


def _agent(hub: FakeHub, swap: SelfUpdater, sleeps: list[float]) -> Agent:
    runner = CommandRunner(
        FakeShell(), _collector(), FakeGate(), FakeCleaner(), swap, lambda: False
    )
    return Agent(_collector(), hub, sleeps.append, None, None, runner, swap)


def test_after_the_swap_the_agent_sends_the_answer_and_leaves_without_waiting(
    tmp_path: Path,
) -> None:
    import sys

    time = Time()
    candidate = tmp_path / "anpr-agent.pyz.new"
    python = sys.executable
    shell = FakeShell(
        {
            f"{python} {candidate} --version": _ok("0.3.0\n"),
            f"{python} {candidate} --check --install-dir {tmp_path}": _ok("ok 0.3.0\n"),
        }
    )
    swap = _swap(tmp_path, time, shell)
    hub = FakeHub(Ack(30, command=CommandOrder("c1", "action", "update_agent")))
    sleeps: list[float] = []
    _agent(hub, swap, sleeps).run()
    assert hub.results[0][0:2] == ("c1", 0)
    assert "0.2.0 to 0.3.0" in hub.results[0][2]
    assert len(hub.sent) == 1  # it did not report again
    assert sleeps == []
    assert (tmp_path / "anpr-agent.pyz").read_bytes() == NEW


def test_the_first_report_that_reaches_the_hub_confirms_the_new_agent(tmp_path: Path) -> None:
    time = Time()
    swap = _swap(tmp_path, time)
    (tmp_path / "anpr-agent.pyz.previous").write_bytes(OLD)
    SwapState(tmp_path / "agent-swap.json").save(Swap(pending=True, new_version="0.3.0"))
    _agent(FakeHub(Ack(30)), swap, []).step()
    assert SwapState(tmp_path / "agent-swap.json").load() == Swap()
    assert not (tmp_path / "anpr-agent.pyz.previous").exists()


def test_an_agent_that_never_reaches_the_hub_puts_the_old_file_back_and_leaves(
    tmp_path: Path,
) -> None:
    from anpr_agent.hub import HubError

    time = Time()
    swap = _swap(tmp_path, time)
    (tmp_path / "anpr-agent.pyz").write_bytes(NEW)
    (tmp_path / "anpr-agent.pyz.previous").write_bytes(OLD)
    SwapState(tmp_path / "agent-swap.json").save(
        Swap(pending=True, previous_version="0.2.0", new_version="0.3.0")
    )
    hub = FakeHub(HubError("down"))
    sleeps: list[float] = []

    def sleep(seconds: float) -> None:
        sleeps.append(seconds)
        time.at += CONFIRM_WITHIN_S / 2

    agent = Agent(_collector(), hub, sleep, None, None, None, swap)
    agent.run()
    assert (tmp_path / "anpr-agent.pyz").read_bytes() == OLD
    assert max(sleeps) <= CONFIRM_WITHIN_S + 1  # it never slept past the deadline


def test_the_note_of_an_undone_update_goes_to_the_hub(tmp_path: Path) -> None:
    swap = _swap(tmp_path, Time())
    SwapState(tmp_path / "agent-swap.json").save(Swap(note="went back to 0.2.0: it crashed"))
    hub = FakeHub(Ack(30))
    _agent(hub, swap, []).step()
    assert hub.sent[0]["agent_note"] == "went back to 0.2.0: it crashed"


def _ok(text: str):  # type: ignore[no-untyped-def]  # a one-line helper
    from anpr_agent.shell import ShellResult

    return ShellResult(0, text)
