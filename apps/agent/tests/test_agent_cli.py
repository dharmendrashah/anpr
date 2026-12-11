import json
import subprocess
import sys
from pathlib import Path

import pytest
from anpr_agent import __version__
from anpr_agent.cli import build_updater, main
from anpr_agent.config import load_config
from anpr_core.agent import AgentReport

ROOT = Path(__file__).parents[3]


def _install(tmp_path: Path, hub_url: str = "http://127.0.0.1:9") -> Path:
    config = {
        "hub_url": hub_url,
        "cameras": [{"id": "left", "kind": "rtsp", "source": "rtsp://127.0.0.1:9/s"}],
    }
    (tmp_path / "config.json").write_text(json.dumps(config))
    (tmp_path / "edge.env").write_text("ANPR_EDGE_TOKEN=tok\n")
    return tmp_path


def test_print_shows_one_report_the_hub_would_accept_without_sending_anything(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main(["--install-dir", str(_install(tmp_path)), "--print"]) == 0
    report = AgentReport.model_validate_json(capsys.readouterr().out)
    assert report.agent_version == __version__
    assert set(report.rtt_ms) == {"hub", "camera-left"}  # nothing listens there: no answer
    assert report.rtt_ms["hub"] is None


def test_check_reads_the_machine_once_and_says_ok(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main(["--install-dir", str(_install(tmp_path)), "--check"]) == 0
    assert capsys.readouterr().out == f"ok {__version__}\n"


def test_the_updater_reads_the_image_from_the_env_file_and_keeps_its_state_beside_the_spool(
    tmp_path: Path,
) -> None:
    install = _install(tmp_path)
    (install / "compose.yml").write_text("image: ${ANPR_IMAGE:?set in .env}\n")
    (install / ".env").write_text("ANPR_IMAGE=ghcr.io/dharmendrashah/anpr-edge:1.6.0\n")
    config = load_config(install)
    assert build_updater(config).status() == ("idle", "")
    assert config.state_dir == Path("/var/lib/anpr-edge")


def test_once_with_an_unreachable_hub_fails_with_a_status_code(tmp_path: Path) -> None:
    assert main(["--install-dir", str(_install(tmp_path)), "--once"]) == 1


def test_unusable_gate_files_stop_the_agent_with_a_message(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    assert main(["--install-dir", str(tmp_path), "--once"]) == 2
    assert "config.json" in caplog.text


def test_the_built_single_file_runs_on_the_standard_library_alone(tmp_path: Path) -> None:
    sys.path.insert(0, str(ROOT / "tools"))
    from build_agent import build

    pyz = build(tmp_path / "out")
    digest = (tmp_path / "out/anpr-agent.pyz.sha256").read_text()
    assert digest.endswith("  anpr-agent.pyz\n")
    assert len(digest.split()[0]) == 64
    (tmp_path / "gate").mkdir()
    install = _install(tmp_path / "gate")
    done = subprocess.run(
        [sys.executable, "-S", str(pyz), "--install-dir", str(install), "--print"],
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
        env={"PATH": "/usr/bin:/bin"},
    )
    assert done.returncode == 0, done.stderr
    assert json.loads(done.stdout)["agent_version"] == __version__
