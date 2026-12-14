"""Reading the plate: the alphabet, how reads are scored, the data split, and the promotion rule.

Pure code with no machine-learning imports, so it is tested everywhere. The network itself lives
in `anpr_ml`.
"""

from __future__ import annotations

import hashlib
import re
from collections.abc import Iterable, Sequence
from typing import Literal

from anpr_core.exam import ExamKeys
from anpr_core.gate import Decision
from anpr_core.records import ImageRecord, ReviewStatus
from pydantic import BaseModel, ConfigDict, Field

OCR_TASK = "plate_ocr"  # the reader trained in the hub: digits and letters
DIGITS_TASK = "plate_digits"  # the digit reader the gates run: its `exact` is the digits only
READER_TASKS = (OCR_TASK, DIGITS_TASK)
DIGITS = "0123456789"
LETTERS = "ABCDEFGHIJKLMNOPQRSTUVWXYZ"
ALPHABET = DIGITS + LETTERS  # the network adds one more class, the CTC blank, at index 0

# How blurred a plate is, from how strong its edges are relative to its contrast (measured on
# 150 real plates: readable ones score 1.2 to 2.5, smeared ones 0.5 to 1.0).
BLUR_BUCKETS = ("sharp", "medium", "blurry")
SHARP_FROM = 1.3
MEDIUM_FROM = 0.8

OcrSplit = Literal["train", "val", "golden", "excluded"]


def blur_bucket(edge_strength: float) -> str:
    if edge_strength >= SHARP_FROM:
        return "sharp"
    return "medium" if edge_strength >= MEDIUM_FROM else "blurry"


def encode(text: str) -> list[int]:
    """Class numbers for the network, 1 to 36 (0 is the CTC blank). Raises for other characters."""
    try:
        return [ALPHABET.index(char) + 1 for char in text]
    except ValueError as error:
        raise ValueError(f"{text!r} has a character outside {ALPHABET!r}") from error


def decode(classes: Iterable[int]) -> str:
    """The text for class numbers; the blank (0) is skipped."""
    return "".join(ALPHABET[c - 1] for c in classes if c > 0)


_PLATE_PARTS = re.compile(r"([0-9]*)([A-Z]*)")


def split_plate(text: str) -> tuple[str, str]:
    """('625AK' becomes ('625', 'AK')). Anything that is not digits then letters gives ('', '')."""
    match = _PLATE_PARTS.fullmatch(text)
    return (match.group(1), match.group(2)) if match else ("", "")


def edit_distance(a: str, b: str) -> int:
    previous = list(range(len(b) + 1))
    for i, char_a in enumerate(a, 1):
        current = [i]
        for j, char_b in enumerate(b, 1):
            current.append(
                min(previous[j] + 1, current[j - 1] + 1, previous[j - 1] + (char_a != char_b))
            )
        previous = current
    return previous[-1]


class Read(BaseModel):
    """What the reader said about one plate, and the truth a person typed."""

    model_config = ConfigDict(frozen=True)

    truth: str
    text: str
    confidence: float = Field(ge=0.0, le=1.0)
    edge_strength: float  # how sharp the plate is, see BLUR_BUCKETS


class OcrBucket(BaseModel):
    model_config = ConfigDict(frozen=True)

    images: int = Field(ge=0)
    exact: float = Field(ge=0.0, le=1.0)


class OcrMetrics(BaseModel):
    """How well one reader reads one golden set."""

    model_config = ConfigDict(frozen=True)

    golden_version: str
    images: int = Field(ge=0)
    exact: float = Field(ge=0.0, le=1.0)  # the whole plate, digits and letters, exactly right
    digits_exact: float = Field(ge=0.0, le=1.0)
    letters_exact: float = Field(ge=0.0, le=1.0)
    char_accuracy: float = Field(ge=0.0, le=1.0)
    by_blur: dict[str, OcrBucket]
    # Of the reads the reader was at least 90% sure of, the share that were right. If this is
    # low the confidence cannot be trusted to hold back wrong plates.
    sure_reads: int = Field(ge=0)
    sure_exact: float = Field(ge=0.0, le=1.0)
    # The digits read exactly on the newest passes the backend confirmed (the live set). Those
    # passes were all read right by the reader in use, so this only catches a reader that got worse.
    live_version: str | None = None
    live_images: int = Field(default=0, ge=0)
    live_exact: float | None = Field(default=None, ge=0.0, le=1.0)
    # Exact reads by the kind of plate (colour), on the golden and the live plates together, so a
    # reader that gains on red plates cannot hide a loss on green ones. Empty when not measured.
    by_group: dict[str, OcrBucket] = Field(default_factory=dict)


SURE_CONFIDENCE = 0.9


def score_reads(reads: Sequence[Read], golden_version: str) -> OcrMetrics:
    if not reads:
        raise ValueError("there are no reads to score")
    n = len(reads)
    exact = sum(r.text == r.truth for r in reads)
    digits = sum(split_plate(r.text)[0] == split_plate(r.truth)[0] for r in reads)
    letters = sum(split_plate(r.text)[1] == split_plate(r.truth)[1] for r in reads)
    chars = sum(max(len(r.truth), len(r.text)) for r in reads)
    errors = sum(edit_distance(r.text, r.truth) for r in reads)
    buckets: dict[str, OcrBucket] = {}
    for name in BLUR_BUCKETS:
        members = [r for r in reads if blur_bucket(r.edge_strength) == name]
        if members:
            hits = sum(r.text == r.truth for r in members)
            buckets[name] = OcrBucket(images=len(members), exact=hits / len(members))
    sure = [r for r in reads if r.confidence >= SURE_CONFIDENCE]
    return OcrMetrics(
        golden_version=golden_version,
        images=n,
        exact=exact / n,
        digits_exact=digits / n,
        letters_exact=letters / n,
        char_accuracy=max(0.0, 1 - errors / max(1, chars)),
        by_blur=buckets,
        sure_reads=len(sure),
        sure_exact=(sum(r.text == r.truth for r in sure) / len(sure)) if sure else 0.0,
    )


def is_readable_sample(record: ImageRecord) -> bool:
    """A human-reviewed image with a typed plate number and a plate box to cut it out with."""
    return (
        record.status is ReviewStatus.REVIEWED
        and record.plate_text is not None
        and not record.plate_unreadable
        and any(a.class_id == 0 for a in record.annotations)
    )


def assign_ocr_splits(
    records: Sequence[ImageRecord], *, val_fraction: float = 0.15, seed: str = "ocr-v1"
) -> dict[str, OcrSplit]:
    """Split the typed plates into train, validation and the golden test set.

    The unit is the **plate number**, not the photo: every image of one plate goes to one side, so
    the reader is never tested on a plate it studied. Golden images are the golden set; other
    images of a golden plate are excluded from training altogether.
    """
    if not 0.0 < val_fraction < 1.0:
        raise ValueError("val_fraction must be between 0 and 1")
    exam = ExamKeys(records)
    samples = [r for r in records if is_readable_sample(r)]
    golden_texts = {r.plate_text for r in samples if r.golden}
    result: dict[str, OcrSplit] = {}
    for record in samples:
        if exam.touches(record):
            result[record.id] = "excluded"
        elif record.golden:
            result[record.id] = "golden"
        elif record.plate_text in golden_texts:
            result[record.id] = "excluded"
        else:
            digest = hashlib.sha1(f"{seed}:{record.plate_text}".encode(), usedforsecurity=False)
            bucket = int.from_bytes(digest.digest()[:4], "big") % 10_000
            result[record.id] = "val" if bucket < val_fraction * 10_000 else "train"
    return result


class OcrGateConfig(BaseModel):
    model_config = ConfigDict(frozen=True)

    min_images: int = 50  # a smaller golden set cannot separate two readers
    min_gain: float = 0.01  # whole-plate exact match must improve by at least this much
    min_exact: float = 0.5  # the first reader must already read at least this share of plates
    max_part_regression: float = 0.03  # digits or letters may not get worse by more than this
    require_live: bool = False  # the digit reader must also hold up on the newest passes
    min_live_images: int = 30
    min_group_images: int = 10  # a kind of plate is checked only when both readers saw this many
    max_group_regression: float = 0.1  # and it may not get worse by more than this


def _live_problems(
    candidate: OcrMetrics, champion: OcrMetrics | None, rules: OcrGateConfig
) -> list[str]:
    if candidate.live_exact is None or candidate.live_images < rules.min_live_images:
        return [
            f"only {candidate.live_images} recent passes to test on, "
            f"the rule needs at least {rules.min_live_images}"
        ]
    if champion is None:
        return []
    if champion.live_exact is None or champion.live_version != candidate.live_version:
        return ["the two readers were scored on different recent passes"]
    if candidate.live_exact < champion.live_exact:
        return [
            f"it reads {candidate.live_exact:.0%} of the recent passes exactly, "
            f"the chosen reader reads {champion.live_exact:.0%}"
        ]
    return []


def _group_problems(candidate: OcrMetrics, champion: OcrMetrics, rules: OcrGateConfig) -> list[str]:
    problems = []
    for name, was in champion.by_group.items():
        now = candidate.by_group.get(name)
        if now is None or min(was.images, now.images) < rules.min_group_images:
            continue
        if was.exact - now.exact > rules.max_group_regression:
            problems.append(
                f"it reads {now.exact:.0%} of the {name} plates exactly, "
                f"the chosen reader reads {was.exact:.0%}"
            )
    return problems


def decide_ocr(
    candidate: OcrMetrics, champion: OcrMetrics | None, config: OcrGateConfig | None = None
) -> Decision:
    """May this reader become the champion? All failed rules are reported."""
    rules = config or OcrGateConfig()
    problems: list[str] = []
    if candidate.images < rules.min_images:
        problems.append(
            f"the golden set has {candidate.images} typed plates, "
            f"the rule needs at least {rules.min_images}"
        )
    if candidate.exact < rules.min_exact:
        problems.append(
            f"it reads {candidate.exact:.0%} of the golden plates exactly, "
            f"the minimum to be chosen is {rules.min_exact:.0%}"
        )
    if champion is None:
        return Decision(promote=not problems, reasons=tuple(problems))
    if candidate.golden_version != champion.golden_version:
        problems.append("the two readers were scored on different golden sets")
    gain = candidate.exact - champion.exact
    if gain < rules.min_gain:
        problems.append(f"whole-plate gain {gain:+.3f} is below the {rules.min_gain:+.3f} needed")
    for part in ("digits_exact", "letters_exact"):
        drop = getattr(champion, part) - getattr(candidate, part)
        if drop > rules.max_part_regression:
            problems.append(f"{part.replace('_exact', '')} got worse by {drop:.3f}")
    problems.extend(_group_problems(candidate, champion, rules))
    if rules.require_live:
        problems.extend(_live_problems(candidate, champion, rules))
    return Decision(promote=not problems, reasons=tuple(problems))
