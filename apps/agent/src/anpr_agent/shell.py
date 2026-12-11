"""Running a program on the machine. Always an argument list, never a shell line."""

from __future__ import annotations

import os
import subprocess
import tempfile
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import IO, Protocol

NOT_RUN = -1  # the program is missing, or it took too long
ERROR_TAIL = 300  # how much of a program's error text is kept


@dataclass(frozen=True)
class ShellResult:
    code: int
    out: str
    err: str = ""  # the end of what the program wrote as errors

    @property
    def ok(self) -> bool:
        return self.code == 0


class Running(Protocol):
    """A program that was started and is still going."""

    def poll(self) -> ShellResult | None:
        """None while it runs; its result once it has ended."""
        ...

    def kill(self) -> None: ...


class Shell(Protocol):
    def run(
        self, args: Sequence[str], timeout: float, env: Mapping[str, str] | None = None
    ) -> ShellResult: ...

    def start(self, args: Sequence[str], env: Mapping[str, str] | None = None) -> Running: ...


class _Process:
    def __init__(self, process: subprocess.Popen[bytes], errors: IO[bytes]) -> None:
        self._process = process
        self._errors = errors
        self._result: ShellResult | None = None

    def poll(self) -> ShellResult | None:
        if self._result is None:
            code = self._process.poll()
            if code is None:
                return None
            self._result = ShellResult(code, "", _tail(self._errors))
            self._errors.close()
        return self._result

    def kill(self) -> None:
        if self._result is None:
            self._process.kill()
            self._process.wait()
            self._result = ShellResult(NOT_RUN, "", "stopped")
            self._errors.close()


class _Finished:
    def __init__(self, result: ShellResult) -> None:
        self._result = result

    def poll(self) -> ShellResult | None:
        return self._result

    def kill(self) -> None:
        return None


class SubprocessShell:
    def run(
        self, args: Sequence[str], timeout: float, env: Mapping[str, str] | None = None
    ) -> ShellResult:
        try:
            done = subprocess.run(
                list(args),
                capture_output=True,
                text=True,
                errors="replace",
                timeout=timeout,
                check=False,
                stdin=subprocess.DEVNULL,
                env=_environment(env),
            )
        except subprocess.TimeoutExpired:
            return ShellResult(NOT_RUN, "", "took too long")
        except OSError as problem:
            return ShellResult(NOT_RUN, "", f"could not run: {problem}")
        return ShellResult(done.returncode, done.stdout, done.stderr[-ERROR_TAIL:])

    def start(self, args: Sequence[str], env: Mapping[str, str] | None = None) -> Running:
        errors = tempfile.TemporaryFile()  # noqa: SIM115  # it must outlive this call
        try:
            process = subprocess.Popen(
                list(args),
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=errors,
                env=_environment(env),
            )
        except OSError as problem:
            errors.close()
            return _Finished(ShellResult(NOT_RUN, "", f"could not run: {problem}"))
        return _Process(process, errors)


def _environment(extra: Mapping[str, str] | None) -> dict[str, str] | None:
    return None if extra is None else {**os.environ, **extra}


def _tail(errors: IO[bytes]) -> str:
    errors.seek(0)
    return errors.read().decode(errors="replace")[-ERROR_TAIL:]
