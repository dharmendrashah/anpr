"""Assign images to train, validation or the frozen golden test set without leakage."""

from __future__ import annotations

import hashlib
from collections.abc import Callable, Iterable, Mapping, Sequence
from typing import Literal, NamedTuple

from anpr_core.edge import parse_time
from anpr_core.exam import ExamKeys, plate_digits_of
from anpr_core.records import ImageRecord, ReviewStatus

Split = Literal["train", "val", "golden", "excluded"]

_BUCKETS = 10_000

# Why a picture is left out of train and validation.
TOUCHES_EXAM = "touches_exam"
TOUCHES_GOLDEN = "touches_golden"
NOT_CHECKED = "not_checked"
AUTO_ACCEPTED_IN_VAL = "auto_accepted_in_validation"


class Placement(NamedTuple):
    split: Split
    reason: str  # empty unless the split is "excluded"


def assign_splits(
    records: Sequence[ImageRecord],
    *,
    golden_ids: Iterable[str] = (),
    val_fraction: float = 0.15,
    seed: str = "v2",
) -> dict[str, Split]:
    """Return a split for every record id. See `place_records` for the rules."""
    placed = place_records(records, golden_ids=golden_ids, val_fraction=val_fraction, seed=seed)
    return {record_id: place.split for record_id, place in placed.items()}


def place_records(
    records: Sequence[ImageRecord],
    *,
    golden_ids: Iterable[str] = (),
    val_fraction: float = 0.15,
    seed: str = "v2",
) -> dict[str, Placement]:
    """Return a split, and the reason for an exclusion, for every record id.

    - One vehicle gets one split. A vehicle is the groups (gate, day) that share typed or
      backend-confirmed plate digits, so the same truck on another day or at another gate never
      sits on both sides of the train/validation line. Time is not used here: a busy gate would
      chain every picture of a day into one vehicle.
    - The golden set is chosen by id and must be human-reviewed. A picture that touches a golden
      picture (same group, same plate digits, same gate within ten minutes) is `excluded`, so the
      test vehicles never leak into training.
    - Exam images and what touches them are `excluded` (see `anpr_core.exam`), except a golden
      picture: it stays golden even when its truck is also in the exam (both stay out of training).
    - Images that are not trusted yet (no human review, not auto-accepted) are `excluded`.
    - Validation is people's work only: a vehicle with no human-reviewed picture is never put in
      validation, and an auto-accepted picture of a validation vehicle is `excluded`.
    - The split of a vehicle depends only on the seed and its groups, so adding pictures of known
      vehicles never moves an existing one.
    """
    if not 0.0 < val_fraction < 1.0:
        raise ValueError("val_fraction must be between 0 and 1")

    golden = frozenset(golden_ids)
    _check_golden(golden, {record.id: record for record in records})
    exam = ExamKeys(records)
    golden_keys = ExamKeys(records, lambda r: r.id in golden)
    vehicle_of = _vehicles(records)
    reviewed_vehicles = {vehicle_of[r.group] for r in records if r.status is ReviewStatus.REVIEWED}

    result: dict[str, Placement] = {}
    for record in records:
        if record.id in golden and not record.exam:
            result[record.id] = Placement("golden", "")
        elif exam.touches(record):
            result[record.id] = Placement("excluded", TOUCHES_EXAM)
        elif golden_keys.touches(record):
            result[record.id] = Placement("excluded", TOUCHES_GOLDEN)
        elif record.training_labels() is None:
            result[record.id] = Placement("excluded", NOT_CHECKED)
        else:
            vehicle = vehicle_of[record.group]
            split = _hashed_split(vehicle, seed, val_fraction)
            if split == "val" and vehicle not in reviewed_vehicles:
                split = "train"
            if split == "val" and record.status is ReviewStatus.AUTO_ACCEPTED:
                result[record.id] = Placement("excluded", AUTO_ACCEPTED_IN_VAL)
            else:
                result[record.id] = Placement(split, "")
    return result


def _vehicles(records: Sequence[ImageRecord]) -> dict[str, str]:
    """Map every group to its vehicle: the smallest group name among groups sharing plate digits."""
    parent: dict[str, str] = {}

    def find(group: str) -> str:
        while parent[group] != group:
            parent[group] = parent[parent[group]]
            group = parent[group]
        return group

    first_group_of: dict[str, str] = {}
    for record in records:
        parent.setdefault(record.group, record.group)
        digits = plate_digits_of(record)
        if digits is None:
            continue
        other = first_group_of.setdefault(digits, record.group)
        low, high = sorted((find(record.group), find(other)))
        parent[high] = low
    return {group: find(group) for group in parent}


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


class FrontExamPick(NamedTuple):
    false_fronts: list[str]  # not-fronts the chosen finder keeps: what a better finder must fix
    rejected: list[str]  # not-fronts it already rejects: they must not start to be accepted
    near_fronts: list[str]  # close-enough fronts it keeps: what a better finder must not lose


def choose_front_exam(
    records: Sequence[ImageRecord],
    kept: Mapping[str, bool],
    *,
    false_fronts: int = 27,
    rejected: int = 33,
    near_fronts: int = 160,
    seed: str = "exam-v2",
) -> FrontExamPick:
    """Pick the images for a front exam, split by what the chosen finder decides on each.

    `kept` says whether the chosen finder, under the rule the gates run, keeps a front on each
    picture; a picture it has no answer for is not picked. The rules are those of `choose_exam`
    (checked gate captures, one per truck), except that a truck may also be in the golden set.
    Pictures already in the exam count toward each target. Asking twice gives the same images.
    """
    if min(false_fronts, rejected, near_fronts) < 0:
        raise ValueError("counts must not be negative")
    in_exam = [r for r in records if r.exam]
    taken_groups = {r.group for r in in_exam}
    candidates = [
        r
        for r in records
        if r.status is ReviewStatus.REVIEWED
        and r.event_id is not None
        and r.id in kept
        and not r.exam
        and not r.golden
        and r.group not in taken_groups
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

    def have(background: bool, keeps: bool) -> int:
        return sum(r.background == background and kept.get(r.id, False) == keeps for r in in_exam)

    non_fronts = [r for r in candidates if r.background]
    near = [r for r in candidates if not r.background and r.near_enough is True and kept[r.id]]
    return FrontExamPick(
        false_fronts=pick([r for r in non_fronts if kept[r.id]], false_fronts - have(True, True)),
        rejected=pick([r for r in non_fronts if not kept[r.id]], rejected - have(True, False)),
        near_fronts=pick(near, near_fronts - have(False, True)),
    )
