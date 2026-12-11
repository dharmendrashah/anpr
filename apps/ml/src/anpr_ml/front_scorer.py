"""Run a champion and a candidate front detector over the exam and score them.

The rule is `anpr_core.front_exam`; the "does the gate keep this front" decision is
`anpr_core.front_rules.accept_front`, the same one the edge uses. This file only finds the
images, asks the two detectors, and hands the answers to the rule.
"""

from __future__ import annotations

import json
from collections.abc import Sequence
from dataclasses import dataclass

from anpr_core.front_exam import ExamItem, FrontExamResult, Truth, score_front_exam
from anpr_core.front_rules import accept_front
from anpr_core.models import ModelRecord, ModelStatus
from anpr_core.ports import Detector, ModelRepository, ObjectStore
from anpr_core.records import ImageRecord


class FrozenExamError(ValueError):
    """The exam list on disk no longer matches the images it names."""


@dataclass(frozen=True)
class ScoreRun:
    result: FrontExamResult
    exam_images: int
    ignored: list[str]  # exam images with no clear answer (a front not marked near enough)
    added_since_freeze: list[str]  # flagged as exam after the list was frozen; not scored


def exam_truth(record: ImageRecord) -> Truth | None:
    """What a person said this exam image shows, or None when it is not a clear answer."""
    if record.background:
        return "non_front"
    if record.near_enough is True:
        return "near_front"
    return None


def freeze_exam(records: Sequence[ImageRecord], stored: Sequence[str] | None) -> list[str]:
    """The exam as a fixed list of image ids.

    With nothing stored yet, the images flagged as exam now become the list. With a stored list,
    that list stands, and each image on it must still be flagged and still carry its answer.
    """
    flagged = sorted(r.id for r in records if r.exam)
    if stored is None:
        return flagged
    by_id = {r.id: r for r in records}
    for image_id in stored:
        record = by_id.get(image_id)
        if record is None or not record.exam:
            raise FrozenExamError(f"{image_id} is on the frozen exam but is no longer flagged")
    return list(stored)


def load_or_freeze_exam(
    records: Sequence[ImageRecord], store: ObjectStore, uri: str
) -> tuple[list[str], bool]:
    """The frozen exam list and whether this call created it. The first run writes the file."""
    try:
        stored: list[str] | None = json.loads(store.read_bytes(uri))
    except FileNotFoundError:
        stored = None
    ids = freeze_exam(records, stored)
    if stored is None:
        store.write_bytes(uri, json.dumps(ids).encode())
    return ids, stored is None


def record_front_exam(
    models: ModelRepository, candidate_id: str, result: FrontExamResult, ref: str
) -> ModelRecord:
    """Keep the exam score on the candidate's model record, which is what a pilot release reads."""
    candidate = models.get(candidate_id)
    if candidate is None:
        raise KeyError(f"unknown model {candidate_id!r}")
    if candidate.task != "truck_front" or candidate.status is not ModelStatus.CANDIDATE:
        raise ValueError(f"{candidate_id} is not a truck_front candidate")
    scored = candidate.model_copy(update={"front_exam": result, "front_exam_ref": ref})
    models.save(scored)
    return scored


def _accepts(detector: Detector, image: bytes) -> bool:
    # The detector already applies the gate's confidence floor, so any box it returns counts.
    return accept_front(detector.detect(image), threshold=0.0) is not None


def score_front_detectors(
    records: Sequence[ImageRecord],
    frozen_ids: Sequence[str],
    store: ObjectStore,
    champion: Detector,
    candidate: Detector,
) -> ScoreRun:
    by_id = {r.id: r for r in records}
    items: list[ExamItem] = []
    ignored: list[str] = []
    for image_id in frozen_ids:
        record = by_id[image_id]
        truth = exam_truth(record)
        if truth is None:
            ignored.append(image_id)
            continue
        image = store.read_bytes(record.uri)
        items.append(
            ExamItem(
                id=image_id,
                truth=truth,
                champion_accepts=_accepts(champion, image),
                candidate_accepts=_accepts(candidate, image),
            )
        )
    frozen = set(frozen_ids)
    for record in records:
        if record.exam or not record.background or record.id in frozen:
            continue
        image = store.read_bytes(record.uri)
        if _accepts(champion, image):
            continue  # a champion false front belongs to the exam's own count, not this set
        items.append(
            ExamItem(
                id=record.id,
                truth="non_front",
                champion_accepts=False,
                candidate_accepts=_accepts(candidate, image),
                source="rejected",
            )
        )
    return ScoreRun(
        result=score_front_exam(items),
        exam_images=len(frozen_ids) - len(ignored),
        ignored=ignored,
        added_since_freeze=sorted(r.id for r in records if r.exam and r.id not in frozen),
    )
