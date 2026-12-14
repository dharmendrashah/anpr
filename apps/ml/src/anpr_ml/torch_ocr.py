"""The plate reader: a small CRNN (convolutions, a bidirectional LSTM, CTC) in PyTorch.

Imported only on machines that have PyTorch (the training VM and a developer laptop), so the rest
of the hub works without it. Tested locally; the unit tests in CI use a fake reader.
"""

from __future__ import annotations

import logging
import math
import random
from collections.abc import Callable, Sequence
from pathlib import Path

import numpy as np
import torch
import torch.nn.functional as F
from anpr_core.ocr import ALPHABET, decode, edit_distance, encode
from PIL import Image
from torch import nn

from anpr_ml.ocr_dataset import PLATE_HEIGHT, PLATE_WIDTH, OcrItem
from anpr_ml.ocr_engine import OcrPrediction, OcrTrainParams

logger = logging.getLogger(__name__)

CLASSES = len(ALPHABET) + 1  # the characters and the CTC blank at index 0
MIN_STEPS_PER_EPOCH = 40  # a small data set is sampled again and again so training has enough steps
WARM_UP = 0.4  # the share of training spent making the pictures gradually harder
BATCH_FOR_READING = 64


def pick_device(name: str) -> torch.device:
    """ "0" and "cuda" mean the first GPU when there is one; anything else is used as given."""
    if name in ("0", "cuda") and torch.cuda.is_available():
        return torch.device("cuda:0")
    if name in ("0", "cuda"):
        logger.warning("no GPU found, using the CPU")
        return torch.device("cpu")
    return torch.device(name)


def _block(inputs: int, outputs: int) -> nn.Sequential:
    return nn.Sequential(
        nn.Conv2d(inputs, outputs, 3, padding=1, bias=False),
        nn.GroupNorm(8, outputs),
        nn.SiLU(inplace=True),
    )


class PlateReader(nn.Module):
    """Reads the characters of a whole plate picture, left to right, one guess per 4 pixels."""

    def __init__(self, hidden: int = 128) -> None:
        super().__init__()
        self.cnn = nn.Sequential(
            _block(3, 32),
            nn.MaxPool2d(2),  # 32 x 96
            _block(32, 64),
            nn.MaxPool2d(2),  # 16 x 48
            _block(64, 128),
            _block(128, 128),
            nn.MaxPool2d((2, 1)),  # 8 x 48
            _block(128, 192),
            nn.MaxPool2d((2, 1)),  # 4 x 48
            nn.Conv2d(192, 192, (4, 1)),
            nn.SiLU(inplace=True),  # 1 x 48
        )
        self.rnn = nn.LSTM(
            192, hidden, num_layers=2, bidirectional=True, batch_first=True, dropout=0.2
        )
        self.head = nn.Linear(2 * hidden, CLASSES)

    def forward(self, pictures: torch.Tensor) -> torch.Tensor:
        """Pictures (batch, 3, 64, 192) in; log-probabilities (batch, steps, classes) out."""
        features = self.cnn((pictures - 0.5) / 0.5).squeeze(2).transpose(1, 2)
        sequence, _ = self.rnn(features)
        return F.log_softmax(self.head(sequence), dim=-1)


def load_pictures(root: Path, items: Sequence[OcrItem]) -> torch.Tensor:
    arrays = [
        np.asarray(Image.open(root / item.file).convert("RGB"), dtype=np.uint8) for item in items
    ]
    if not arrays:
        return torch.zeros((0, 3, PLATE_HEIGHT, PLATE_WIDTH))
    return torch.from_numpy(np.stack(arrays)).permute(0, 3, 1, 2).float() / 255


def _streak_kernel(
    length: float, angle_degrees: float, size: int, device: torch.device
) -> torch.Tensor:
    """A line of the given length at the given angle: what a moving vehicle does to a picture."""
    half = size // 2
    ys, xs = torch.meshgrid(
        torch.arange(-half, half + 1, device=device, dtype=torch.float32),
        torch.arange(-half, half + 1, device=device, dtype=torch.float32),
        indexing="ij",
    )
    angle = math.radians(angle_degrees)
    along = xs * math.cos(angle) + ys * math.sin(angle)
    across = -xs * math.sin(angle) + ys * math.cos(angle)
    kernel = torch.exp(-(across**2) / (2 * 0.6**2)) * (along.abs() <= length / 2).float()
    return kernel / kernel.sum().clamp(min=1e-6)


def augment(
    pictures: torch.Tensor, generator: torch.Generator, strength: float = 1.0
) -> torch.Tensor:
    """Make training pictures look like real ones: blurred, over-exposed, noisy, a bit shifted.

    `strength` goes from 0 (the pictures are left alone) to 1 (full). Starting gently matters: a
    reader shown only heavy blur from the first step never learns to read.
    """
    device = pictures.device
    out = []

    def uniform(low: float, high: float) -> float:
        return low + (high - low) * float(torch.rand(1, generator=generator))

    for picture in pictures:
        x = picture[None]
        if uniform(0, 1) < 0.6 * strength:  # streak blur up to about a fifth of the plate's width
            length = uniform(2, 2 + (0.22 * PLATE_WIDTH - 2) * strength)
            kernel = _streak_kernel(length, uniform(-12, 12), 45, device)
            padded = F.pad(x, (22, 22, 22, 22), mode="replicate")
            x = F.conv2d(padded, kernel[None, None].repeat(3, 1, 1, 1), groups=3)
            x = (x * uniform(1.0, 1.0 + 0.6 * strength)).clamp(0, 1)  # over-exposure: streaks bleed
        contrast = uniform(1 - 0.3 * strength, 1 + 0.3 * strength)
        brightness = uniform(-0.12, 0.12) * strength
        x = ((x - 0.5) * contrast + 0.5 + brightness).clamp(0, 1)
        if uniform(0, 1) < 0.2 * strength:
            x = x.mean(dim=1, keepdim=True).repeat(1, 3, 1, 1)
        noise = torch.randn(x.shape, generator=generator).to(device) * uniform(0, 0.04 * strength)
        x = (x + noise).clamp(0, 1)
        angle = math.radians(uniform(-3, 3) * strength)
        scale = 1 + uniform(-0.05, 0.05) * strength
        shift_x, shift_y = uniform(-0.04, 0.04) * strength, uniform(-0.06, 0.06) * strength
        theta = torch.tensor(
            [
                [math.cos(angle) / scale, -math.sin(angle) / scale, shift_x],
                [math.sin(angle) / scale, math.cos(angle) / scale, shift_y],
            ],
            device=device,
        )[None]
        grid = F.affine_grid(theta, list(x.shape), align_corners=False)
        out.append(F.grid_sample(x, grid, padding_mode="border", align_corners=False))
    return torch.cat(out)


def recolour(
    pictures: torch.Tensor, generator: torch.Generator, strength: float = 1.0
) -> torch.Tensor:
    """Show plates in other colours: swap the colour channels (a red plate becomes green, the
    white digits stay white) or turn light-on-dark into dark-on-light. Most are left alone."""
    out = pictures.clone()
    for index in range(len(out)):
        draw = float(torch.rand(1, generator=generator))
        if draw < 0.35 * strength:
            out[index] = out[index][torch.randperm(3, generator=generator).to(out.device)]
        elif draw < 0.43 * strength:
            out[index] = 1 - out[index]
    return out


def greedy_decode(log_probs: torch.Tensor) -> list[OcrPrediction]:
    """Best class at every step; repeats merge, blanks vanish. Confidence: the geometric mean."""
    best_prob, best_class = log_probs.exp().max(dim=-1)
    predictions = []
    for probs, classes in zip(best_prob.tolist(), best_class.tolist(), strict=True):
        chars: list[int] = []
        kept: list[float] = []
        previous = 0
        for p, c in zip(probs, classes, strict=True):
            if c != 0 and c != previous:
                chars.append(c)
                kept.append(p)
            previous = c
        confidence = (
            math.exp(sum(math.log(max(p, 1e-8)) for p in kept) / len(kept)) if kept else 0.0
        )
        predictions.append(OcrPrediction(text=decode(chars), confidence=min(1.0, confidence)))
    return predictions


def _targets(items: Sequence[OcrItem]) -> tuple[torch.Tensor, torch.Tensor]:
    encoded = [encode(item.text) for item in items]
    return (
        torch.tensor([c for e in encoded for c in e], dtype=torch.long),
        torch.tensor([len(e) for e in encoded], dtype=torch.long),
    )


class TorchOcr:
    """`OcrEngine` for real: trains the reader from scratch and reads plates with it."""

    def train(
        self,
        root: Path,
        train: Sequence[OcrItem],
        val: Sequence[OcrItem],
        params: OcrTrainParams,
        on_epoch: Callable[[int, int], None] | None = None,
        weak: Sequence[OcrItem] = (),
    ) -> Path:
        random.seed(params.seed)
        torch.manual_seed(params.seed)
        generator = torch.Generator().manual_seed(params.seed)
        device = pick_device(params.device)
        model = PlateReader().to(device)
        practice = params.pretrain_epochs if weak else 0
        total_epochs = practice + params.epochs

        if practice:  # phase 1: many plates, noisy digits only; the weights simply carry on
            self._fit(
                model,
                root,
                weak,
                [],
                params,
                practice,
                device,
                generator,
                max_lr=2e-3,
                first_strength=0.0,
                report=(lambda e: on_epoch(e, total_epochs)) if on_epoch else None,
            )
        best_state = (
            self._fit(  # phase 2: the typed plates; the best epoch on the validation set wins
                model,
                root,
                train,
                val,
                params,
                params.epochs,
                device,
                generator,
                max_lr=1e-3 if practice else 2e-3,
                first_strength=0.3 if practice else 0.0,
                report=(lambda e: on_epoch(practice + e, total_epochs)) if on_epoch else None,
            )
        )
        out = root / "reader.pt"
        torch.save(
            {"state": {k: v.cpu() for k, v in best_state.items()}, "alphabet": ALPHABET}, out
        )
        return out

    def _fit(
        self,
        model: PlateReader,
        root: Path,
        train: Sequence[OcrItem],
        val: Sequence[OcrItem],
        params: OcrTrainParams,
        epochs: int,
        device: torch.device,
        generator: torch.Generator,
        *,
        max_lr: float,
        first_strength: float,
        report: Callable[[int], None] | None,
    ) -> dict[str, torch.Tensor]:
        """One phase of training. Returns the best weights seen (the last ones if no validation)."""
        pictures = load_pictures(root, train).to(device)
        val_pictures = load_pictures(root, val).to(device)
        steps_per_epoch = max(MIN_STEPS_PER_EPOCH, math.ceil(len(train) / params.batch))
        total_steps = epochs * steps_per_epoch
        step = 0
        optimizer = torch.optim.AdamW(model.parameters(), lr=1e-3, weight_decay=1e-4)
        schedule = torch.optim.lr_scheduler.OneCycleLR(
            optimizer, max_lr=max_lr, total_steps=total_steps
        )
        best_state = {k: v.detach().clone() for k, v in model.state_dict().items()}
        best_score, since_best = -1.0, 0

        for epoch in range(1, epochs + 1):
            model.train()
            total = 0.0
            for _ in range(steps_per_epoch):
                size = min(params.batch, len(train))
                chosen = torch.randint(0, len(train), (size,), generator=generator).tolist()
                ramp = first_strength + (1 - first_strength) * min(
                    1.0, step / (WARM_UP * total_steps)
                )
                strength = min(params.augmentation, ramp)
                step += 1
                batch = augment(pictures[chosen], generator, strength)
                labels, label_lengths = _targets([train[i] for i in chosen])
                log_probs = model(batch)
                steps = torch.full((size,), log_probs.size(1), dtype=torch.long)
                loss = F.ctc_loss(
                    log_probs.transpose(0, 1),
                    labels,
                    steps,
                    label_lengths,
                    blank=0,
                    zero_infinity=True,
                )
                optimizer.zero_grad()
                loss.backward()
                nn.utils.clip_grad_norm_(model.parameters(), 5.0)
                optimizer.step()
                schedule.step()
                total += loss.item()
            if len(val):
                score = self._score(model, val_pictures, val)
                if score > best_score:
                    best_score, since_best = score, 0
                    best_state = {k: v.detach().clone() for k, v in model.state_dict().items()}
                elif step >= WARM_UP * total_steps:
                    since_best += (
                        1  # while the blur is still being raised, scores are not comparable
                    )
            else:
                score = -total / steps_per_epoch
                best_state = {k: v.detach().clone() for k, v in model.state_dict().items()}
            if epoch % 10 == 0 or epoch == 1:
                logger.info(
                    "epoch %d/%d loss %.3f validation %.3f",
                    epoch,
                    epochs,
                    total / steps_per_epoch,
                    score,
                )
            if report is not None:
                report(epoch)
            if since_best >= params.patience:
                logger.info("stopping at epoch %d: no improvement for %d epochs", epoch, since_best)
                if report is not None:
                    report(epochs)
                break
        return best_state

    @staticmethod
    @torch.inference_mode()
    def _score(model: PlateReader, pictures: torch.Tensor, items: Sequence[OcrItem]) -> float:
        """Whole plates right, plus half a point for characters right.

        The second part moves while no whole plate is right yet, so a reader that is slowly
        learning is told apart from one that is not.
        """
        model.eval()
        reads = greedy_decode(model(pictures))
        exact = sum(r.text == i.text for r, i in zip(reads, items, strict=True)) / len(items)
        errors = sum(edit_distance(r.text, i.text) for r, i in zip(reads, items, strict=True))
        characters = sum(
            max(len(r.text), len(i.text), 1) for r, i in zip(reads, items, strict=True)
        )
        return exact + 0.5 * max(0.0, 1 - errors / characters)

    @torch.inference_mode()
    def read(self, weights: Path, files: Sequence[Path], device: str) -> list[OcrPrediction]:
        saved = torch.load(weights, map_location="cpu", weights_only=True)
        if saved["alphabet"] != ALPHABET:
            raise ValueError("these weights were trained with a different alphabet")
        target = pick_device(device)
        model = PlateReader().to(target)
        model.load_state_dict(saved["state"])
        model.eval()
        predictions: list[OcrPrediction] = []
        for start in range(0, len(files), BATCH_FOR_READING):
            arrays = [
                np.asarray(
                    Image.open(f).convert("RGB").resize((PLATE_WIDTH, PLATE_HEIGHT)), dtype=np.uint8
                )
                for f in files[start : start + BATCH_FOR_READING]
            ]
            batch = (
                torch.from_numpy(np.stack(arrays)).permute(0, 3, 1, 2).float().div(255).to(target)
            )
            predictions.extend(greedy_decode(model(batch)))
        return predictions
