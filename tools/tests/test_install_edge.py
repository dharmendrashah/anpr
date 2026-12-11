"""Run the real installer against stand-ins for docker, curl and uname, in a temporary folder."""

import hashlib
import json
import os
import re
import shutil
import stat
import subprocess
from pathlib import Path

import pytest
from anpr_edge import __version__

BASIC_TOOLS = (
    "bash",
    "sh",
    "sed",
    "cat",
    "mkdir",
    "chmod",
    "chown",
    "rm",
    "mktemp",
    "grep",
    "cp",
    "id",
    "dirname",
    "cut",
    "cmp",
)
SCRIPT = Path(__file__).parents[2] / "apps/web/public/install-edge.sh"

DOCKER = """#!/bin/bash
echo "docker $*" >> "$FAKE_LOG"
case "$1 $2" in
  "info "*|"info ") [ -n "$FAKE_DOCKER_DOWN" ] && exit 1; echo "Runtimes: nvidia runc"; exit 0 ;;
  "compose version") exit 0 ;;
  "login ghcr.io") cat > "$FAKE_STATE/login_stdin"; [ -n "$FAKE_LOGIN_FAILS" ] && exit 1; exit 0 ;;
esac
if [ "$1" = compose ]; then
  # like the real one, compose reads standard input unless it is told not to: that is what
  # swallowed the rest of a piped installer
  case "$*" in *" ps -q"*) [ -n "$FAKE_NOT_RUNNING" ] || echo abc123 ;; esac
  case "$*" in *" run "*|*" pull"*|*" up "*) cat >/dev/null ;; esac
  case "$*" in
    *" pull"*) [ -n "$FAKE_PULL_FAILS" ] && exit 1 ;;
    *"--check"*) [ -n "$FAKE_CHECK_FAILS" ] && exit 1 ;;
  esac
fi
exit 0
"""

CURL = """#!/bin/bash
echo "curl $*" >> "$FAKE_LOG"
out=""; write=""; url="$*"
while [ $# -gt 0 ]; do
  case "$1" in -o) out="$2"; shift ;; -w) write="$2"; shift ;; esac; shift
done
case "$url" in *anpr-agent.pyz.sha256*)
  [ -n "$FAKE_NO_AGENT" ] && exit 22
  echo "${FAKE_AGENT_SHA:-$FAKE_AGENT_GOOD_SHA}  anpr-agent.pyz"; exit 0 ;;
  *anpr-agent.pyz*)
  [ -n "$FAKE_NO_AGENT" ] && exit 22
  printf 'AGENTFILE' > "$out"; exit 0 ;;
esac
case "$url" in *anpr-camera.sh*)
  [ -n "$FAKE_NO_CAMERA_CMD" ] && exit 22
  echo "#!/bin/sh" > "$out"; exit 0 ;;
esac
case "$url" in *get.docker.com*)
  # the "Docker installer": puts a working docker in place, as the real one would
  printf '#!/bin/sh\\ncp "%s" "%s/docker"\\n' "$FAKE_DOCKER_SOURCE" "$FAKE_BIN" > "$out"
  exit 0 ;;
esac
[ -n "$write" ] && printf '%s' "${FAKE_HUB_STATUS-200}"
exit 0
"""


@pytest.fixture
def box(tmp_path: Path) -> dict[str, Path]:
    bin_dir, state = tmp_path / "bin", tmp_path / "state"
    for folder in (bin_dir, state, tmp_path / "install", tmp_path / "usrbin"):
        folder.mkdir()
    for name, text in (("docker", DOCKER), ("curl", CURL)):
        path = bin_dir / name
        path.write_text(text)
        path.chmod(path.stat().st_mode | stat.S_IEXEC)
    # Only these real tools are visible to the script, so the machine's own docker, curl or
    # uname can never leak into a test (CI machines have a real Docker).
    for tool in BASIC_TOOLS:
        found = shutil.which(tool)
        assert found is not None, f"{tool} is needed to run the installer tests"
        (bin_dir / tool).symlink_to(found)
    for tool in ("sha256sum", "shasum"):  # Linux has the first, a Mac the second
        found = shutil.which(tool)
        if found:
            (bin_dir / tool).symlink_to(found)
    for name, text in (
        ("python3", "#!/bin/bash\nexit 0\n"),  # the version check passes
        ("systemctl", '#!/bin/bash\necho "systemctl $*" >> "$FAKE_LOG"\nexit 0\n'),
    ):
        (bin_dir / name).write_text(text)
        (bin_dir / name).chmod(0o755)
    (bin_dir / "sleep").write_text("#!/bin/bash\nexit 0\n")  # do not really wait
    (bin_dir / "sleep").chmod(0o755)
    (bin_dir / "uname").write_text('#!/bin/bash\necho "${FAKE_ARCH:-aarch64}"\n')
    (bin_dir / "uname").chmod(0o755)
    (tmp_path / "systemd").mkdir()
    return {"bin": bin_dir, "state": state, "install": tmp_path / "install", "root": tmp_path}


ANSWERS = {
    "ANPR_HUB_URL_UNUSED": "",
    "HUB_URL": "https://hub.example/",
    "DEVICE_ID": "gate-wb1-in",
    "DEVICE_TOKEN": "d" * 30,
    "CAMERA_ID": "wb1-left",
    "CAMERA_URL": 'rtsp://user:p"w@10.0.0.5:554/s',
    "CAMERA_BOUND": "outbound",
    "FRAME_STRIDE": "4",
    "USE_BACKEND": "n",
    "GHCR_USER": "gateuser",
    "GHCR_TOKEN": "ghp_" + "x" * 20,
}


def run(
    box: dict[str, Path],
    answers: dict[str, str] | None = None,
    *,
    noninteractive: bool = True,
    tty_text: str | None = None,
    path: str | None = None,
    env_extra: dict[str, str] | None = None,
    **fake: str,
) -> subprocess.CompletedProcess[str]:
    env = {
        "PATH": path or str(box["bin"]),
        "HOME": str(box["root"]),
        "ANPR_INSTALL_DIR": str(box["install"]),
        "ANPR_STATE_DIR": str(box["state"] / "var"),
        "ANPR_SKIP_ROOT_CHECK": "1",
        "ANPR_BIN_DIR": str(box["root"] / "usrbin"),
        "ANPR_SYSTEMD_DIR": str(box["root"] / "systemd"),
        "FAKE_AGENT_GOOD_SHA": hashlib.sha256(b"AGENTFILE").hexdigest(),
        "ANPR_NONINTERACTIVE": "1" if noninteractive else "0",
        "FAKE_LOG": str(box["state"] / "log"),
        "FAKE_STATE": str(box["state"]),
        "FAKE_BIN": str(box["bin"]),
        **fake,
        **(env_extra or {}),
    }
    if tty_text is not None:
        tty = box["state"] / "tty"
        tty.write_text(tty_text)
        env["ANPR_TTY"] = str(tty)
    env.update({k: v for k, v in (answers if answers is not None else ANSWERS).items() if v})
    return subprocess.run(
        [str(box["bin"] / "bash"), str(SCRIPT)],
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )


def log(box: dict[str, Path]) -> str:
    path = box["state"] / "log"
    return path.read_text() if path.exists() else ""


def test_the_script_is_valid_bash_and_the_default_version_matches_the_software() -> None:
    assert subprocess.run(["bash", "-n", str(SCRIPT)], check=False).returncode == 0
    default = re.search(r'^DEFAULT_VERSION="([^"]+)"', SCRIPT.read_text(), re.M)
    assert default is not None
    assert default.group(1) == __version__, "stamp the installer when the software version changes"


def test_a_full_install_writes_the_files_pulls_checks_and_starts(box: dict[str, Path]) -> None:
    done = run(box)
    assert done.returncode == 0, done.stdout + done.stderr
    config = json.loads((box["install"] / "config.json").read_text())
    assert config["hub_url"] == "https://hub.example"  # the trailing slash is dropped
    assert config["cameras"] == [
        {
            "id": "wb1-left",
            "kind": "rtsp",
            "source": 'rtsp://user:p"w@10.0.0.5:554/s',
            "bound": "outbound",
            "frame_stride": 4,
        }
    ]
    assert "verification" not in config
    assert "models" not in config  # the models come from the hub's release
    calls = log(box)
    assert f"docker compose -f {box['install']}/compose.yml pull" in calls
    assert "--check" in calls
    assert calls.index(" pull") < calls.index("--check") < calls.index("up -d")
    assert (box["state"] / "login_stdin").read_text() == ANSWERS["GHCR_TOKEN"]
    assert "login ghcr.io -u gateuser --password-stdin" in calls


def test_the_secrets_are_kept_out_of_the_config_and_the_files_are_private(
    box: dict[str, Path],
) -> None:
    run(box)
    env_file = box["install"] / "edge.env"
    assert env_file.read_text() == f"ANPR_EDGE_TOKEN={ANSWERS['DEVICE_TOKEN']}\n"
    for name in ("edge.env", "config.json", "install.answers"):
        assert (box["install"] / name).stat().st_mode & 0o077 == 0, f"{name} is readable by others"
    assert ANSWERS["DEVICE_TOKEN"] not in (box["install"] / "config.json").read_text()
    assert ANSWERS["DEVICE_TOKEN"] not in (box["install"] / "compose.yml").read_text()
    assert (box["install"] / ".env").stat().st_mode & 0o077 == 0


def test_on_a_jetson_the_gpu_image_and_runtime_are_used(box: dict[str, Path]) -> None:
    run(box)
    compose = (box["install"] / "compose.yml").read_text()
    assert "image: ${ANPR_IMAGE:?set in .env}\n" in compose  # the version lives in .env
    assert (box["install"] / ".env").read_text() == (
        f"ANPR_IMAGE=ghcr.io/dharmendrashah/anpr-edge:{__version__}\n"
    )
    assert "runtime: nvidia" in compose
    assert "restart: unless-stopped" in compose
    assert "${VIDEO_GID:-44}" in compose  # left for compose to fill in


def test_on_an_ordinary_computer_the_cpu_image_is_used_without_the_gpu_runtime(
    box: dict[str, Path],
) -> None:
    run(box, FAKE_ARCH="x86_64")
    compose = (box["install"] / "compose.yml").read_text()
    assert f"anpr-edge:{__version__}-cpu" in (box["install"] / ".env").read_text()
    assert "runtime: nvidia" not in compose


def test_running_again_keeps_the_version_the_agent_moved_the_gate_to(box: dict[str, Path]) -> None:
    """The agent edits .env, so the saved answers are older than what is running."""
    run(box)
    env_file = box["install"] / ".env"
    moved = "ghcr.io/dharmendrashah/anpr-edge:9.9.9"
    env_file.write_text(f"ANPR_IMAGE={moved}\n")
    done = run(box)
    assert done.returncode == 0, done.stderr
    assert env_file.read_text() == f"ANPR_IMAGE={moved}\n"
    assert "IMAGE_VERSION=9.9.9" in (box["install"] / "install.answers").read_text()


def test_running_again_ignores_an_image_it_does_not_recognise(box: dict[str, Path]) -> None:
    run(box)
    (box["install"] / ".env").write_text("ANPR_IMAGE=example.com/other/thing:9.9.9\n")
    done = run(box)
    assert done.returncode == 0, done.stderr
    assert (box["install"] / ".env").read_text() == (
        f"ANPR_IMAGE=ghcr.io/dharmendrashah/anpr-edge:{__version__}\n"
    )


def test_an_unknown_machine_type_is_refused(box: dict[str, Path]) -> None:
    done = run(box, FAKE_ARCH="riscv64")
    assert done.returncode != 0
    assert "unsupported machine type" in done.stderr


def test_backend_checking_adds_its_settings_and_its_own_secret(box: dict[str, Path]) -> None:
    run(
        box,
        {
            **ANSWERS,
            "USE_BACKEND": "y",
            "BACKEND_URL": "https://b.example/v",
            "WEIGHBRIDGE": "WB01",
            "BACKEND_TOKEN": "b" * 30,
        },
    )
    config = json.loads((box["install"] / "config.json").read_text())
    assert config["verification"] == {"url": "https://b.example/v", "weighbridge": "WB01"}
    assert (box["install"] / "edge.env").read_text().splitlines() == [
        f"ANPR_EDGE_TOKEN={ANSWERS['DEVICE_TOKEN']}",
        f"ANPR_BACKEND_TOKEN={'b' * 30}",
    ]
    assert "b" * 30 not in (box["install"] / "config.json").read_text()


def test_the_generated_config_is_one_the_gate_itself_accepts(box: dict[str, Path]) -> None:
    from anpr_edge.config import load_config

    run(
        box,
        {
            **ANSWERS,
            "USE_BACKEND": "y",
            "BACKEND_URL": "https://b.example/v",
            "WEIGHBRIDGE": "WB01",
            "BACKEND_TOKEN": "b" * 30,
        },
    )
    config = load_config(box["install"] / "config.json")
    assert config.cameras[0].bound == "outbound"
    assert config.verification is not None
    assert config.models is None
    assert str(config.models_dir) == "/var/lib/anpr-edge/models"


@pytest.mark.parametrize(
    ("changes", "message"),
    [
        ({"CAMERA_BOUND": "sideways"}, "inbound or outbound"),
        ({"FRAME_STRIDE": "0"}, "frame step"),
        ({"FRAME_STRIDE": "x"}, "frame step"),
        ({"IMAGE_VERSION": "latest"}, "version like 1.0.0"),
        ({"DEVICE_TOKEN": ""}, "DEVICE_TOKEN is required"),
    ],
)
def test_wrong_answers_stop_the_install_before_anything_is_written(
    box: dict[str, Path], changes: dict[str, str], message: str
) -> None:
    done = run(box, {k: v for k, v in {**ANSWERS, **changes}.items() if v})
    assert done.returncode != 0
    assert message in done.stderr
    assert not (box["install"] / "config.json").exists()
    assert "up -d" not in log(box)


@pytest.mark.parametrize(
    ("status", "message"),
    [
        ("401", "does not know this token"),
        ("403", "disabled"),
        ("500", "could not reach the hub"),
        ("", "could not reach"),
    ],
)
def test_the_hub_and_token_are_checked_before_changing_anything(
    box: dict[str, Path], status: str, message: str
) -> None:
    done = run(box, FAKE_HUB_STATUS=status)
    assert done.returncode != 0
    assert message in done.stderr
    assert not (box["install"] / "config.json").exists()
    assert "pull" not in log(box)


@pytest.mark.parametrize(
    ("fake", "message"),
    [
        ({"FAKE_LOGIN_FAILS": "1"}, "registry refused"),
        ({"FAKE_PULL_FAILS": "1"}, "could not pull"),
        ({"FAKE_CHECK_FAILS": "1"}, "rejected its configuration"),
        ({"FAKE_DOCKER_DOWN": "1"}, "not running"),
    ],
)
def test_each_docker_failure_stops_with_a_clear_message_and_does_not_start_the_gate(
    box: dict[str, Path], fake: dict[str, str], message: str
) -> None:
    done = run(box, env_extra=fake)
    assert done.returncode != 0
    assert message in done.stderr
    assert "up -d" not in log(box)


def test_a_missing_docker_is_installed_first_and_then_the_install_carries_on(
    box: dict[str, Path],
) -> None:
    stash = box["root"] / "docker.stash"
    (box["bin"] / "docker").rename(stash)
    done = run(box, FAKE_DOCKER_SOURCE=str(stash))
    assert done.returncode == 0, done.stdout + done.stderr
    assert "Docker is not installed" in done.stdout
    assert "get.docker.com" in log(box)
    assert (box["bin"] / "docker").exists()
    assert "up -d" in log(box)


def test_a_docker_installer_that_fails_stops_the_install(box: dict[str, Path]) -> None:
    (box["bin"] / "docker").unlink()
    done = run(box, FAKE_DOCKER_SOURCE=str(box["root"] / "does-not-exist"))
    assert done.returncode != 0
    assert "the Docker installer failed" in done.stderr
    assert not (box["install"] / "config.json").exists()


def test_docker_already_installed_is_not_installed_again(box: dict[str, Path]) -> None:
    done = run(box)
    assert "Docker is installed" in done.stdout
    assert "get.docker.com" not in log(box)


def test_running_again_offers_the_earlier_answers_and_keeps_secrets_on_enter(
    box: dict[str, Path],
) -> None:
    assert run(box).returncode == 0
    # every question answered with just Enter: the saved answers are used
    done = run(box, {}, noninteractive=False, tty_text="\n" * 20)
    assert done.returncode == 0, done.stdout + done.stderr
    config = json.loads((box["install"] / "config.json").read_text())
    assert config["device_id"] == "gate-wb1-in"
    assert config["cameras"][0]["source"] == ANSWERS["CAMERA_URL"]
    assert (box["state"] / "login_stdin").read_text() == ANSWERS["GHCR_TOKEN"]


def test_the_questions_are_asked_in_order_and_a_blank_answer_to_a_required_one_is_repeated(
    box: dict[str, Path],
) -> None:
    # hub (Enter: the default), device id, device token, camera name, camera address, direction
    # (Enter), frame step (Enter), backend (n), version (Enter), GitHub user, GitHub token
    order = ["", "gate-new", "t" * 30, "cam-9", "rtsp://c/1", "", "", "n", "", "me", "tok" * 8]
    done = run(box, {}, noninteractive=False, tty_text="\n".join(order) + "\n")
    assert done.returncode == 0, done.stdout + done.stderr
    config = json.loads((box["install"] / "config.json").read_text())
    assert config["device_id"] == "gate-new"
    assert config["hub_url"].startswith("https://anpr-hub")  # the default offered
    assert config["cameras"][0]["bound"] == "inbound"
    assert config["cameras"][0]["frame_stride"] == 5


def test_a_required_answer_left_blank_is_asked_again(box: dict[str, Path]) -> None:
    order = ["", "", "gate-new", "t" * 30, "cam-9", "rtsp://c/1", "", "", "n", "", "me", "tok" * 8]
    done = run(box, {}, noninteractive=False, tty_text="\n".join(order) + "\n")
    assert done.returncode == 0, done.stdout + done.stderr
    assert "This is needed." in done.stderr


def test_without_a_terminal_and_without_the_non_interactive_switch_it_says_so(
    box: dict[str, Path],
) -> None:
    done = run(box, {}, noninteractive=False, ANPR_TTY=str(box["root"] / "no-such-terminal"))
    assert done.returncode != 0
    assert "no terminal" in done.stderr


def test_it_refuses_to_run_without_root_unless_told_otherwise(box: dict[str, Path]) -> None:
    env = {"PATH": str(box["bin"]), "ANPR_INSTALL_DIR": str(box["install"])}
    if os.getuid() == 0:
        pytest.skip("running as root")
    done = subprocess.run(
        [str(box["bin"] / "bash"), str(SCRIPT)],
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert done.returncode != 0
    assert "run this as root" in done.stderr


def test_backend_checking_is_on_by_default_with_the_production_address(
    box: dict[str, Path],
) -> None:
    # hub, id, token, camera, address, direction, step, backend (Enter = yes), backend address
    # (Enter = default), weighbridge, backend token, version, GitHub user, GitHub token
    order = [
        "",
        "gate-new",
        "t" * 30,
        "cam-9",
        "rtsp://c/1",
        "",
        "",
        "",
        "",
        "WB01",
        "b" * 30,
        "",
        "me",
        "tok" * 8,
    ]
    done = run(box, {}, noninteractive=False, tty_text="\n".join(order) + "\n")
    assert done.returncode == 0, done.stdout + done.stderr
    config = json.loads((box["install"] / "config.json").read_text())
    assert config["verification"] == {
        "url": "https://tmsbackend.jindalsteel.om/api/tms/camera/vehicle-details",
        "weighbridge": "WB01",
    }
    assert f"ANPR_BACKEND_TOKEN={'b' * 30}" in (box["install"] / "edge.env").read_text()


@pytest.mark.parametrize("field", ["CAMERA_ID", "DEVICE_ID"])
@pytest.mark.parametrize("bad", ["wb2 right", "wb2/right", "cam.1", "../x", "a" * 65])
def test_a_bad_id_stops_the_install_before_the_slow_image_pull(
    box: dict[str, Path], field: str, bad: str
) -> None:
    """Regression L33: a bad camera name was only found by the gate after a 15 minute pull."""
    done = run(box, {**ANSWERS, field: bad})
    assert done.returncode != 0
    assert "letters, numbers" in done.stderr
    assert "pull" not in log(box)
    assert not (box["install"] / "config.json").exists()


def test_a_bad_camera_name_typed_at_the_prompt_is_asked_again(box: dict[str, Path]) -> None:
    order = [
        "",
        "gate-new",
        "t" * 30,
        "wb2 right",
        "wb2-right",
        "rtsp://c/1",
        "",
        "",
        "n",
        "",
        "me",
        "tok" * 8,
    ]
    done = run(box, {}, noninteractive=False, tty_text="\n".join(order) + "\n")
    assert done.returncode == 0, done.stdout + done.stderr
    assert "Use only letters, numbers" in done.stderr
    config = json.loads((box["install"] / "config.json").read_text())
    assert config["cameras"][0]["id"] == "wb2-right"


def test_spaces_and_carriage_returns_around_an_answer_are_removed(box: dict[str, Path]) -> None:
    order = [
        "",
        "  gate-new \r",
        "t" * 30,
        " wb2-right\r",
        "rtsp://c/1",
        "",
        "",
        "n",
        "",
        "me",
        "tok" * 8,
    ]
    done = run(box, {}, noninteractive=False, tty_text="\n".join(order) + "\n")
    assert done.returncode == 0, done.stdout + done.stderr
    config = json.loads((box["install"] / "config.json").read_text())
    assert (config["device_id"], config["cameras"][0]["id"]) == ("gate-new", "wb2-right")


def test_the_closing_message_tells_the_user_to_use_sudo_because_the_files_are_private(
    box: dict[str, Path],
) -> None:
    done = run(box)
    assert "Watch it:   sudo docker compose" in done.stdout
    assert "Stop it:    sudo docker compose" in done.stdout


def test_the_installer_still_finishes_when_it_is_piped_in_like_curl_pipe_bash(
    box: dict[str, Path],
) -> None:
    """Regression L34: `docker compose run` read the piped script, so the gate never started."""
    env = {
        "PATH": str(box["bin"]),
        "HOME": str(box["root"]),
        "ANPR_INSTALL_DIR": str(box["install"]),
        "ANPR_STATE_DIR": str(box["state"] / "var"),
        "ANPR_SKIP_ROOT_CHECK": "1",
        "ANPR_BIN_DIR": str(box["root"] / "usrbin"),
        "ANPR_SYSTEMD_DIR": str(box["root"] / "systemd"),
        "FAKE_AGENT_GOOD_SHA": hashlib.sha256(b"AGENTFILE").hexdigest(),
        "ANPR_NONINTERACTIVE": "1",
        "FAKE_LOG": str(box["state"] / "log"),
        "FAKE_STATE": str(box["state"]),
        "FAKE_BIN": str(box["bin"]),
        **ANSWERS,
    }
    done = subprocess.run(
        [str(box["bin"] / "bash")],
        input=SCRIPT.read_text(),
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    assert done.returncode == 0, done.stdout + done.stderr
    assert "Starting the gate" in done.stdout
    assert "up -d" in log(box)
    assert "Done. The gate is running" in done.stdout


def test_a_gate_that_does_not_stay_up_is_reported_instead_of_a_cheerful_done(
    box: dict[str, Path],
) -> None:
    done = run(box, FAKE_NOT_RUNNING="1")
    assert done.returncode != 0
    assert "the gate is not running" in done.stderr


def test_the_compose_file_keeps_the_desktop_settings_library_quiet(box: dict[str, Path]) -> None:
    run(box)
    compose = (box["install"] / "compose.yml").read_text()
    assert "GSETTINGS_BACKEND: memory" in compose
    assert "env_file: ./edge.env" in compose


def test_a_token_pasted_with_the_word_bearer_is_stored_without_it(box: dict[str, Path]) -> None:
    """The gate adds "Bearer " itself: keeping it would send "Bearer Bearer <token>"."""
    order = [
        "",
        "gate-new",
        "Bearer " + "t" * 30,
        "cam-9",
        "rtsp://c/1",
        "",
        "",
        "y",
        "",
        "WB01",
        "bearer " + "b" * 30,
        "",
        "me",
        "tok" * 8,
    ]
    done = run(box, {}, noninteractive=False, tty_text="\n".join(order) + "\n")
    assert done.returncode == 0, done.stdout + done.stderr
    assert (box["install"] / "edge.env").read_text().splitlines() == [
        f"ANPR_EDGE_TOKEN={'t' * 30}",
        f"ANPR_BACKEND_TOKEN={'b' * 30}",
    ]


def test_the_camera_command_is_installed_and_a_failure_to_fetch_it_only_warns(
    box: dict[str, Path],
) -> None:
    done = run(box)
    assert done.returncode == 0, done.stdout + done.stderr
    command = box["root"] / "usrbin/anpr-camera"
    assert command.exists()
    assert command.stat().st_mode & stat.S_IEXEC
    failed = run(box, FAKE_NO_CAMERA_CMD="1")
    assert failed.returncode == 0, failed.stdout + failed.stderr
    assert "could not install the anpr-camera command" in failed.stderr


def test_the_agent_is_installed_as_a_service_after_its_checksum_matches(
    box: dict[str, Path],
) -> None:
    done = run(box)
    assert done.returncode == 0, done.stdout + done.stderr
    assert (box["install"] / "anpr-agent.pyz").read_text() == "AGENTFILE"
    assert (box["install"] / "anpr-agent.pyz").stat().st_mode & 0o111
    unit = (box["root"] / "systemd" / "anpr-agent.service").read_text()
    where = box["install"]
    assert f"ExecStart=/usr/bin/env python3 {where}/anpr-agent.pyz --install-dir {where}" in unit
    assert "Restart=always" in unit
    calls = log(box)
    assert calls.index("systemctl daemon-reload") < calls.index("systemctl enable anpr-agent")
    assert "systemctl restart anpr-agent" in calls
    assert "The device agent is running" in done.stdout
    assert calls.index("up -d") < calls.index(
        "systemctl restart anpr-agent"
    )  # the gate comes first


def test_the_agent_download_is_refused_when_its_checksum_is_wrong(box: dict[str, Path]) -> None:
    done = run(box, FAKE_AGENT_SHA="0" * 64)
    assert done.returncode == 0  # the gate still installs
    assert "does not match its checksum" in done.stderr
    assert not (box["install"] / "anpr-agent.pyz").exists()
    assert not (box["root"] / "systemd" / "anpr-agent.service").exists()
    assert "NOT installed" in done.stdout


def test_a_hub_without_the_agent_file_leaves_the_gate_running_with_a_warning(
    box: dict[str, Path],
) -> None:
    done = run(box, FAKE_NO_AGENT="1")
    assert done.returncode == 0
    assert "could not download the agent" in done.stderr
    assert "up -d" in log(box)


def test_the_agent_install_does_not_run_where_there_is_no_systemd(box: dict[str, Path]) -> None:
    (box["bin"] / "systemctl").unlink()
    done = run(box)
    assert done.returncode == 0
    assert "systemd is missing" in done.stderr
    assert not (box["install"] / "anpr-agent.pyz").exists()
