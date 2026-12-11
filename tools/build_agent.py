"""Build the device agent as one file, `anpr-agent.pyz`, and its SHA-256 beside it.

    uv run python tools/build_agent.py apps/web/dist

The hub serves both files like the installer. The gate needs only Python 3.10 or newer.
"""

from __future__ import annotations

import hashlib
import shutil
import sys
import tempfile
import zipapp
from pathlib import Path

SOURCE = Path(__file__).resolve().parents[1] / "apps/agent/src/anpr_agent"
NAME = "anpr-agent.pyz"


def build(out_dir: Path, source: Path = SOURCE) -> Path:
    out_dir.mkdir(parents=True, exist_ok=True)
    target = out_dir / NAME
    with tempfile.TemporaryDirectory() as work:
        shutil.copytree(
            source, Path(work) / "anpr_agent", ignore=shutil.ignore_patterns("__pycache__")
        )
        zipapp.create_archive(
            work, target, interpreter="/usr/bin/env python3", main="anpr_agent.cli:main"
        )
    digest = hashlib.sha256(target.read_bytes()).hexdigest()
    (out_dir / f"{NAME}.sha256").write_text(f"{digest}  {NAME}\n")
    return target


def main(argv: list[str]) -> int:
    if len(argv) != 2:
        sys.stderr.write("usage: build_agent.py <output folder>\n")
        return 2
    sys.stdout.write(f"{build(Path(argv[1]))}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
