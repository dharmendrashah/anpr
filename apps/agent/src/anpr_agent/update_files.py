"""The two small files an update touches: the image line in .env, and the update's own state."""

from __future__ import annotations

import json
import logging
import os
import tempfile
from dataclasses import asdict
from pathlib import Path
from typing import Any

from anpr_agent.update import Baseline, UpdateState

IMAGE_NAME = "ANPR_IMAGE"
log = logging.getLogger("anpr_agent")


def write_atomically(path: Path, text: str) -> None:
    """The file is either the old text or the new text, never half of one."""
    mode = path.stat().st_mode & 0o777 if path.exists() else 0o600
    handle, temporary = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.")
    try:
        with os.fdopen(handle, "w") as out:
            out.write(text)
            out.flush()
            os.fsync(out.fileno())
        os.chmod(temporary, mode)
        os.replace(temporary, path)
    except BaseException:
        Path(temporary).unlink(missing_ok=True)
        raise


class EnvFileImage:
    """The `ANPR_IMAGE` line of the gate's .env. Other lines are left as they are."""

    def __init__(self, env_file: Path, compose_file: Path) -> None:
        self._env_file = env_file
        self._compose_file = compose_file

    def current(self) -> str | None:
        try:
            if "${" + IMAGE_NAME not in self._compose_file.read_text():
                return None
            lines = self._env_file.read_text().splitlines()
        except OSError:
            return None
        for line in lines:
            name, separator, value = line.partition("=")
            if separator and name.strip() == IMAGE_NAME:
                return value.strip().strip("\"'") or None
        return None

    def set(self, image: str) -> None:
        try:
            lines = self._env_file.read_text().splitlines()
        except FileNotFoundError:
            lines = []
        kept = [ln for ln in lines if ln.partition("=")[0].strip() != IMAGE_NAME]
        write_atomically(self._env_file, "\n".join([*kept, f"{IMAGE_NAME}={image}"]) + "\n")


class JsonStateStore:
    def __init__(self, path: Path) -> None:
        self._path = path

    def load(self) -> UpdateState:
        try:
            raw: Any = json.loads(self._path.read_text())
            baseline = raw.pop("baseline", None)
            return UpdateState(
                **raw,
                baseline=None
                if baseline is None
                else Baseline(
                    tuple(baseline["models"]),
                    tuple(baseline["cameras_ok"]),
                    int(baseline["queue"]),
                ),
            )
        except FileNotFoundError:
            return UpdateState()
        except (OSError, ValueError, TypeError, KeyError, AttributeError) as problem:
            log.error(
                "the update state in %s is unreadable, starting clean: %s", self._path, problem
            )
            return UpdateState()

    def save(self, state: UpdateState) -> None:
        self._path.parent.mkdir(parents=True, exist_ok=True)
        write_atomically(self._path, json.dumps(asdict(state)) + "\n")
