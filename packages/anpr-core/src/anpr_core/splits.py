"""Assign images to train, validation or the frozen golden test set without leakage."""

from __future__ import annotations

import hashlib
from collections.abc import Callable, Iterable, Sequence
from typing import Literal

from anpr_core.edge import parse_time
from anpr_core.exam import ExamKeys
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
    - Exam images, their group and their plate are `excluded` (see `anpr_core.exam`).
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
    exam = ExamKeys(records)

    result: dict[str, Split] = {}
    for record in records:
        if exam.touches(record):
            result[record.id] = "excluded"
        elif record.group in golden_groups:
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


def _unseen_since(
    records: Sequence[ImageRecord], since: str | None
) -> Callable[[ImageRecord], bool]:
    """A test for pictures no training run is known to have seen, given when the last run started.

    A picture passes when a person checked it after `since` and it does not touch (same group, same
    plate digits, same gate within ten minutes) a trainable picture that was checked earlier, or
    never by a person (an auto-accepted one). With no `since` every picture passes.
    """
    if since is None:
        return lambda record: True
    cutoff = parse_time(since)

    def checked_after(record: ImageRecord) -> bool:
        return record.reviewed_at is not None and parse_time(record.reviewed_at) > cutoff

    seen = ExamKeys(
        records,
        lambda r: (
            not (r.exam or r.golden) and r.training_labels() is not None and not checked_after(r)
        ),
    )
    return lambda record: checked_after(record) and not seen.touches(record)


def choose_golden(
    records: Sequence[ImageRecord],
    count: int,
    *,
    seed: str = "golden-v1",
    since: str | None = None,
) -> list[str]:
    """Pick up to `count` human-reviewed images for the golden test set.

    One image per vehicle (group), so the set is not many copies of the same truck, taken in turn
    from each device so every camera is represented. The choice depends only on the seed and the
    ids, so asking again gives the same images. Images already golden are not picked again, and a
    vehicle that already has a golden image is skipped. With `since` only pictures no training run
    is known to have seen are taken, and none that would push an exam picture's vehicle out.
    """
    if count < 0:
        raise ValueError("count must not be negative")
    taken_groups = {r.group for r in records if r.golden}
    unseen = _unseen_since(records, since)
    exam = ExamKeys(records)
    candidates = [
        r
        for r in records
        if r.status is ReviewStatus.REVIEWED
        and not r.golden
        and not r.exam
        and not r.background
        and r.group not in taken_groups
        and unseen(r)
        and not exam.touches(r)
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


def choose_exam(
    records: Sequence[ImageRecord],
    *,
    non_fronts: int = 25,
    fronts: int = 160,
    seed: str = "exam-v1",
    since: str | None = None,
) -> list[str]:
    """Pick the images to add so the exam reaches `non_fronts` non-fronts and `fronts` near fronts.

    Only checked gate captures can be picked (they have an `event_id`), by the lowest seeded hash
    of that id, one per truck. Fronts must have been judged close enough to read. Images already in
    the exam count toward the targets, golden images are never taken, and a truck already in the
    exam is not taken again. A picture that touches a golden picture (same vehicle, plate or time)
    is skipped, because the exam is tested first and would push that golden picture out of the
    golden set. With `since` only pictures no training run is known to have seen are taken, and
    `fronts` counts the fronts already in the exam. Asking twice gives the same images.
    """
    if non_fronts < 0 or fronts < 0:
        raise ValueError("counts must not be negative")
    in_exam = [r for r in records if r.exam]
    taken_groups = {r.group for r in in_exam}
    unseen = _unseen_since(records, since)
    golden = ExamKeys(records, lambda r: r.golden)
    candidates = [
        r
        for r in records
        if r.status is ReviewStatus.REVIEWED
        and r.event_id is not None
        and not r.exam
        and not r.golden
        and r.group not in taken_groups
        and unseen(r)
        and not golden.touches(r)
    ]

    def pick(pool: list[ImageRecord], want: int) -> list[str]:
        chosen: list[str] = []
        groups: set[str] = set()
        for record in sorted(pool, key=lambda r: _order_key(seed, r.event_id or "")):
            if len(chosen) >= want:
                break
            if record.group not in groups:
                groups.add(record.group)
                chosen.append(record.id)
        return chosen

    have_non = sum(r.background for r in in_exam)
    have_front = len(in_exam) - have_non
    return pick([r for r in candidates if r.background], non_fronts - have_non) + pick(
        [r for r in candidates if not r.background and r.near_enough is True], fronts - have_front
    )
