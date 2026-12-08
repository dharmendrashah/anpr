"""Which model file is which: the same id the hub's model registry gives the same weights."""

from __future__ import annotations

import hashlib
from pathlib import Path

CHUNK = 1024 * 1024


def model_id(task: str, weights: Path) -> str:
    """`<task>-<first 10 hex of the file's SHA-1>`, as the hub names a registered model."""
    digest = hashlib.sha1(usedforsecurity=False)
    with weights.open("rb") as handle:
        while chunk := handle.read(CHUNK):
            digest.update(chunk)
    return f"{task}-{digest.hexdigest()[:10]}"
