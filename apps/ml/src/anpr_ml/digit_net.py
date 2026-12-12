"""The plate digit reader that already runs on the gates, copied unchanged for the new edge service.

It lives in `anpr_ml` so that the hub's training machine (which has no edge service) and the gates
load the very same code. The edge service imports it from here.

Source: the company's `anpr-detections` project, `vendor/anpr/utils/ocr/oman_lp_ocr_digit_*.py`
(model, preprocessing, CTC beam decoding and the confidence signals). Keeping the code identical
keeps the reading identical: `tests/test_digit_reader_parity.py` checks that against the original
when it is available. Do not edit the copied parts; change the reader by training new weights.

Needs PyTorch, so it is excluded from the strict type check and from coverage (like the hub's
trainer). The weights are a separate file (`oman-lp-ocr-digit.pt`) kept in the models folder.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import torch
import torch.nn as nn
import torch.nn.functional as F
from PIL import Image

# ---- model (oman_lp_ocr_digit_model.py) --------------------------------------------------------
NUM_DIGITS = 10
BLANK_INDEX = 10
NUM_CLASSES = 11


class ConvNormAct(nn.Module):
    def __init__(
        self,
        in_channels: int,
        out_channels: int,
        stride: tuple[int, int] = (1, 1),
    ) -> None:
        super().__init__()
        groups = min(16, out_channels)
        while out_channels % groups:
            groups -= 1
        self.block = nn.Sequential(
            nn.Conv2d(in_channels, out_channels, 3, stride=stride, padding=1, bias=False),
            nn.GroupNorm(groups, out_channels),
            nn.SiLU(inplace=True),
        )

    def forward(self, inputs: torch.Tensor) -> torch.Tensor:
        return self.block(inputs)


class ResidualBlock(nn.Module):
    def __init__(self, channels: int, expansion: int = 2) -> None:
        super().__init__()
        hidden = channels * expansion
        groups = min(16, channels)
        while channels % groups:
            groups -= 1
        self.block = nn.Sequential(
            nn.Conv2d(channels, hidden, 1, bias=False),
            nn.GroupNorm(min(16, hidden), hidden),
            nn.SiLU(inplace=True),
            nn.Conv2d(hidden, hidden, 3, padding=1, groups=hidden, bias=False),
            nn.GroupNorm(min(16, hidden), hidden),
            nn.SiLU(inplace=True),
            nn.Conv2d(hidden, channels, 1, bias=False),
            nn.GroupNorm(groups, channels),
        )

    def forward(self, inputs: torch.Tensor) -> torch.Tensor:
        return F.silu(inputs + self.block(inputs))


class OmanLPDigitCTCNet(nn.Module):
    """Recognize an ordered 3-5 digit sequence from the complete plate.

    The CNN retains horizontal resolution, a bidirectional LSTM models the
    left-to-right visual sequence, and CTC learns both digit alignment and
    sequence length. Non-digit plate regions are learned as blank output.
    """

    def __init__(self, hidden_size: int = 192) -> None:
        super().__init__()
        self.visual = nn.Sequential(
            ConvNormAct(3, 48, (2, 2)),  # 32 x 160
            ResidualBlock(48),
            ConvNormAct(48, 96, (2, 2)),  # 16 x 80
            ResidualBlock(96),
            ResidualBlock(96),
            ConvNormAct(96, 160, (2, 2)),  # 8 x 40
            ResidualBlock(160),
            ResidualBlock(160),
            ConvNormAct(160, 256, (2, 2)),  # 4 x 20
            ResidualBlock(256),
        )
        self.sequence_projection = nn.Sequential(
            nn.Linear(256, 256),
            nn.LayerNorm(256),
            nn.SiLU(inplace=True),
            nn.Dropout(0.10),
        )
        self.sequence = nn.LSTM(
            input_size=256,
            hidden_size=hidden_size,
            num_layers=2,
            batch_first=True,
            dropout=0.15,
            bidirectional=True,
        )
        self.classifier = nn.Linear(hidden_size * 2, NUM_CLASSES)
        nn.init.constant_(self.classifier.bias, 0.0)
        with torch.no_grad():
            self.classifier.bias[BLANK_INDEX] = -2.0
        self.length_head = nn.Sequential(
            nn.Linear(256, 128),
            nn.SiLU(inplace=True),
            nn.Dropout(0.10),
            nn.Linear(128, 3),
        )
        self.auxiliary_attention = nn.Linear(256, 5)
        self.auxiliary_heads = nn.ModuleList(nn.Linear(256, 10) for _ in range(5))
        self.auxiliary_centers = nn.Parameter(torch.tensor([0.10, 0.20, 0.30, 0.40, 0.50]))
        self.auxiliary_log_sigma = nn.Parameter(torch.log(torch.tensor(0.12)))

    def forward(self, images: torch.Tensor) -> tuple[torch.Tensor, torch.Tensor, torch.Tensor]:
        features = self.visual(images)
        sequence_features = features.mean(dim=2).transpose(1, 2)
        length_logits = self.length_head(sequence_features.mean(dim=1))
        positions = torch.linspace(0.0, 1.0, sequence_features.size(1), device=images.device).view(
            1, 1, -1
        )
        prior = (
            -0.5
            * (
                (positions - self.auxiliary_centers.view(1, 5, 1))
                / self.auxiliary_log_sigma.exp().clamp_min(0.03)
            )
            ** 2
        )
        attention = self.auxiliary_attention(sequence_features).transpose(1, 2) + prior
        attention = attention.softmax(dim=-1)
        pooled = torch.einsum("bpt,btc->bpc", attention, sequence_features)
        auxiliary_logits = torch.stack(
            [head(pooled[:, index]) for index, head in enumerate(self.auxiliary_heads)],
            dim=1,
        )
        sequence_features = self.sequence_projection(sequence_features)
        sequence_features, _ = self.sequence(sequence_features)
        return self.classifier(sequence_features), length_logits, auxiliary_logits


# ---- preprocessing (oman_lp_ocr_digit_preprocess.py) ----------------------------------------------
INPUT_WIDTH = 320
INPUT_HEIGHT = 64
MIN_DIGITS = 3


def resize_full_plate(
    image: Image.Image,
    width: int = INPUT_WIDTH,
    height: int = INPUT_HEIGHT,
) -> Image.Image:
    image = image.convert("RGB")
    scale = min(width / image.width, height / image.height)
    resized_size = (
        max(1, round(image.width * scale)),
        max(1, round(image.height * scale)),
    )
    resized = image.resize(resized_size, Image.Resampling.LANCZOS)
    canvas = Image.new("RGB", (width, height), (96, 96, 96))
    canvas.paste(
        resized,
        ((width - resized_size[0]) // 2, (height - resized_size[1]) // 2),
    )
    return canvas


def plate_to_tensor(image: Image.Image) -> torch.Tensor:
    array = np.array(resize_full_plate(image), dtype=np.float32, copy=True)
    tensor = torch.from_numpy(array).permute(2, 0, 1) / 255.0
    return (tensor - 0.5) / 0.5


# ---- decoding (oman_lp_ocr_digit_decode.py) -----------------------------------------------------
@dataclass(frozen=True)
class BeamDecodeResult:
    """One constrained CTC beam result and its competing-beam score."""

    text: str
    log_probability: float
    runner_up_log_probability: float | None

    @property
    def sequence_confidence(self) -> float:
        """Length-normalized CTC sequence score in [0, 1]."""
        length = max(len(self.text), 1)
        return math.exp(min(self.log_probability, 0.0) / length)

    @property
    def margin_confidence(self) -> float:
        """Best-vs-runner-up confidence, with 0.5 meaning an even contest."""
        if self.runner_up_log_probability is None:
            return 1.0
        margin = max(
            min(self.log_probability - self.runner_up_log_probability, 60.0),
            -60.0,
        )
        return 1.0 / (1.0 + math.exp(-margin))


def greedy_decode(logits: torch.Tensor, blank: int = BLANK_INDEX) -> list[str]:
    predictions = logits.argmax(dim=-1)
    decoded: list[str] = []
    for row in predictions:
        output: list[str] = []
        previous = blank
        for value in row.tolist():
            if value != blank and value != previous:
                output.append(str(value))
            previous = value
        decoded.append("".join(output))
    return decoded


def _logadd(*values: float) -> float:
    finite = [value for value in values if value != -math.inf]
    if not finite:
        return -math.inf
    largest = max(finite)
    return largest + math.log(sum(math.exp(value - largest) for value in finite))


def prefix_beam_decode(
    logits: torch.Tensor,
    beam_width: int = 20,
    min_digits: int = 3,
    max_digits: int = 5,
    blank: int = BLANK_INDEX,
) -> list[str]:
    """Prefix beam-search CTC decode constrained to valid block lengths."""
    return [
        result.text
        for result in prefix_beam_decode_with_scores(
            logits,
            beam_width=beam_width,
            min_digits=min_digits,
            max_digits=max_digits,
            blank=blank,
        )
    ]


def prefix_beam_decode_with_scores(
    logits: torch.Tensor,
    beam_width: int = 20,
    min_digits: int = 3,
    max_digits: int = 5,
    blank: int = BLANK_INDEX,
) -> list[BeamDecodeResult]:
    """Decode and retain the CTC score and margin for confidence reporting."""
    log_probabilities = logits.log_softmax(dim=-1).detach().cpu()
    outputs: list[BeamDecodeResult] = []
    for sample in log_probabilities:
        beams: dict[tuple[int, ...], tuple[float, float]] = {(): (0.0, -math.inf)}
        for timestep in sample:
            next_beams: dict[tuple[int, ...], tuple[float, float]] = {}
            for prefix, (prob_blank, prob_nonblank) in beams.items():
                blank_score, nonblank_score = next_beams.get(prefix, (-math.inf, -math.inf))
                blank_score = _logadd(
                    blank_score,
                    prob_blank + float(timestep[blank]),
                    prob_nonblank + float(timestep[blank]),
                )
                next_beams[prefix] = (blank_score, nonblank_score)

                for digit in range(blank):
                    score = float(timestep[digit])
                    if prefix and prefix[-1] == digit:
                        same_blank, same_nonblank = next_beams.get(prefix, (-math.inf, -math.inf))
                        next_beams[prefix] = (
                            same_blank,
                            _logadd(same_nonblank, prob_nonblank + score),
                        )
                        if len(prefix) < max_digits:
                            extended = prefix + (digit,)
                            ext_blank, ext_nonblank = next_beams.get(
                                extended, (-math.inf, -math.inf)
                            )
                            next_beams[extended] = (
                                ext_blank,
                                _logadd(ext_nonblank, prob_blank + score),
                            )
                    elif len(prefix) < max_digits:
                        extended = prefix + (digit,)
                        ext_blank, ext_nonblank = next_beams.get(extended, (-math.inf, -math.inf))
                        next_beams[extended] = (
                            ext_blank,
                            _logadd(ext_nonblank, prob_blank + score, prob_nonblank + score),
                        )
            beams = dict(
                sorted(
                    next_beams.items(),
                    key=lambda item: _logadd(*item[1]),
                    reverse=True,
                )[:beam_width]
            )
        valid = [
            (prefix, _logadd(*probabilities))
            for prefix, probabilities in beams.items()
            if min_digits <= len(prefix) <= max_digits
        ]
        candidates = valid or [(prefix, _logadd(*scores)) for prefix, scores in beams.items()]
        candidates.sort(key=lambda item: item[1], reverse=True)
        best_prefix, best_score = candidates[0]
        runner_up_score = candidates[1][1] if len(candidates) > 1 else None
        outputs.append(
            BeamDecodeResult(
                text="".join(str(digit) for digit in best_prefix),
                log_probability=best_score,
                runner_up_log_probability=runner_up_score,
            )
        )
    return outputs


# ---- inference and confidence (oman_lp_ocr_digit_inference.py) ----------------------------------
@dataclass(frozen=True)
class OmanLPDigitRecognitionResult:
    """Digit prediction plus uncalibrated model-confidence diagnostics."""

    digits: str
    confidence: float
    ctc_confidence: float
    beam_margin_confidence: float
    auxiliary_confidence: float
    length_confidence: float
    greedy_digits: str
    auxiliary_digits: str

    @property
    def decoders_agree(self) -> bool:
        return self.digits == self.greedy_digits == self.auxiliary_digits


def _geometric_mean(values: list[float]) -> float:
    floor = 1e-8
    return math.exp(sum(math.log(max(value, floor)) for value in values) / len(values))


def _auxiliary_sequence_confidence(
    auxiliary_logits: torch.Tensor,
    digits: str,
) -> float:
    if not digits or len(digits) > auxiliary_logits.size(1):
        return 0.0
    probabilities = auxiliary_logits[0].softmax(dim=-1)
    selected = [float(probabilities[index, int(digit)]) for index, digit in enumerate(digits)]
    return _geometric_mean(selected)


def load_oman_lp_digit_model(
    weights_path: str | Path,
    device: str | torch.device = "cpu",
) -> OmanLPDigitCTCNet:
    state_dict = torch.load(weights_path, map_location=device, weights_only=True)
    model = OmanLPDigitCTCNet()
    model.load_state_dict(state_dict)
    model.to(device).eval()
    return model


@torch.inference_mode()
def recognize_oman_lp_digits(
    model: OmanLPDigitCTCNet,
    plate: Image.Image,
    device: str | torch.device = "cpu",
    decoder: str = "beam",
) -> str:
    """Read the digit block from a complete, uncropped plate image."""
    image = plate_to_tensor(plate).unsqueeze(0).to(device)
    logits, length_logits, auxiliary_logits = model(image)
    if decoder == "auxiliary":
        length = int(length_logits.argmax(dim=1)[0]) + MIN_DIGITS
        digits = auxiliary_logits.argmax(dim=2)[0, :length]
        return "".join(str(int(value)) for value in digits)
    if decoder == "greedy":
        return greedy_decode(logits)[0]
    if decoder != "beam":
        raise ValueError(f"Unknown decoder: {decoder}")
    return prefix_beam_decode(logits, beam_width=20)[0]


@torch.inference_mode()
def recognize_oman_lp_digits_with_confidence(
    model: OmanLPDigitCTCNet,
    plate: Image.Image,
    device: str | torch.device = "cpu",
) -> OmanLPDigitRecognitionResult:
    """Read digits and return complementary, uncalibrated confidence signals."""
    image = plate_to_tensor(plate).unsqueeze(0).to(device)
    logits, length_logits, auxiliary_logits = model(image)

    beam = prefix_beam_decode_with_scores(logits, beam_width=20)[0]
    greedy_digits = greedy_decode(logits)[0]
    predicted_length = int(length_logits.argmax(dim=1)[0]) + MIN_DIGITS
    auxiliary_values = auxiliary_logits.argmax(dim=2)[0, :predicted_length]
    auxiliary_digits = "".join(str(int(value)) for value in auxiliary_values)

    length_index = len(beam.text) - MIN_DIGITS
    if 0 <= length_index < length_logits.size(1):
        length_confidence = float(length_logits[0].softmax(dim=-1)[length_index])
    else:
        length_confidence = 0.0
    auxiliary_confidence = _auxiliary_sequence_confidence(auxiliary_logits, beam.text)
    confidence = _geometric_mean(
        [
            beam.sequence_confidence,
            beam.margin_confidence,
            auxiliary_confidence,
            length_confidence,
        ]
    )
    return OmanLPDigitRecognitionResult(
        digits=beam.text,
        confidence=confidence,
        ctc_confidence=beam.sequence_confidence,
        beam_margin_confidence=beam.margin_confidence,
        auxiliary_confidence=auxiliary_confidence,
        length_confidence=length_confidence,
        greedy_digits=greedy_digits,
        auxiliary_digits=auxiliary_digits,
    )
