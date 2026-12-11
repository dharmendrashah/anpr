import hashlib
import sys
from pathlib import Path

import pytest
from agent_support import FakeShell
from anpr_agent.selfupdate import (
    CONFIRM_WITHIN_S,
    MAX_STARTS,
    SelfUpdater,
    Swap,
    SwapState,
)
from anpr_agent.shell import ShellResult

NEW = b"new agent"
OLD = b"old agent"


class FakeFetcher:
    def __init__(self, data: bytes = NEW, wanted: str | None = None) -> None:
        self.files = {
            "/anpr-agent.pyz": data,
            "/anpr-agent.pyz.sha256": f"{wanted or hashlib.sha256(data).hexdigest()}  x\n".encode(),
        }
        self.broken = False

    def fetch(self, path: str) -> bytes:
        if self.broken:
            raise OSError("the hub answered 404")
        return self.files[path]


class Clock:
    def __init__(self) -> None:
        self.at = 1000.0

    def __call__(self) -> float:
        return self.at


class Box:
    def __init__(self, tmp_path: Path, fetcher: FakeFetcher | None = None, ok: bool = True) -> None:
        self.file = tmp_path / "anpr-agent.pyz"
        self.file.write_bytes(OLD)
        self.candidate = tmp_path / "anpr-agent.pyz.new"
        self.previous = tmp_path / "anpr-agent.pyz.previous"
        self.state = SwapState(tmp_path / "agent-swap.json")
        self.clock = Clock()
        python, new = sys.executable, str(self.candidate)
        answer = ShellResult(0, "0.3.0\n") if ok else ShellResult(1, "", "Traceback: boom")
        self.shell = FakeShell(
            {
                f"{python} {new} --version": answer,
                f"{python} {new} --check --install-dir {tmp_path}": ShellResult(0, "ok 0.3.0\n"),
            }
        )
        self.fetcher = fetcher or FakeFetcher()
        self.tmp = tmp_path
        self.updater = self.make()

    def make(self, running: bool = True) -> SelfUpdater:
        return SelfUpdater(
            self.fetcher,
            self.shell,
            self.file if running else None,
            self.tmp,
            self.state,
            "0.2.0",
            self.clock,
        )


def test_a_good_new_file_is_tested_then_swapped_and_the_old_one_is_kept(tmp_path: Path) -> None:
    box = Box(tmp_path)
    code, text = box.updater.update()
    assert code == 0
    assert "0.2.0 to 0.3.0" in text
    assert box.file.read_bytes() == NEW
    assert box.previous.read_bytes() == OLD
    assert not box.candidate.exists()
    assert box.updater.restart_wanted
    assert box.state.load() == Swap(pending=True, previous_version="0.2.0", new_version="0.3.0")


def test_a_file_that_does_not_match_its_checksum_changes_nothing(tmp_path: Path) -> None:
    box = Box(tmp_path, FakeFetcher(wanted="0" * 64))
    code, text = box.updater.update()
    assert code == 1
    assert "checksum" in text
    assert box.file.read_bytes() == OLD
    assert not box.candidate.exists()
    assert not box.updater.restart_wanted


def test_the_same_file_is_not_swapped_again(tmp_path: Path) -> None:
    box = Box(tmp_path, FakeFetcher(OLD))
    assert box.updater.update() == (0, "already up to date (version 0.2.0)")
    assert not box.updater.restart_wanted


def test_a_new_file_that_fails_its_own_test_changes_nothing(tmp_path: Path) -> None:
    box = Box(tmp_path, ok=False)
    code, text = box.updater.update()
    assert code == 1
    assert "Traceback: boom" in text
    assert box.file.read_bytes() == OLD
    assert not box.candidate.exists()
    assert not box.previous.exists()
    assert box.state.load() == Swap()


def test_a_hub_that_cannot_give_the_file_changes_nothing(tmp_path: Path) -> None:
    box = Box(tmp_path)
    box.fetcher.broken = True
    code, text = box.updater.update()
    assert code == 1
    assert "404" in text
    assert box.file.read_bytes() == OLD


def test_an_agent_running_from_source_cannot_replace_itself(tmp_path: Path) -> None:
    box = Box(tmp_path)
    code, text = box.make(running=False).update()
    assert (code, "source" in text) == (126, True)


def test_a_second_update_waits_until_the_first_is_confirmed(tmp_path: Path) -> None:
    box = Box(tmp_path)
    box.state.save(Swap(pending=True, new_version="0.3.0"))
    code, text = box.updater.update()
    assert code == 1
    assert "not been confirmed" in text
    assert box.file.read_bytes() == OLD


def test_a_start_with_nothing_pending_changes_nothing(tmp_path: Path) -> None:
    box = Box(tmp_path)
    assert box.updater.on_start() is True
    assert box.state.load() == Swap()


def test_the_new_agent_may_start_a_few_times_then_the_old_file_comes_back(tmp_path: Path) -> None:
    box = Box(tmp_path)
    box.updater.update()
    box.file.write_bytes(NEW)
    for _ in range(MAX_STARTS):
        assert box.make().on_start() is True
    assert box.make().on_start() is False
    assert box.file.read_bytes() == OLD
    after = box.state.load()
    assert not after.pending
    assert after.note.startswith("went back to 0.2.0")
    assert "never reached the hub" in after.note


def test_reaching_the_hub_keeps_the_new_file_and_drops_the_old_one(tmp_path: Path) -> None:
    box = Box(tmp_path)
    box.updater.update()
    new_agent = box.make()
    assert new_agent.on_start() is True
    new_agent.confirm()
    assert box.file.read_bytes() == NEW
    assert not box.previous.exists()
    assert box.state.load() == Swap()
    new_agent.confirm()  # a second confirmation does nothing


def test_an_agent_that_does_not_reach_the_hub_in_time_is_replaced_by_the_old_one(
    tmp_path: Path,
) -> None:
    box = Box(tmp_path)
    box.updater.update()
    new_agent = box.make()
    box.clock.at += CONFIRM_WITHIN_S - 1
    assert new_agent.overdue() is False
    box.clock.at += 2
    assert new_agent.overdue() is True
    assert box.file.read_bytes() == OLD
    assert "two minutes" in (new_agent.note() or "")


def test_nothing_is_overdue_when_no_update_is_pending(tmp_path: Path) -> None:
    box = Box(tmp_path)
    box.clock.at += 10_000
    assert box.updater.overdue() is False
    assert box.updater.note() is None


def test_the_note_of_an_undone_update_is_cleared_by_the_next_try(tmp_path: Path) -> None:
    box = Box(tmp_path)
    box.state.save(Swap(note="went back to 0.2.0: x"))
    assert box.updater.note() == "went back to 0.2.0: x"
    box.updater.update()
    assert box.updater.note() is None


def test_an_unreadable_state_file_means_nothing_is_pending(tmp_path: Path) -> None:
    box = Box(tmp_path)
    (tmp_path / "agent-swap.json").write_text("{not json")
    assert box.state.load() == Swap()


@pytest.mark.parametrize("raw", ["[]", '{"starts": "many"}'])
def test_a_state_file_of_the_wrong_shape_means_nothing_is_pending(tmp_path: Path, raw: str) -> None:
    box = Box(tmp_path)
    (tmp_path / "agent-swap.json").write_text(raw)
    assert box.state.load() == Swap()


def test_a_pending_update_has_a_deadline_and_nothing_else_does(tmp_path: Path) -> None:
    box = Box(tmp_path)
    assert box.updater.seconds_left() is None
    box.state.save(Swap(pending=True))
    assert box.updater.seconds_left() == CONFIRM_WITHIN_S + 1
    box.clock.at += CONFIRM_WITHIN_S * 2
    assert box.updater.seconds_left() == 1.0
