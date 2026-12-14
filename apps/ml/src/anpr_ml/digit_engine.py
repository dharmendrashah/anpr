"""What the digit reader's trainer must offer. The real one (PyTorch) is in `torch_digits.py`."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Protocol

from pydantic import BaseModel, ConfigDict, Field

from anpr_ml.ocr_dataset import OcrItem
from anpr_ml.ocr_engine import OcrPrediction


class DigitTrainParams(BaseModel):
    model_config = ConfigDict(frozen=True)

    epochs: int = Field(default=30, ge=1)
    batch: int = Field(default=32, ge=2)
    device: str = "0"
    seed: int = 0
    learning_rate: float = Field(default=3e-4, gt=0.0)
    augmentation: float = Field(default=0.9, ge=0.0, le=1.0)
    weak_share: float = Field(default=0.5, ge=0.0, lt=1.0)
    balance: float = Field(default=0.5, ge=0.0, le=1.0)  # 0: every plate alike; 1: rare kinds even
    recolour: bool = True  # also show plates in other colours (see `torch_ocr.recolour`)


class DigitEngine(Protocol):
    def train(
        self,
        start: Path,
        root: Path,
        typed: Sequence[OcrItem],
        extra: Sequence[OcrItem],
        params: DigitTrainParams,
        on_epoch: Callable[[int, int], None] | None = None,
    ) -> Path:
        """Fine-tune the reader whose weights are at `start`. Returns the new weights file.

        An item's `text` is its digits. `typed` are plates a person typed; `extra` are plates whose
        digits are known another way. One epoch is one pass over `typed`. The last weights are
        kept: nothing is picked by looking at a score.
        """
        ...

    def read(self, weights: Path, files: Sequence[Path], device: str) -> list[OcrPrediction]:
        """The digits of every plate picture, with how sure the reader is."""
        ...
