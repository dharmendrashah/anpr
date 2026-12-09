"""Assign images to train, validation or the frozen golden test set without leakage."""

from __future__ import annotations

import hashlib
from collections.abc import Iterable, Sequence
from typing import Literal

from anpr_core.records import ImageRecord, ReviewStatus

Split = Literal["train", "val", "golden", "excluded"]

_BUCKETS = 10_000


def assign_splits(
    records: Sequence[ImageRecord],
    *,
    golden_ids: Iterable[str] = (),
    val_fraction: float = 0.15,
    seed: str = "v1",
) -> dict[str, Split]:
    """Return a split for every record id.

    - Every image of one group (one vehicle) gets the same split, so near-duplicate frames never
      sit on both sides of the train/validation line.
    - The golden set is chosen by id and must be human-reviewed. The other images of a golden
      group are `excluded`, so the test vehicles never leak into training.
    - Images that are not trusted yet (no human review, not auto-accepted) are `excluded`.
    - The split of a group depends only on the seed and the group, so adding new images never
      moves an existing one.
    """
    if not 0.0 < val_fraction < 1.0:
        raise ValueError("val_fraction must be between 0 and 1")

    golden = frozenset(golden_ids)
    by_id = {record.id: record for record in records}
    _check_golden(golden, by_id)
    golden_groups = {by_id[record_id].group for record_id in golden}

    result: dict[str, Split] = {}
    for record in records:
        if record.group in golden_groups:
            result[record.id] = "golden" if record.id in golden else "excluded"
        elif record.training_labels() is None:
            result[record.id] = "excluded"
        else:
            result[record.id] = _hashed_split(record.group, seed, val_fraction)
    return result


def _check_golden(golden: frozenset[str], by_id: dict[str, ImageRecord]) -> None:
    unknown = sorted(golden - by_id.keys())
    if unknown:
        raise ValueError(f"golden ids not found: {unknown}")
    not_human = sorted(i for i in golden if by_id[i].status is not ReviewStatus.REVIEWED)
    if not_human:
        raise ValueError(f"golden images must be human-reviewed: {not_human}")


def _hashed_split(group: str, seed: str, val_fraction: float) -> Split:
    digest = hashlib.sha1(f"{seed}:{group}".encode(), usedforsecurity=False).digest()
    bucket = int.from_bytes(digest[:4], "big") % _BUCKETS
    return "val" if bucket < val_fraction * _BUCKETS else "train"


def choose_golden(
    records: Sequence[ImageRecord], count: int, *, seed: str = "golden-v1"
) -> list[str]:
    """Pick up to `count` human-reviewed images for the golden test set.

    One image per vehicle (group), so the set is not many copies of the same truck, taken in turn
    from each device so every camera is represented. The choice depends only on the seed and the
    ids, so asking again gives the same images. Images already golden are not picked again, and a
    vehicle that already has a golden image is skipped.
    """
    if count < 0:
        raise ValueError("count must not be negative")
    taken_groups = {r.group for r in records if r.golden}
    candidates = [
        r
        for r in records
        if r.status is ReviewStatus.REVIEWED
        and not r.golden
        and not r.background
        and r.group not in taken_groups
    ]
    first_of_group: dict[str, ImageRecord] = {}
    for record in sorted(candidates, key=lambda r: _order_key(seed, r.id)):
        first_of_group.setdefault(record.group, record)

    queues: dict[str, list[ImageRecord]] = {}
    for record in sorted(first_of_group.values(), key=lambda r: _order_key(seed, r.group)):
        queues.setdefault(record.device, []).append(record)

    chosen: list[str] = []
    devices = sorted(queues)
    while len(chosen) < count and any(queues.values()):
        for device in devices:
            if queues[device] and len(chosen) < count:
                chosen.append(queues[device].pop(0).id)
    return chosen


def _order_key(seed: str, value: str) -> str:
    return hashlib.sha1(f"{seed}:{value}".encode(), usedforsecurity=False).hexdigest()
