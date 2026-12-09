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


# --- secrets and device files must never be tracked (lesson L36) -------------------------------

SECRET_PATHS = [
    r"^\.creds/",
    r"^\.configs/",  # device configs copied from gates: they hold camera passwords
    r"^\.data/",
    r"(^|/)\.env($|\.)",
    r"(^|/)edge\.env$",
    r"(^|/)install\.answers$",
    r"\.(pem|key)$",
    r"(^|/)config\.json$",  # a real device config; the example is config.example.json
]
ALLOWED_PATHS = {".env.example"}


def _tracked_files() -> list[str]:
    import subprocess

    done = subprocess.run(
        ["git", "ls-files"], cwd=ROOT, capture_output=True, text=True, check=False
    )
    if done.returncode != 0:
        pytest.skip("not a git checkout")
    return done.stdout.splitlines()


def test_no_secret_or_device_file_is_tracked_by_git() -> None:
    tracked = [
        path
        for path in _tracked_files()
        if path not in ALLOWED_PATHS and any(re.search(p, path) for p in SECRET_PATHS)
    ]
    assert tracked == [], f"these files hold secrets and must not be committed: {tracked}"


def test_the_ignore_file_covers_the_secret_folders() -> None:
    ignore = (ROOT / ".gitignore").read_text()
    for folder in (".creds/", ".configs/", ".data/", "apps/edge/edge.env", "apps/edge/config.json"):
        assert folder in ignore, f"{folder} is not in .gitignore"
