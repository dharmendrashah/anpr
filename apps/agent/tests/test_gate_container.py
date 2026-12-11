import json
from pathlib import Path

import pytest
from agent_support import FakeShell
from anpr_agent.docker import ComposeDocker, ContainerInfo, parse_inspect
from anpr_agent.shell import ShellResult

COMPOSE = Path("/opt/anpr-edge/compose.yml")
PS = "docker compose -f /opt/anpr-edge/compose.yml ps -a -q edge"


def _inspect(status: str = "running", started: str = "2026-12-10T08:00:00.123456789Z") -> str:
    return json.dumps(
        [
            {
                "State": {"Status": status, "StartedAt": started},
                "Config": {"Image": "ghcr.io/x/anpr-edge:1.7.0"},
            }
        ]
    )


def test_a_running_gate_is_described_with_a_time_older_pythons_can_read() -> None:
    shell = FakeShell(
        {PS: ShellResult(0, "abc123\n"), "docker inspect abc123": ShellResult(0, _inspect())}
    )
    info = ComposeDocker(shell, COMPOSE).gate_container()
    assert info == ContainerInfo(
        "running", "2026-12-10T08:00:00.123456Z", "ghcr.io/x/anpr-edge:1.7.0"
    )


def test_a_stopped_container_is_still_found_because_ps_lists_all() -> None:
    shell = FakeShell(
        {PS: ShellResult(0, "abc\n"), "docker inspect abc": ShellResult(0, _inspect("exited"))}
    )
    info = ComposeDocker(shell, COMPOSE).gate_container()
    assert info is not None
    assert info.state == "exited"


def test_no_container_at_all_is_missing() -> None:
    assert ComposeDocker(
        FakeShell({PS: ShellResult(0, "")}), COMPOSE
    ).gate_container() == ContainerInfo("missing")


def test_when_docker_does_not_answer_nothing_is_claimed() -> None:
    assert ComposeDocker(FakeShell(), COMPOSE).gate_container() is None
    shell = FakeShell({PS: ShellResult(0, "abc\n"), "docker inspect abc": ShellResult(1, "")})
    assert ComposeDocker(shell, COMPOSE).gate_container() is None


@pytest.mark.parametrize(
    "text", ["", "not json", "[]", "{}", '[{"State": {}}]', "[1]", '[{"State": 3}]']
)
def test_an_unexpected_inspect_answer_is_not_trusted(text: str) -> None:
    assert parse_inspect(text) is None


def test_a_container_that_never_ran_has_no_start_time() -> None:
    info = parse_inspect(_inspect("created", "0001-01-01T00:00:00Z"))
    assert info == ContainerInfo("created", None, "ghcr.io/x/anpr-edge:1.7.0")


def test_pull_check_and_up_are_asked_of_docker_the_way_the_installer_does() -> None:
    shell = FakeShell(
        {
            "docker pull img:1": ShellResult(0, ""),
            "docker compose -f /opt/anpr-edge/compose.yml run --rm -T edge "
            "--config /etc/anpr-edge/config.json --check": ShellResult(0, ""),
            "docker compose -f /opt/anpr-edge/compose.yml up -d edge": ShellResult(0, ""),
        }
    )
    docker = ComposeDocker(shell, COMPOSE)
    assert docker.start_pull("img:1").poll() == ShellResult(0, "")
    assert docker.check("img:2").ok
    assert docker.up().ok
    # the new image is tried through the environment, which beats the .env file
    assert shell.envs == [None, {"ANPR_IMAGE": "img:2"}, None]
