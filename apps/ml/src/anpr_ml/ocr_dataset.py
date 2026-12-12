"""Cut the typed plates out of the reviewed photos and write them as a reading data set."""

from __future__ import annotations

import hashlib
import io
import json
from collections.abc import Sequence
from pathlib import Path

import numpy as np
from anpr_core.boxes import Box
from anpr_core.exam import ExamKeys, leaks_exam
from anpr_core.ocr import OcrSplit, assign_ocr_splits, is_readable_sample, split_plate
from anpr_core.ports import ObjectStore
from anpr_core.records import (
    MAX_PLATE_DIGITS,
    MIN_BACKEND_DIGITS,
    ImageRecord,
    ReviewStatus,
    suggest_plate,
)
from PIL import Image
from pydantic import BaseModel, ConfigDict

from anpr_ml.dataset import DatasetError

PLATE_WIDTH = 192  # every plate is resized to this, whatever size it was in the photo
PLATE_HEIGHT = 64
MARGIN = 0.08  # a little of the surroundings, so the edge of the plate is not cut


class OcrItem(BaseModel):
    model_config = ConfigDict(frozen=True)

    id: str
    split: str
    text: str
    file: str  # relative to the data set folder
    edge_strength: float


class OcrManifest(BaseModel):
    """What went into a reading data set. `golden_version` identifies the test plates and texts;
    `live_version` the newest passes kept for the second test."""

    model_config = ConfigDict(frozen=True)

    version: str
    golden_version: str | None
    live_version: str | None = None
    counts: dict[str, int]
    items: list[OcrItem]

    def of_split(self, split: str) -> list[OcrItem]:
        return [item for item in self.items if item.split == split]


def edge_strength(plate: Image.Image) -> float:
    """How sharp a plate is: strong sideways edges relative to its own contrast.

    Smeared plates score about 0.5 to 1.0 and readable ones mostly 1.2 to 2.5.
    """
    gray = np.asarray(plate.convert("L"), dtype=np.float32)
    sideways = np.abs(gray[:, 2:] - gray[:, :-2])
    contrast = float(np.percentile(gray, 95) - np.percentile(gray, 5)) + 1.0
    # x4: a 3x3 Sobel filter responds four times as strongly to a clean edge, and the thresholds
    # in `anpr_core.ocr` were measured with that filter
    return float(np.percentile(sideways, 95) / contrast) * 4


def cut_plate(photo: bytes, record: ImageRecord) -> Image.Image:
    """The plate of a reviewed image, cut from the full frame and resized."""
    boxes = [a for a in record.annotations if a.class_id == 0]
    if not boxes:
        raise DatasetError(f"image {record.id} has no plate box")
    box = max(boxes, key=lambda a: a.box.w * a.box.h).box
    try:
        return cut_plate_from_image(Image.open(io.BytesIO(photo)).convert("RGB"), box)
    except DatasetError as error:
        raise DatasetError(f"the plate box of image {record.id} is too small to cut out") from error


def cut_plate_from_image(frame: Image.Image, box: Box) -> Image.Image:
    """The plate inside `box`, cut from a full frame with a small margin and resized.

    The training data and the gate devices both use this, so the reader sees the same kind of
    picture in both places.
    """
    width, height = frame.size
    half_w, half_h = box.w * (1 + MARGIN) / 2, box.h * (1 + MARGIN) / 2
    area = (
        max(0, int((box.cx - half_w) * width)),
        max(0, int((box.cy - half_h) * height)),
        min(width, int((box.cx + half_w) * width)),
        min(height, int((box.cy + half_h) * height)),
    )
    if area[2] - area[0] < 8 or area[3] - area[1] < 4:
        raise DatasetError("the plate box is too small to cut out")
    return frame.crop(area).resize((PLATE_WIDTH, PLATE_HEIGHT), Image.Resampling.LANCZOS)


VERIFIED = "verified"  # digits the backend confirmed: clean, but digits only and not typed
MAX_VERIFIED_PER_PLATE = 8  # one truck passes many times; it should not dominate
WEAK = "weak"  # plates labelled only with the digits the old reader saw: noisy, for pretraining


def weak_samples(
    records: Sequence[ImageRecord], typed_ids: set[str], golden_digits: set[str]
) -> list[str]:
    """Ids of photos whose plate was never typed but has a device read worth pretraining on.

    The text is the device's digits (its letters are mostly wrong, so they are dropped). A photo is
    left out when it is golden, was typed already, is marked unreadable, or reads like a golden
    plate: pretraining must never see the test.
    """
    exam = ExamKeys(records)
    chosen = []
    for record in records:
        if record.id in typed_ids or record.golden or record.plate_unreadable:
            continue
        if exam.touches(record):
            continue
        if record.status not in (ReviewStatus.REVIEWED, ReviewStatus.AUTO_ACCEPTED):
            continue
        if not any(a.class_id == 0 for a in record.annotations):
            continue
        suggestion = suggest_plate(record.uri)
        digits = split_plate(suggestion)[0] if suggestion else ""
        if (
            MIN_BACKEND_DIGITS <= len(digits) <= MAX_PLATE_DIGITS
            and digits not in golden_digits
            and digits not in exam.digits  # the device read can name an exam plate too
        ):
            chosen.append(record.id)
    return chosen


LIVE = "live"  # the newest backend-confirmed passes: a second test, never trained on
LIVE_SHARE = 0.2  # of the passes, the newest ones, so training keeps most of them
LIVE_MAX = 60


def _confirmed_untyped(records: Sequence[ImageRecord], typed_ids: set[str]) -> list[ImageRecord]:
    exam = ExamKeys(records)
    return [
        r
        for r in records
        if r.backend_digits is not None
        and r.backend_plate is not None
        and r.id not in typed_ids
        and r.plate_text is None
        and not (r.golden or r.plate_unreadable or exam.touches(r))
    ]


def live_samples(records: Sequence[ImageRecord], typed_ids: set[str]) -> list[str]:
    """Ids of the newest passes the backend confirmed and nobody typed. They are the live test.

    A plate may repeat here and in training: live traffic repeats too.
    """
    passes = sorted(
        _confirmed_untyped(records, typed_ids), key=lambda r: (r.captured_at or "", r.id)
    )
    size = min(LIVE_MAX, int(len(passes) * LIVE_SHARE))
    return [r.id for r in passes[len(passes) - size :]]


def verified_samples(
    records: Sequence[ImageRecord], typed_ids: set[str], live_ids: set[str]
) -> list[str]:
    """Ids of photos the backend confirmed and nobody typed, at most a few per plate number.

    The live test passes are left out. A plate that looks like a golden or validation plate is
    allowed: the owner chose to let the reader learn the trucks that really pass.
    """
    taken: dict[str, int] = {}
    chosen = []
    for record in sorted(_confirmed_untyped(records, typed_ids), key=lambda r: r.id):
        assert record.backend_digits is not None
        digits = record.backend_digits
        if record.id in live_ids or taken.get(digits, 0) >= MAX_VERIFIED_PER_PLATE:
            continue
        taken[digits] = taken.get(digits, 0) + 1
        chosen.append(record.id)
    return chosen


def export_ocr_dataset(
    records: Sequence[ImageRecord],
    store: ObjectStore,
    out_dir: Path,
    *,
    val_fraction: float = 0.15,
    seed: str = "ocr-v1",
) -> OcrManifest:
    """Write one PNG per typed plate under train, val and golden, and a manifest of them all."""
    splits: dict[str, OcrSplit] = assign_ocr_splits(records, val_fraction=val_fraction, seed=seed)
    by_id = {r.id: r for r in records if is_readable_sample(r)}
    out_dir.mkdir(parents=True, exist_ok=True)
    items: list[OcrItem] = []
    for record_id in sorted(splits):
        split = splits[record_id]
        if split == "excluded":
            continue
        record = by_id[record_id]
        text = record.plate_text or ""
        plate = cut_plate(store.read_bytes(record.uri), record)
        relative = f"{split}/{record_id}.png"
        target = out_dir / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        plate.save(target)
        items.append(
            OcrItem(
                id=record_id,
                split=split,
                text=text,
                file=relative,
                edge_strength=edge_strength(plate),
            )
        )
    typed_ids = set(splits)
    golden_digits = {split_plate(i.text)[0] for i in items if i.split == "golden"}
    all_records = {r.id: r for r in records}
    live_ids = live_samples(records, typed_ids)
    for kind, ids in (
        (LIVE, live_ids),
        (VERIFIED, verified_samples(records, typed_ids, set(live_ids))),
    ):
        for record_id in ids:
            record = all_records[record_id]
            assert record.backend_plate is not None
            assert record.backend_digits is not None
            try:
                plate = cut_plate_from_image(
                    Image.open(io.BytesIO(store.read_bytes(record.uri))).convert("RGB"),
                    record.backend_plate,
                )
            except (DatasetError, FileNotFoundError):
                continue  # a missing picture or a box too small to cut is not worth stopping for
            relative = f"{kind}/{record_id}.png"
            (out_dir / kind).mkdir(parents=True, exist_ok=True)
            plate.save(out_dir / relative)
            items.append(
                OcrItem(
                    id=record_id,
                    split=kind,
                    text=record.backend_digits,
                    file=relative,
                    edge_strength=edge_strength(plate),
                )
            )
    for record_id in weak_samples(records, typed_ids, golden_digits):
        record = all_records[record_id]
        suggestion = suggest_plate(record.uri) or ""
        try:
            plate = cut_plate(store.read_bytes(record.uri), record)
        except DatasetError:
            continue  # a box too small to cut is not worth stopping for
        relative = f"{WEAK}/{record_id}.png"
        (out_dir / WEAK).mkdir(parents=True, exist_ok=True)
        plate.save(out_dir / relative)
        items.append(
            OcrItem(
                id=record_id,
                split=WEAK,
                text=split_plate(suggestion)[0],
                file=relative,
                edge_strength=edge_strength(plate),
            )
        )
    counts = {
        name: sum(i.split == name for i in items)
        for name in ("train", "val", "golden", LIVE, VERIFIED, WEAK)
    }
    if counts["train"] == 0:
        raise DatasetError(
            "there are no typed plates to train on yet; type the plate numbers first"
        )
    leaked = leaks_exam(records, [i.id for i in items])
    if leaked:  # the splits already keep them out; this guards against a future change
        raise DatasetError(f"exam images would be trained on: {leaked}")
    golden = sorted((i.id, i.text) for i in items if i.split == "golden")
    golden_version = (
        hashlib.sha1(json.dumps(golden).encode(), usedforsecurity=False).hexdigest()[:12]
        if golden
        else None
    )
    live = sorted((i.id, i.text) for i in items if i.split == LIVE)
    live_version = (
        hashlib.sha1(json.dumps(live).encode(), usedforsecurity=False).hexdigest()[:12]
        if live
        else None
    )
    everything = sorted((i.id, i.split, i.text) for i in items)
    version = hashlib.sha1(json.dumps(everything).encode(), usedforsecurity=False).hexdigest()[:12]
    manifest = OcrManifest(
        version=version,
        golden_version=golden_version,
        live_version=live_version,
        counts=counts,
        items=items,
    )
    (out_dir / "manifest.json").write_text(manifest.model_dump_json(indent=2))
    return manifest
