"""The host command `anpr-camera` hands its arguments to the tool inside the gate image."""

import stat
import subprocess
from pathlib import Path

import pytest

SCRIPT = Path(__file__).parents[2] / "apps/web/public/anpr-camera.sh"
DOCKER = (
    '#!/bin/bash\necho "$@" > "$FAKE_LOG"\n'
    'echo "pw=$ANPR_CAMERA_PASSWORD user=$ANPR_CAMERA_USER" >> "$FAKE_LOG"\n'
)


@pytest.fixture
def box(tmp_path: Path) -> Path:
    (tmp_path / "bin").mkdir()
    docker = tmp_path / "bin/docker"
    docker.write_text(DOCKER)
    docker.chmod(docker.stat().st_mode | stat.S_IEXEC)
    for tool in ("bash", "mkdir", "chown", "dirname"):
        for folder in ("/bin", "/usr/bin"):
            if (Path(folder) / tool).exists():
                (tmp_path / "bin" / tool).symlink_to(Path(folder) / tool)
                break
    (tmp_path / "install").mkdir()
    (tmp_path / "install/compose.yml").write_text("name: x\n")
    return tmp_path


def run(
    box: Path, *args: str, password: str | None = "secret", tty: str | None = None
) -> subprocess.CompletedProcess[str]:
    env = {
        "PATH": str(box / "bin"),
        "ANPR_INSTALL_DIR": str(box / "install"),
        "ANPR_STATE_DIR": str(box / "state"),
        "FAKE_LOG": str(box / "log"),
    }
    if password:
        env["ANPR_CAMERA_PASSWORD"] = password
    if tty is not None:
        (box / "tty").write_text(tty)
        env["ANPR_TTY"] = str(box / "tty")
    else:
        env["ANPR_TTY"] = str(box / "no-such-tty")
    return subprocess.run(
        [str(box / "bin/bash"), str(SCRIPT), *args],
        env=env,
        cwd=box,
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )


def test_it_runs_the_tool_in_the_gate_image_with_the_undo_folder(box: Path) -> None:
    result = run(box, "show", "--camera", "172.19.22.2")
    assert result.returncode == 0, result.stderr
    log = (box / "log").read_text()
    assert "compose -f" in log
    assert "--entrypoint anpr-camera" in log
    assert "edge show --camera 172.19.22.2 --undo-dir /camera-undo" in log
    assert f"{box}:/work:ro" in log
    assert (box / "state/camera-undo").is_dir()


def test_an_undo_dir_given_by_the_user_is_kept(box: Path) -> None:
    run(box, "apply", "--undo-dir", "/work/mine")
    assert log_has_once(box, "--undo-dir")


def log_has_once(box: Path, text: str) -> bool:
    return (box / "log").read_text().count(text) == 1


def test_the_login_goes_by_environment_never_by_argument(box: Path) -> None:
    run(box, "show", "--camera", "x")
    lines = (box / "log").read_text().splitlines()
    assert "secret" not in lines[0]
    assert lines[1] == "pw=secret user=admin"


def test_a_missing_password_is_asked_for_on_the_terminal(box: Path) -> None:
    result = run(box, "show", "--camera", "x", password=None, tty="typed\n")
    assert result.returncode == 0, result.stderr
    assert "pw=typed" in (box / "log").read_text()
    assert "typed" not in result.stderr


def test_without_a_password_or_terminal_it_stops(box: Path) -> None:
    result = run(box, "show", password=None)
    assert result.returncode != 0
    assert "ANPR_CAMERA_PASSWORD" in result.stderr
    assert not (box / "log").exists()


def test_without_an_installed_gate_it_says_so(box: Path) -> None:
    (box / "install/compose.yml").unlink()
    result = run(box, "show")
    assert result.returncode != 0
    assert "no gate installed" in result.stderr


def test_no_arguments_shows_the_help(box: Path) -> None:
    run(box)
    assert "edge --help" in (box / "log").read_text()


def test_reading_from_the_gate_configuration_never_asks_for_a_password(box: Path) -> None:
    result = run(box, "probe", "--from-config", password=None)
    assert result.returncode == 0, result.stderr
    assert "edge probe --from-config" in (box / "log").read_text()
