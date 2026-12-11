"""Running a program on the machine. Always an argument list, never a shell line."""

from __future__ import annotations

import subprocess
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Protocol

NOT_RUN = -1  # the program is missing, or it took too long


@dataclass(frozen=True)
class ShellResult:
    code: int
    out: str

    @property
    def ok(self) -> bool:
        return self.code == 0


class Shell(Protocol):
    def run(self, args: Sequence[str], timeout: float) -> ShellResult: ...


class SubprocessShell:
    def run(self, args: Sequence[str], timeout: float) -> ShellResult:
        try:
            done = subprocess.run(
                list(args),
                capture_output=True,
                text=True,
                errors="replace",
                timeout=timeout,
                check=False,
                stdin=subprocess.DEVNULL,
            )
        except (OSError, subprocess.TimeoutExpired):
            return ShellResult(NOT_RUN, "")
        return ShellResult(done.returncode, done.stdout)
