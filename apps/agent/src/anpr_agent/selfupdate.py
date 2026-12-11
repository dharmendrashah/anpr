"""The agent replaces its own file when the owner asks, and puts the old one back if the new one
does not work.

An update is never started by the agent alone. The owner sends the `update_agent` action from the
console. The new file is tried before anything changes: its checksum must match what the hub
serves, and it must pass `--version` and `--check` on this machine. Then the file is swapped and
the agent exits, so systemd starts the new one. The old file is kept as `.previous` until the new
agent has reached the hub. If it restarts too often or does not reach the hub in time, the old
file is put back.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import shutil
import sys
from collections.abc import Callable
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Protocol

from anpr_agent.shell import Shell

log = logging.getLogger("anpr_agent")

AGENT_PATH = "/anpr-agent.pyz"
TEST_TIMEOUT_S = 60.0
CONFIRM_WITHIN_S = 120.0  # the new agent must reach the hub this soon after it starts
MAX_STARTS = 3  # starts without reaching the hub before the old file is put back
STATE_NAME = "agent-swap.json"
NOTE_LIMIT = 200
REFUSED = 126
FAILED = 1


class Fetcher(Protocol):
    def fetch(self, path: str) -> bytes: ...


@dataclass(frozen=True)
class Swap:
    """An update that has not been confirmed yet, or the note of one that was undone."""

    pending: bool = False
    previous_version: str = ""
    new_version: str = ""
    starts: int = 0
    note: str = ""


class SwapState:
    """The swap's own small file. A missing or unreadable file means nothing is pending."""

    def __init__(self, path: Path) -> None:
        self._path = path

    def load(self) -> Swap:
        try:
            raw = json.loads(self._path.read_text())
            return Swap(
                pending=bool(raw.get("pending", False)),
                previous_version=str(raw.get("previous_version", "")),
                new_version=str(raw.get("new_version", "")),
                starts=int(raw.get("starts", 0)),
                note=str(raw.get("note", "")),
            )
        except (OSError, ValueError, AttributeError, TypeError):
            return Swap()

    def save(self, swap: Swap) -> None:
        temporary = self._path.with_name(self._path.name + ".tmp")
        temporary.write_text(
            json.dumps(
                {
                    "pending": swap.pending,
                    "previous_version": swap.previous_version,
                    "new_version": swap.new_version,
                    "starts": swap.starts,
                    "note": swap.note,
                }
            )
        )
        os.replace(temporary, self._path)


class SelfUpdater:
    """Swaps the agent's file and puts the old one back when the new one fails.

    `file` is the running `.pyz`, or None when the agent runs from source (it cannot replace
    itself then). `monotonic` times the confirmation window.
    """

    def __init__(
        self,
        fetcher: Fetcher,
        shell: Shell,
        file: Path | None,
        install_dir: Path,
        state: SwapState,
        version: str,
        monotonic: Callable[[], float],
    ) -> None:
        self._fetcher = fetcher
        self._shell = shell
        self._file = file
        self._install_dir = install_dir
        self._state = state
        self._version = version
        self._monotonic = monotonic
        self._started_at = monotonic()
        self.restart_wanted = False

    @property
    def _previous(self) -> Path | None:
        return None if self._file is None else self._file.with_name(self._file.name + ".previous")

    def note(self) -> str | None:
        """What to tell the hub: an update that was undone. Empty while nothing went wrong."""
        return self._state.load().note or None

    # --- the update the owner asked for -------------------------------------------------------

    def update(self) -> tuple[int, str]:
        if self._file is None:
            return REFUSED, "the agent runs from source, not a .pyz file; it cannot replace itself"
        if self._state.load().pending:
            return FAILED, "the last update has not been confirmed yet; wait for it"
        try:
            data = self._fetcher.fetch(AGENT_PATH)
            wanted = self._fetcher.fetch(AGENT_PATH + ".sha256").decode().split()[0]
        except (OSError, ValueError, IndexError) as problem:
            return FAILED, f"could not get the new agent: {problem}"
        digest = hashlib.sha256(data).hexdigest()
        if digest != wanted:
            return FAILED, "the downloaded agent does not match its checksum; nothing changed"
        if digest == hashlib.sha256(self._file.read_bytes()).hexdigest():
            return 0, f"already up to date (version {self._version})"
        candidate = self._file.with_name(self._file.name + ".new")
        candidate.write_bytes(data)
        candidate.chmod(0o755)
        problem_text = self._try(candidate)
        if problem_text is not None:
            candidate.unlink(missing_ok=True)
            return FAILED, f"the new agent failed its own test; nothing changed\n{problem_text}"
        new_version = self._shell.run([sys.executable, str(candidate), "--version"], 10).out.strip()
        assert self._previous is not None
        shutil.copy2(self._file, self._previous)
        self._state.save(
            Swap(pending=True, previous_version=self._version, new_version=new_version)
        )
        os.replace(candidate, self._file)
        self.restart_wanted = True
        return 0, f"updated {self._version} to {new_version}; the agent restarts now"

    def _try(self, candidate: Path) -> str | None:
        """None if the candidate runs here, else why not."""
        python = sys.executable
        for args in (
            [python, str(candidate), "--version"],
            [python, str(candidate), "--check", "--install-dir", str(self._install_dir)],
        ):
            done = self._shell.run(args, TEST_TIMEOUT_S)
            if not done.ok:
                return (done.out + done.err).strip()[-500:] or f"exit code {done.code}"
        return None

    # --- after the restart ----------------------------------------------------------------------

    def on_start(self) -> bool:
        """Count this start. False means the old file has just been put back: stop now."""
        swap = self._state.load()
        if not swap.pending:
            return True
        counted = replace(swap, starts=swap.starts + 1)
        self._state.save(counted)
        if counted.starts > MAX_STARTS:
            self._undo(
                counted, f"the new agent started {counted.starts} times and never reached the hub"
            )
            return False
        return True

    def confirm(self) -> None:
        """The new agent has reached the hub: keep it and drop the old file."""
        swap = self._state.load()
        if not swap.pending:
            return
        self._state.save(Swap())
        if self._previous is not None:
            self._previous.unlink(missing_ok=True)
        log.info("agent update to %s confirmed", swap.new_version)

    def seconds_left(self) -> float | None:
        """While an update waits for its confirmation: how long until it counts as overdue."""
        if not self._state.load().pending:
            return None
        return max(0.0, CONFIRM_WITHIN_S - (self._monotonic() - self._started_at)) + 1.0

    def overdue(self) -> bool:
        """The new agent has not reached the hub in time. True after the old file is put back."""
        swap = self._state.load()
        if not swap.pending or self._monotonic() - self._started_at <= CONFIRM_WITHIN_S:
            return False
        self._undo(swap, "the new agent did not reach the hub within two minutes")
        return True

    def _undo(self, swap: Swap, why: str) -> None:
        previous = self._previous
        if self._file is not None and previous is not None and previous.exists():
            os.replace(previous, self._file)
        text = f"went back to {swap.previous_version}: {why}"[:NOTE_LIMIT]
        self._state.save(Swap(note=text))
        log.error("agent update undone: %s", text)
