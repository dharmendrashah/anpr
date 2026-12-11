import os
from pathlib import Path

import pytest
from anpr_agent.update import Baseline, UpdateState
from anpr_agent.update_files import EnvFileImage, JsonStateStore, write_atomically

IMAGE = "ghcr.io/dharmendrashah/anpr-edge:1.6.0"


@pytest.fixture
def gate(tmp_path: Path) -> tuple[Path, Path]:
    compose = tmp_path / "compose.yml"
    compose.write_text("services:\n  edge:\n    image: ${ANPR_IMAGE:?set in .env}\n")
    env = tmp_path / ".env"
    env.write_text(f"ANPR_IMAGE={IMAGE}\n")
    return compose, env


def test_the_image_is_read_from_the_env_file(gate: tuple[Path, Path]) -> None:
    assert EnvFileImage(gate[1], gate[0]).current() == IMAGE


def test_a_compose_file_that_names_the_image_itself_is_not_managed(gate: tuple[Path, Path]) -> None:
    gate[0].write_text(f"services:\n  edge:\n    image: {IMAGE}\n")
    assert EnvFileImage(gate[1], gate[0]).current() is None


@pytest.mark.parametrize("text", ["", "OTHER=1\n", "ANPR_IMAGE=\n"])
def test_a_missing_or_empty_image_line_is_not_managed(gate: tuple[Path, Path], text: str) -> None:
    gate[1].write_text(text)
    assert EnvFileImage(gate[1], gate[0]).current() is None


def test_a_missing_file_is_not_managed(tmp_path: Path) -> None:
    assert EnvFileImage(tmp_path / ".env", tmp_path / "compose.yml").current() is None


def test_setting_the_image_changes_only_that_line_and_keeps_the_file_mode(
    gate: tuple[Path, Path],
) -> None:
    gate[1].write_text(f"KEEP=1\nANPR_IMAGE={IMAGE}\nALSO=2\n")
    os.chmod(gate[1], 0o640)
    setting = EnvFileImage(gate[1], gate[0])
    setting.set("ghcr.io/dharmendrashah/anpr-edge:1.7.0")
    assert (
        gate[1].read_text() == "KEEP=1\nALSO=2\nANPR_IMAGE=ghcr.io/dharmendrashah/anpr-edge:1.7.0\n"
    )
    assert gate[1].stat().st_mode & 0o777 == 0o640
    assert setting.current() == "ghcr.io/dharmendrashah/anpr-edge:1.7.0"


def test_a_failed_write_leaves_the_old_file_and_no_litter(
    gate: tuple[Path, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    def refuse(source: object, target: object) -> None:
        raise OSError("disk full")

    monkeypatch.setattr(os, "replace", refuse)
    with pytest.raises(OSError, match="disk full"):
        write_atomically(gate[1], "ANPR_IMAGE=other\n")
    assert gate[1].read_text() == f"ANPR_IMAGE={IMAGE}\n"
    assert sorted(p.name for p in gate[1].parent.iterdir()) == [".env", "compose.yml"]


def test_the_update_state_survives_a_restart(tmp_path: Path) -> None:
    store = JsonStateStore(tmp_path / "state" / "agent-update.json")
    assert store.load() == UpdateState()
    state = UpdateState(
        phase="verifying",
        target_image="t",
        previous_image="p",
        baseline=Baseline(("plate",), ("cam-1",), 3),
        verify_since=12.5,
        failed_target="1.5.0",
        last_state="done",
        last_note="x",
    )
    store.save(state)
    assert JsonStateStore(tmp_path / "state" / "agent-update.json").load() == state


@pytest.mark.parametrize("text", ["", "{", "[]", '{"phase": 3, "nope": 1}', '{"baseline": {}}'])
def test_an_unreadable_state_file_means_start_clean_not_crash(tmp_path: Path, text: str) -> None:
    path = tmp_path / "s.json"
    path.write_text(text)
    assert JsonStateStore(path).load() == UpdateState()
