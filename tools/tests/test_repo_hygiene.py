"""Fail the build when a draft leftover reaches the repository (lessons L6 and L8)."""

import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
SOURCE_AND_TEST_DIRS = ["packages", "apps", "tools"]

# pattern -> why it is a bug
FORBIDDEN = {
    r"\bif False\b": "dead branch left from a draft",
    r"\belse True\b|\bif True else\b": "meaningless conditional left from a draft",
    r"raise NotImplementedError": "unfinished placeholder",
    r"\bbreakpoint\(\)": "debugger call",
}
SOURCE_ONLY = {r"^\s*print\(": "use logging, not print, in library code"}


def _python_files(*parts: str) -> list[Path]:
    found: list[Path] = []
    for directory in SOURCE_AND_TEST_DIRS:
        for path in (ROOT / directory).rglob("*.py"):
            if ".venv" in path.parts or "node_modules" in path.parts:
                continue
            if parts and not any(part in path.parts for part in parts):
                continue
            found.append(path)
    return found


def _hits(files: list[Path], patterns: dict[str, str]) -> list[str]:
    problems: list[str] = []
    for path in files:
        if path.name == "test_repo_hygiene.py":
            continue
        for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
            for pattern, reason in patterns.items():
                if re.search(pattern, line):
                    problems.append(f"{path.relative_to(ROOT)}:{number}: {reason}")
    return problems


def test_no_draft_leftovers_anywhere() -> None:
    assert _hits(_python_files(), FORBIDDEN) == []


@pytest.mark.parametrize("area", ["src"])
def test_library_code_does_not_print(area: str) -> None:
    assert _hits(_python_files(area), SOURCE_ONLY) == []
