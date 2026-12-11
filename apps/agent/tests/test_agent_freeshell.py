"""The free shell: what is run, what is refused, and what is hidden from the output."""

import base64
from pathlib import Path

import pytest
from agent_support import FakeClock, FakeDocker, FakeHost, FakeProber, FakeShell
from anpr_agent.collect import Collector
from anpr_agent.commands import REFUSED, SHELL_TIMEOUT_S, CommandRunner
from anpr_agent.docker import ContainerInfo
from anpr_agent.hub import CommandOrder
from anpr_agent.shell import NOT_RUN, ShellResult
from anpr_agent.trust import Trust, command_message
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa
from test_agent_commands import FakeAgentUpdate, FakeCleaner, FakeGate

RUNNING = ContainerInfo("running", "2026-12-10T08:00:00Z", "ghcr.io/x/anpr-edge:1.7.0")
HUB_TIME = "2026-12-11T10:00:00Z"
LIMIT = "2026-12-11T10:10:00Z"


class NoSource:
    def command_key(self) -> str | None:
        return None


def _runner(shell: FakeShell, trust: Trust | None, secrets: tuple[str, ...] = ()) -> CommandRunner:
    collector = Collector(
        "0.3.0", FakeHost(), FakeDocker(RUNNING), FakeProber(), {}, FakeClock().now
    )
    return CommandRunner(
        shell,
        collector,
        FakeGate(),
        FakeCleaner(),
        FakeAgentUpdate(),
        lambda: False,
        trust,
        secrets,
    )


@pytest.fixture(scope="module")
def private() -> rsa.RSAPrivateKey:
    return rsa.generate_private_key(public_exponent=65537, key_size=2048)


def _trusting(tmp_path: Path, private: rsa.RSAPrivateKey) -> Trust:
    (tmp_path / "command-key.pem").write_text(
        private.public_key()
        .public_bytes(serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo)
        .decode()
    )
    return Trust(tmp_path, "gate-01", NoSource(), lambda: 0.0)


def _signed(private: rsa.RSAPrivateKey, text: str, kind: str = "shell") -> CommandOrder:
    bare = CommandOrder("c1", kind, text, "gate-01", LIMIT)
    signature = private.sign(command_message(bare), padding.PKCS1v15(), hashes.SHA256())
    return CommandOrder("c1", kind, text, "gate-01", LIMIT, base64.b64encode(signature).decode())


def _answer(line: str, result: ShellResult) -> FakeShell:
    return FakeShell({f"/bin/sh -c exec 2>&1\n{line}": result})


def test_a_signed_line_runs_in_the_shell_with_errors_joined_to_the_output(
    tmp_path: Path, private: rsa.RSAPrivateKey
) -> None:
    shell = _answer("ls /nope", ShellResult(2, "ls: cannot access '/nope'\n"))
    runner = _runner(shell, _trusting(tmp_path, private))
    assert runner.run(_signed(private, "ls /nope"), HUB_TIME) == (2, "ls: cannot access '/nope'\n")
    assert shell.calls == [("/bin/sh", "-c", "exec 2>&1\nls /nope")]


def test_the_shell_is_refused_when_the_gate_has_no_key(tmp_path: Path) -> None:
    shell = FakeShell()
    runner = _runner(shell, Trust(tmp_path, "gate-01", NoSource(), lambda: 0.0))
    code, text = runner.run(CommandOrder("c1", "shell", "ls", "gate-01"), HUB_TIME)
    assert (code, "free shell" in text) == (REFUSED, True)
    assert shell.calls == []


def test_the_shell_is_refused_when_the_agent_has_no_trust_at_all() -> None:
    shell = FakeShell()
    assert _runner(shell, None).run(CommandOrder("c1", "shell", "ls"), HUB_TIME)[0] == REFUSED
    assert shell.calls == []


def test_an_unsigned_shell_line_is_refused_even_with_a_key(
    tmp_path: Path, private: rsa.RSAPrivateKey
) -> None:
    shell = FakeShell()
    runner = _runner(shell, _trusting(tmp_path, private))
    code, text = runner.run(CommandOrder("c1", "shell", "ls", "gate-01", LIMIT), HUB_TIME)
    assert (code, text) == (REFUSED, "the command is not signed")
    assert shell.calls == []


def test_a_signed_line_past_its_limit_does_not_run(
    tmp_path: Path, private: rsa.RSAPrivateKey
) -> None:
    shell = FakeShell()
    runner = _runner(shell, _trusting(tmp_path, private))
    assert runner.run(_signed(private, "ls"), "2026-12-11T10:30:00Z")[0] == REFUSED
    assert shell.calls == []


def test_signed_read_only_lines_still_go_through_the_allowed_list(
    tmp_path: Path, private: rsa.RSAPrivateKey
) -> None:
    shell = FakeShell({"df -h": ShellResult(0, "ok\n")})
    runner = _runner(shell, _trusting(tmp_path, private))
    assert runner.run(_signed(private, "df -h", "run"), HUB_TIME) == (0, "ok\n")
    assert runner.run(_signed(private, "rm -rf /", "run"), HUB_TIME)[0] == REFUSED


@pytest.mark.parametrize(
    "line",
    [
        "reboot",
        "sudo reboot now",
        "ls; shutdown -h now",
        "echo hi && poweroff",
        "/sbin/halt",
        "docker pull ghcr.io/x/anpr-edge:1.7.0",
        "docker image pull x",
        "docker compose up -d",
        "docker-compose -f a.yml up",
        "cd /opt/anpr-edge && docker compose pull",
    ],
)
def test_obvious_accidents_are_refused(
    tmp_path: Path, private: rsa.RSAPrivateKey, line: str
) -> None:
    shell = FakeShell()
    runner = _runner(shell, _trusting(tmp_path, private))
    code, text = runner.run(_signed(private, line), HUB_TIME)
    assert (code, text.startswith("not run:")) == (REFUSED, True)
    assert shell.calls == []


@pytest.mark.parametrize(
    "line", ["cat /etc/os-release", "docker ps", "docker compose ps", "ls /var/rebooted", "uptime"]
)
def test_ordinary_lines_are_not_mistaken_for_accidents(
    tmp_path: Path, private: rsa.RSAPrivateKey, line: str
) -> None:
    shell = _answer(line, ShellResult(0, "fine"))
    assert _runner(shell, _trusting(tmp_path, private)).run(_signed(private, line), HUB_TIME) == (
        0,
        "fine",
    )


def test_secrets_are_hidden_in_the_output(tmp_path: Path, private: rsa.RSAPrivateKey) -> None:
    shell = _answer(
        "env",
        ShellResult(0, "ANPR_EDGE_TOKEN=tok-abc123\nRTSP=rtsp://admin:s3cret@cam/x\nHOME=/root\n"),
    )
    runner = _runner(shell, _trusting(tmp_path, private), ("tok-abc123", "s3cret"))
    code, text = runner.run(_signed(private, "env"), HUB_TIME)
    assert code == 0
    assert "tok-abc123" not in text
    assert "s3cret" not in text
    assert "ANPR_EDGE_TOKEN=***" in text
    assert "HOME=/root" in text


def test_a_line_that_takes_too_long_is_a_failure_with_a_clear_message(
    tmp_path: Path, private: rsa.RSAPrivateKey
) -> None:
    shell = _answer("sleep 999", ShellResult(NOT_RUN, "", "took too long"))
    code, text = _runner(shell, _trusting(tmp_path, private)).run(
        _signed(private, "sleep 999"), HUB_TIME
    )
    assert (code, text) == (1, "took too long")
    assert SHELL_TIMEOUT_S >= 30


def test_the_runner_asks_its_trust_to_keep_the_hubs_key(tmp_path: Path) -> None:
    class Spy:
        asked = 0

        def command_key(self) -> str | None:
            self.asked += 1
            return None

    spy = Spy()
    _runner(FakeShell(), Trust(tmp_path, "gate-01", spy, lambda: 0.0)).learn_key()
    assert spy.asked == 1
    _runner(FakeShell(), None).learn_key()  # no trust: nothing to do
