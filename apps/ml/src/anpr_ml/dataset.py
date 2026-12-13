"""Turn reviewed images into an Ultralytics training dataset on disk."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Iterable, Sequence
from pathlib import Path

import yaml
from anpr_core.exam import leaks_exam
from anpr_core.front_rules import PLATE as PLATE_CLASS
from anpr_core.front_rules import TRUCK_FRONT as FRONT_CLASS
from anpr_core.labels import Annotation, format_yolo
from anpr_core.ports import ObjectStore
from anpr_core.rear_proposals import is_rear_proposal
from anpr_core.records import ImageRecord, ReviewStatus
from anpr_core.splits import NOT_CHECKED, Split, place_records
from anpr_core.tasks import PLATE as PLATE_TASK
from anpr_core.tasks import TRUCK_FRONT, Task
from pydantic import BaseModel, ConfigDict

LOOSE_PLATE_BOX = "loose_plate_box"


class DatasetError(ValueError):
    """The dataset cannot be built (nothing to train on, or the target folder is in use)."""


class DatasetManifest(BaseModel):
    """What went into a dataset. `version` changes whenever an image, a split or a label does."""

    model_config = ConfigDict(frozen=True)

    version: str
    # Identifies the golden images and their labels only, so two models can be compared fairly.
    golden_version: str | None
    task: str
    class_name: str
    counts: dict[str, int]
    image_ids: dict[str, list[str]]
    negative_copies: int = 0  # extra training copies of not-front pictures
    # Checked pictures the split rules kept out, by reason. Read it before training: when a lot of
    # pictures are left out, the training set is much smaller than the review count suggests.
    left_out: dict[str, int] = {}

    @property
    def training_size(self) -> int:
        """How many pictures one training epoch sees: the train split plus the negative copies."""
        return self.counts["train"] + self.negative_copies

    @property
    def negative_share(self) -> float:
        """The share of one epoch that is repeated not-front copies (the plan aims at 10 to 15%)."""
        return self.negative_copies / self.training_size if self.training_size else 0.0


def backend_trusted(records: Sequence[ImageRecord], task: Task) -> tuple[list[ImageRecord], int]:
    """What a finder may train on besides people's work: boxes from captures the backend confirmed.

    A picture nobody has checked trains when the backend confirmed its digits; its label is the box
    the gate found for this task (the plate that read them, or the front around it). The plate
    finder also stops training on pictures only the AI accepted; the count is how many.
    """
    is_plate = task.class_name == PLATE_TASK.class_name
    ai_only = 0
    trusted: list[ImageRecord] = []
    for record in records:
        waiting = record.status in (ReviewStatus.PROPOSED, ReviewStatus.NEW)
        waiting = waiting and not is_rear_proposal(record)  # a rear is never a front
        ai_accepted = record.status is ReviewStatus.AUTO_ACCEPTED
        box = None
        if record.backend_digits is not None:
            box = record.backend_plate if is_plate else record.backend_front
        if box is not None and (waiting or (ai_accepted and is_plate)):
            label = Annotation(class_id=PLATE_CLASS if is_plate else FRONT_CLASS, box=box)
            update = {"status": ReviewStatus.AUTO_ACCEPTED, "annotations": [label]}
            trusted.append(record.model_copy(update=update))
        elif ai_accepted and is_plate:
            ai_only += 1
            update = {"status": ReviewStatus.PROPOSED, "annotations": []}
            trusted.append(record.model_copy(update=update))
        else:
            trusted.append(record)
    return trusted, ai_only


def export_dataset(
    records: Sequence[ImageRecord],
    store: ObjectStore,
    out_dir: Path,
    task: Task,
    *,
    golden_ids: Iterable[str] = (),
    val_fraction: float = 0.15,
    seed: str = "v2",
    negative_repeat: int = 0,
) -> DatasetManifest:
    """Write images, YOLO labels and the yaml files for one task.

    The labels keep only the task's class, renumbered to 0. Reviewed images with no object of
    that class are kept as background images (an empty label file), which teaches the model what
    is *not* a plate. With `negative_repeat`, the front task also gets that many extra copies of
    every not-front picture in the train split, so the few hard negatives are seen more often (the
    copies are not new pictures; the manifest counts them apart). The golden images get their
    own yaml (`golden.yaml`) for evaluation. Pictures the backend confirmed also train (see
    `backend_trusted`).
    """
    if out_dir.exists() and any(out_dir.iterdir()):
        raise DatasetError(f"output folder is not empty: {out_dir}")

    left_out: dict[str, int] = {}
    if task.class_name == PLATE_TASK.class_name:
        loose = [r for r in records if r.plate_box_loose and not (r.golden or r.exam)]
        if loose:
            left_out[LOOSE_PLATE_BOX] = len(loose)
            loose_ids = {r.id for r in loose}
            records = [r for r in records if r.id not in loose_ids]
    records, ai_only = backend_trusted(records, task)
    if ai_only:
        left_out["ai_only"] = ai_only
    placed = place_records(records, golden_ids=golden_ids, val_fraction=val_fraction, seed=seed)
    splits: dict[str, Split] = {record_id: place.split for record_id, place in placed.items()}
    for place in placed.values():
        if place.reason and place.reason != NOT_CHECKED:
            left_out[place.reason] = left_out.get(place.reason, 0) + 1
    # A rear or side that someone rejected as "not a front" teaches the front finder what to ignore,
    # but a plate may well be visible on it, so it is no example of "no plate" for the plate task.
    skip_not_fronts = task.class_name != TRUCK_FRONT.class_name
    used = [
        r for r in records if splits[r.id] != "excluded" and not (skip_not_fronts and r.background)
    ]
    leaked = leaks_exam(records, [r.id for r in used])
    if leaked:  # the split already keeps them out, so this is a guard against a future change
        raise DatasetError(f"exam images would be trained on: {leaked}")
    if not any(splits[r.id] == "train" for r in used) or not any(
        splits[r.id] == "val" for r in used
    ):
        raise DatasetError("need at least one train image and one validation image")

    hub_to_model = {hub: index for index, hub in task.model_classes.items()}
    ids_by_split: dict[str, list[str]] = {"train": [], "val": [], "golden": []}
    fingerprint = hashlib.sha1(
        f"{task.name}|{seed}|{negative_repeat}".encode(), usedforsecurity=False
    )
    negative_copies = 0
    golden_fingerprint = hashlib.sha1(f"golden|{task.name}".encode(), usedforsecurity=False)

    for record in sorted(used, key=lambda r: r.id):
        split = splits[record.id]
        labels = _labels_for_task(record, hub_to_model)
        _write_image_and_labels(store, out_dir, record, split, labels)
        ids_by_split[split].append(record.id)
        if split == "train" and record.background and not skip_not_fronts:  # front task
            for copy in range(1, negative_repeat + 1):
                _write_image_and_labels(
                    store, out_dir, record, split, labels, f"{record.id}__r{copy}"
                )
                negative_copies += 1
        fingerprint.update(f"|{record.id}|{split}|{labels}".encode())
        if split == "golden":
            golden_fingerprint.update(f"|{record.id}|{labels}".encode())

    manifest = DatasetManifest(
        version=fingerprint.hexdigest()[:12],
        golden_version=golden_fingerprint.hexdigest()[:12] if ids_by_split["golden"] else None,
        task=task.name,
        class_name=task.class_name,
        counts={name: len(ids) for name, ids in ids_by_split.items()},
        image_ids=ids_by_split,
        negative_copies=negative_copies,
        left_out=left_out,
    )
    _write_yaml_files(out_dir, task, has_golden=bool(ids_by_split["golden"]))
    (out_dir / "manifest.json").write_text(manifest.model_dump_json(indent=2), encoding="utf-8")
    return manifest


def _labels_for_task(record: ImageRecord, hub_to_model: dict[int, int]) -> str:
    trusted = record.training_labels()
    if trusted is None:  # cannot happen for non-excluded images; guards a future change
        raise DatasetError(f"image {record.id} has no trusted labels")
    own = [
        Annotation(
            class_id=hub_to_model[a.class_id], box=a.box, confidence=a.confidence, origin=a.origin
        )
        for a in trusted
        if a.class_id in hub_to_model
    ]
    return format_yolo(own)


def _write_image_and_labels(
    store: ObjectStore,
    out_dir: Path,
    record: ImageRecord,
    split: Split,
    labels: str,
    name: str | None = None,
) -> None:
    name = name or record.id
    image_path = out_dir / "images" / split / f"{name}.jpg"
    label_path = out_dir / "labels" / split / f"{name}.txt"
    image_path.parent.mkdir(parents=True, exist_ok=True)
    label_path.parent.mkdir(parents=True, exist_ok=True)
    image_path.write_bytes(store.read_bytes(record.uri))
    label_path.write_text(labels, encoding="utf-8")


def _write_yaml_files(out_dir: Path, task: Task, *, has_golden: bool) -> None:
    base = {
        "path": str(out_dir.resolve()),
        "train": "images/train",
        "names": dict(enumerate(task.class_names)),
    }
    (out_dir / "data.yaml").write_text(
        yaml.safe_dump({**base, "val": "images/val"}, sort_keys=False), encoding="utf-8"
    )
    if has_golden:
        (out_dir / "golden.yaml").write_text(
            yaml.safe_dump({**base, "val": "images/golden"}, sort_keys=False), encoding="utf-8"
        )


def read_manifest(out_dir: Path) -> DatasetManifest:
    return DatasetManifest.model_validate(json.loads((out_dir / "manifest.json").read_text()))
