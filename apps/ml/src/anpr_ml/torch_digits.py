"""Fine-tune the digit reader the gates run (PyTorch). The recipe is `experiments/ocr_finetune`.

Imported only on machines that have PyTorch, like `torch_ocr.py`. Tested locally, and by the
unit tests in CI through a fake engine.
"""

from __future__ import annotations

import math
import random
from collections.abc import Callable, Sequence
from pathlib import Path

import numpy as np
import torch
import torch.nn.functional as F
from PIL import Image

from anpr_ml.digit_engine import DigitTrainParams
from anpr_ml.digit_net import (
    BLANK_INDEX,
    MIN_DIGITS,
    load_oman_lp_digit_model,
    recognize_oman_lp_digits_with_confidence,
)
from anpr_ml.ocr_dataset import OcrItem
from anpr_ml.ocr_engine import OcrPrediction
from anpr_ml.plate_groups import plate_group, rarity_weights
from anpr_ml.torch_ocr import augment, pick_device, recolour

CANVAS_WIDTH = 320  # the reader's input: a 192 px plate centred on a grey canvas
GREY = 96 / 255
RAMP = 0.3  # the share of training spent making the blur practice gradually harder
MAX_DIGITS = 5


def _pictures(root: Path, items: Sequence[OcrItem]) -> torch.Tensor:
    """Kept as bytes (a plate is 37 kB) and turned into numbers one batch at a time."""
    arrays = [np.asarray(Image.open(root / item.file).convert("RGB")) for item in items]
    return torch.from_numpy(np.stack(arrays)).permute(0, 3, 1, 2)


def _to_model(pictures: torch.Tensor) -> torch.Tensor:
    pad = (CANVAS_WIDTH - pictures.shape[-1]) // 2
    padded = F.pad(pictures, (pad, CANVAS_WIDTH - pictures.shape[-1] - pad, 0, 0), value=GREY)
    return (padded - 0.5) / 0.5


class TorchDigits:
    """`DigitEngine` for real: fine-tunes the digit reader and reads plates with it."""

    def train(
        self,
        start: Path,
        root: Path,
        typed: Sequence[OcrItem],
        extra: Sequence[OcrItem],
        params: DigitTrainParams,
        on_epoch: Callable[[int, int], None] | None = None,
    ) -> Path:
        random.seed(params.seed)
        torch.manual_seed(params.seed)
        generator = torch.Generator().manual_seed(params.seed)
        device = pick_device(params.device)
        model = load_oman_lp_digit_model(start, device)
        model.train()

        from_extra = round(params.batch * params.weak_share) if extra else 0
        from_typed = params.batch - from_extra
        per_epoch = math.ceil(len(typed) / from_typed)
        total = params.epochs * per_epoch
        typed_pictures = _pictures(root, typed)
        kinds = [(plate_group(Image.open(root / item.file)), len(item.text)) for item in typed]
        turns = torch.tensor(rarity_weights(kinds, params.balance), dtype=torch.float)
        extra_pictures = _pictures(root, extra) if extra else None
        optimiser = torch.optim.AdamW(
            model.parameters(), lr=params.learning_rate, weight_decay=1e-4
        )
        schedule = torch.optim.lr_scheduler.OneCycleLR(
            optimiser, max_lr=params.learning_rate, total_steps=total, pct_start=0.1
        )
        for step in range(total):
            picked = torch.multinomial(
                turns, from_typed, replacement=True, generator=generator
            ).tolist()
            labels = [typed[i].text for i in picked]
            batch = typed_pictures[picked].float() / 255
            if extra_pictures is not None:
                more = torch.randint(0, len(extra), (from_extra,), generator=generator).tolist()
                labels += [extra[i].text for i in more]
                batch = torch.cat([batch, extra_pictures[more].float() / 255])
            strength = min(params.augmentation, step / (RAMP * total) * params.augmentation)
            if params.recolour:
                batch = recolour(batch, generator, strength)
            loss = _loss(model, _to_model(augment(batch, generator, strength)).to(device), labels)
            optimiser.zero_grad()
            loss.backward()
            torch.nn.utils.clip_grad_norm_(model.parameters(), 5.0)
            optimiser.step()
            schedule.step()
            if on_epoch is not None and (step + 1) % per_epoch == 0:
                on_epoch((step + 1) // per_epoch, params.epochs)
        out = root / "digits.pt"
        torch.save({k: v.detach().cpu() for k, v in model.state_dict().items()}, out)
        return out

    def read(self, weights: Path, files: Sequence[Path], device: str) -> list[OcrPrediction]:
        target = pick_device(device)
        model = load_oman_lp_digit_model(weights, target)
        predictions = []
        for file in files:
            result = recognize_oman_lp_digits_with_confidence(
                model, Image.open(file).convert("RGB"), target
            )
            predictions.append(
                OcrPrediction(text=result.digits, confidence=min(1.0, max(0.0, result.confidence)))
            )
        return predictions


def _loss(model: torch.nn.Module, inputs: torch.Tensor, labels: list[str]) -> torch.Tensor:
    """The reader's three outputs, each trained on the digits: CTC, the length, and each place."""
    logits, length_logits, place_logits = model(inputs)
    device = logits.device
    log_probs = logits.log_softmax(-1).transpose(0, 1)
    targets = torch.tensor([int(c) for text in labels for c in text], device=device)
    lengths = torch.tensor([len(text) for text in labels], device=device)
    steps = torch.full((len(labels),), log_probs.shape[0], dtype=torch.long, device=device)
    ctc = F.ctc_loss(log_probs, targets, steps, lengths, blank=BLANK_INDEX, zero_infinity=True)
    length = F.cross_entropy(length_logits, lengths - MIN_DIGITS)
    places = torch.zeros((), device=device)
    for place in range(MAX_DIGITS):
        rows = [k for k, text in enumerate(labels) if len(text) > place]
        if rows:
            digits = torch.tensor([int(labels[k][place]) for k in rows], device=device)
            places = places + F.cross_entropy(place_logits[rows, place], digits)
    return ctc + 0.3 * length + 0.2 * places
