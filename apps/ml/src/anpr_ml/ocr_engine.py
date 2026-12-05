"""What the plate reader's trainer must offer. The real one (PyTorch) is in `torch_ocr.py`."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Protocol

from pydantic import BaseModel, ConfigDict, Field

from anpr_ml.ocr_dataset import OcrItem


class OcrTrainParams(BaseModel):
    model_config = ConfigDict(frozen=True)

    epochs: int = Field(default=120, ge=1)
    batch: int = Field(default=32, ge=1)
    device: str = "0"
    seed: int = 0
    patience: int = Field(default=40, ge=1)  # stop when validation has not improved for this long
    # How hard the blur practice gets, from 0 (clean pictures only) to 1 (up to a fifth of the
    # plate smeared). It is raised gradually during training.
    augmentation: float = Field(default=1.0, ge=0.0, le=1.0)
    # A first phase on the noisy device reads (digits only) before learning from the typed plates.
    pretrain_epochs: int = Field(default=60, ge=0)


class OcrPrediction(BaseModel):
    model_config = ConfigDict(frozen=True)

    text: str
    confidence: float = Field(ge=0.0, le=1.0)


class OcrEngine(Protocol):
    def train(
        self,
        root: Path,
        train: Sequence[OcrItem],
        val: Sequence[OcrItem],
        params: OcrTrainParams,
        on_epoch: Callable[[int, int], None] | None = None,
        weak: Sequence[OcrItem] = (),
    ) -> Path:
        """Train a reader from scratch on the plates under `root`. Returns the weights file.

        `weak` are plates with noisy digits-only labels, used for a first phase of practice.
        """
        ...

    def read(self, weights: Path, files: Sequence[Path], device: str) -> list[OcrPrediction]:
        """Read the plate in every picture."""
        ...
