import urllib.request

import pytest
from agent_support import FakeClock, FakeDocker, FakeHost, FakeHub, FakeProber, FakeShell
from anpr_agent.collect import Collector
from anpr_agent.commands import OUTPUT_LIMIT, REFUSED, CommandRunner, allowed_args
from anpr_agent.docker import ContainerInfo
from anpr_agent.hub import Ack, CommandOrder, HttpHub, HubError, _ack
from anpr_agent.loop import Agent
from anpr_agent.shell import NOT_RUN, ShellResult

RUNNING = ContainerInfo("running", "2026-12-10T08:00:00Z", "ghcr.io/x/anpr-edge:1.7.0")


class FakeGate:
    def __init__(self, result: ShellResult | None = None) -> None:
        self.result = result or ShellResult(0, "restarted edge\n")
        self.restarts = 0

    def restart(self) -> ShellResult:
        self.restarts += 1
        return self.result


class FakeAgentUpdate:
    def __init__(self) -> None:
        self.runs = 0

    def update(self) -> tuple[int, str]:
        self.runs += 1
        return 0, "updated"


class FakeCleaner:
    def __init__(self, removed: tuple[str, ...] = ()) -> None:
        self.removed = removed
        self.runs = 0

    def run_now(self) -> tuple[str, ...]:
        self.runs += 1
        return self.removed


def _collector() -> Collector:
    return Collector(
        "0.1.0",
        FakeHost(),
        FakeDocker(RUNNING),
        FakeProber(),
        {},
        FakeClock().now,
    )


def _runner(
    shell: FakeShell | None = None,
    gate: FakeGate | None = None,
    cleaner: FakeCleaner | None = None,
    agent: FakeAgentUpdate | None = None,
    busy: bool = False,
) -> CommandRunner:
    return CommandRunner(
        shell or FakeShell(),
        _collector(),
        gate or FakeGate(),
        cleaner or FakeCleaner(),
        agent or FakeAgentUpdate(),
        lambda: busy,
    )


def _run(text: str) -> CommandOrder:
    return CommandOrder("c1", "run", text)


def _action(text: str) -> CommandOrder:
    return CommandOrder("c1", "action", text)


@pytest.mark.parametrize(
    "line",
    [
        "df -h",
        "free -m",
        "docker ps -a",
        "top -b -n 1",
        "docker stats --no-stream",
        "docker logs --tail 200 anpr-edge-edge-1",
        "journalctl -u anpr-agent -n 100 --no-pager",
        "systemctl status docker --no-pager",
    ],
)
def test_the_listed_lines_are_allowed(line: str) -> None:
    assert allowed_args(line) is not None


@pytest.mark.parametrize(
    "line",
    [
        "rm -rf /",
        "df -h; reboot",
        "df -h | tee /etc/x",
        "df -h > /etc/x",
        "df -h $(reboot)",
        "df -h `reboot`",
        "df",
        "cat /opt/anpr-edge/edge.env",
        "docker rm -f anpr-edge-edge-1",
        "docker exec anpr-edge-edge-1 sh",
        "docker logs --tail 0 x",
        "docker logs --tail 99999 x",
        "docker logs --tail 5 ../x",
        "docker logs --tail 5 -f",
        "journalctl -u ssh -n 10 --no-pager",
        "systemctl stop docker",
        "'unterminated",
        "",
    ],
)
def test_anything_else_is_refused(line: str) -> None:
    assert allowed_args(line) is None


def test_an_allowed_line_runs_without_a_shell_and_returns_its_output() -> None:
    shell = FakeShell({"df -h": ShellResult(0, "Filesystem\n", "warn")})
    assert _runner(shell).run(_run("df -h")) == (0, "Filesystem\nwarn")
    assert shell.calls == [("df", "-h")]


def test_a_refused_line_never_reaches_the_machine() -> None:
    shell = FakeShell()
    code, output = _runner(shell).run(_run("rm -rf /"))
    assert (code, output) == (REFUSED, "not on the allowed list")
    assert shell.calls == []


def test_a_line_that_cannot_run_reports_its_code() -> None:
    code, _ = _runner(FakeShell()).run(_run("uptime"))
    assert code == NOT_RUN


def test_a_very_long_output_keeps_its_end() -> None:
    shell = FakeShell({"uptime": ShellResult(0, "a" * OUTPUT_LIMIT + "END")})
    _, output = _runner(shell).run(_run("uptime"))
    assert len(output) == OUTPUT_LIMIT
    assert output.endswith("END")


def test_the_report_action_returns_what_the_agent_would_send() -> None:
    code, output = _runner().run(_action("report"))
    assert code == 0
    assert '"hostname": "jetson-wb1"' in output


def test_restart_gate_restarts_only_the_gate_and_reports_a_failure() -> None:
    gate = FakeGate()
    assert _runner(gate=gate).run(_action("restart_gate")) == (0, "restarted edge\n")
    assert gate.restarts == 1
    bad = FakeGate(ShellResult(1, "", "no such service"))
    assert _runner(gate=bad).run(_action("restart_gate")) == (1, "no such service")


def test_clean_images_says_what_it_removed() -> None:
    cleaner = FakeCleaner(("r:1.4.0", "r:1.3.0"))
    assert _runner(cleaner=cleaner).run(_action("clean_images")) == (0, "removed: r:1.4.0, r:1.3.0")
    assert _runner().run(_action("clean_images")) == (0, "nothing to remove")


@pytest.mark.parametrize("name", ["restart_gate", "clean_images", "update_agent"])
def test_the_gate_is_not_touched_while_an_update_is_under_way(name: str) -> None:
    gate, cleaner, agent = FakeGate(), FakeCleaner(), FakeAgentUpdate()
    code, output = _runner(gate=gate, cleaner=cleaner, agent=agent, busy=True).run(_action(name))
    assert code == 1
    assert "update is under way" in output
    assert (gate.restarts, cleaner.runs, agent.runs) == (0, 0, 0)


def test_update_agent_hands_over_to_the_self_updater() -> None:
    agent = FakeAgentUpdate()
    assert _runner(agent=agent).run(_action("update_agent")) == (0, "updated")
    assert agent.runs == 1


def test_a_read_only_line_still_runs_during_an_update() -> None:
    shell = FakeShell({"uptime": ShellResult(0, "up\n")})
    assert _runner(shell, busy=True).run(_run("uptime")) == (0, "up\n")


def test_reboot_schedules_it_a_minute_ahead_so_the_answer_can_be_sent() -> None:
    shell = FakeShell({"shutdown -r +1": ShellResult(0, "")})
    code, output = _runner(shell).run(_action("reboot"))
    assert (code, "a minute" in output) == (0, True)
    assert shell.calls == [("shutdown", "-r", "+1")]
    assert _runner(FakeShell()).run(_action("reboot"))[0] == 1


def test_an_unknown_action_or_kind_is_refused() -> None:
    assert _runner().run(_action("format_disk"))[0] == REFUSED
    assert _runner().run(CommandOrder("c1", "shell", "ls"))[0] == REFUSED


def test_an_error_inside_a_command_becomes_an_answer_not_a_crash() -> None:
    class Broken(FakeGate):
        def restart(self) -> ShellResult:
            raise RuntimeError("boom")

    code, output = _runner(gate=Broken()).run(_action("restart_gate"))
    assert (code, "boom" in output) == (1, True)


def _agent(hub: FakeHub, runner: CommandRunner, sleeps: list[float] | None = None) -> Agent:
    log = sleeps if sleeps is not None else []
    return Agent(_collector(), hub, log.append, commands=runner)


def test_the_agent_runs_the_hubs_command_and_sends_the_result() -> None:
    shell = FakeShell({"uptime": ShellResult(0, "up 3 days\n")})
    hub = FakeHub(Ack(2, command=_run("uptime")))
    assert _agent(hub, _runner(shell)).step() == 2.0
    assert hub.results == [("c1", 0, "up 3 days\n")]


def test_an_ack_without_a_command_sends_no_result() -> None:
    hub = FakeHub(Ack(30))
    _agent(hub, _runner()).step()
    assert hub.results == []


def test_a_result_that_cannot_be_sent_is_tried_again_then_given_up() -> None:
    hub = FakeHub(Ack(2, command=_run("uptime")))
    hub.result_errors = [HubError("down"), HubError("down")]
    sleeps: list[float] = []
    _agent(hub, _runner(FakeShell({"uptime": ShellResult(0, "x")})), sleeps).step()
    assert hub.results == [("c1", 0, "x")]  # the third try got through
    assert sleeps == [2.0, 2.0]
    hub = FakeHub(Ack(2, command=_run("uptime")))
    hub.result_errors = [HubError("down")] * 3
    _agent(hub, _runner()).step()  # does not raise
    assert hub.results == []


def test_an_agent_built_without_a_runner_ignores_a_command() -> None:
    hub = FakeHub(Ack(2, command=_run("uptime")))
    Agent(_collector(), hub, lambda _: None).step()
    assert hub.results == []


def test_the_hubs_command_is_read_and_a_broken_one_is_ignored() -> None:
    good = _ack({"poll_seconds": 2, "command": {"id": "c9", "kind": "run", "text": "df -h"}})
    assert good.command == CommandOrder("c9", "run", "df -h")
    assert _ack({"poll_seconds": 2, "command": {"id": "c9", "kind": "run"}}).command is None
    assert _ack({"poll_seconds": 2, "command": "df -h"}).command is None
    assert _ack({"poll_seconds": 2}).command is None


def test_the_result_goes_to_the_commands_own_address(monkeypatch: pytest.MonkeyPatch) -> None:
    sent: dict[str, object] = {}

    class Reply:
        def __enter__(self) -> "Reply":
            return self

        def __exit__(self, *_: object) -> None:
            return None

        def read(self) -> bytes:
            return b"{}"

    def fake_open(request: urllib.request.Request, timeout: float) -> Reply:
        sent["url"] = request.full_url
        sent["body"] = request.data
        return Reply()

    monkeypatch.setattr("urllib.request.urlopen", fake_open)
    HttpHub("https://hub.example/", "tok").send_result("c9", 0, "ok")
    assert sent["url"] == "https://hub.example/api/agent/commands/c9/result"
    assert sent["body"] == b'{"exit_code": 0, "output": "ok"}'


@pytest.mark.parametrize(
    "line", ["top", "top -b -n 1000", "nvpmodel -m 0", "docker stats", "docker stats -a"]
)
def test_a_line_that_changes_something_or_never_ends_is_refused(line: str) -> None:
    assert allowed_args(line) is None
