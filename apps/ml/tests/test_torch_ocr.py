"""The real plate reader. Needs PyTorch, so it runs on a laptop or the training VM, not in CI."""

import math
import os
from pathlib import Path

import numpy as np
import pytest

torch = pytest.importorskip("torch")

from anpr_core.ocr import decode, encode  # noqa: E402
from anpr_ml.ocr_dataset import PLATE_HEIGHT, PLATE_WIDTH, OcrItem  # noqa: E402
from anpr_ml.ocr_engine import OcrTrainParams  # noqa: E402
from anpr_ml.torch_ocr import PlateReader, TorchOcr, augment, greedy_decode, load_pictures  # noqa: E402
from PIL import Image, ImageDraw  # noqa: E402


def _plate_picture(text: str, shift: int = 0) -> Image.Image:
    picture = Image.new("RGB", (PLATE_WIDTH, PLATE_HEIGHT), (200, 30, 40))
    draw = ImageDraw.Draw(picture)
    draw.text((20 + shift, 18), "  ".join(text), fill=(255, 255, 255), font_size=30)
    return picture


def test_the_network_gives_one_guess_per_four_pixels() -> None:
    model = PlateReader().eval()
    out = model(torch.rand(2, 3, PLATE_HEIGHT, PLATE_WIDTH))
    assert out.shape == (2, PLATE_WIDTH // 4, 37)
    assert torch.allclose(out.exp().sum(-1), torch.ones(2, PLATE_WIDTH // 4), atol=1e-4)


def test_a_sequence_of_guesses_becomes_text_without_repeats_or_blanks() -> None:
    classes = [0, 7, 7, 0, 7, 11, 11, 0]  # blank 6 6 blank 6 A A blank
    log_probs = torch.full((1, len(classes), 37), -20.0)
    for step, c in enumerate(classes):
        log_probs[0, step, c] = math.log(0.99)
    read = greedy_decode(log_probs)[0]
    assert read.text == decode(
        [7, 7, 11]
    )  # "66A": the repeat inside a run merges, the blank splits
    assert 0.98 <= read.confidence <= 1.0


def test_nothing_read_has_no_confidence() -> None:
    log_probs = torch.full((1, 5, 37), -20.0)
    log_probs[0, :, 0] = 0.0
    read = greedy_decode(log_probs)[0]
    assert (read.text, read.confidence) == ("", 0.0)


def test_augmentation_keeps_the_shape_and_range_but_changes_the_picture() -> None:
    pictures = torch.stack(
        [torch.from_numpy(np.array(_plate_picture("1871"))).permute(2, 0, 1).float() / 255] * 6
    )
    out = augment(pictures, torch.Generator().manual_seed(1))
    assert out.shape == pictures.shape
    assert float(out.min()) >= 0.0
    assert float(out.max()) <= 1.0
    assert not torch.allclose(out, pictures)


def test_at_zero_strength_the_pictures_are_left_alone() -> None:
    pictures = torch.rand(4, 3, PLATE_HEIGHT, PLATE_WIDTH)
    assert torch.allclose(
        augment(pictures, torch.Generator().manual_seed(2), strength=0.0), pictures, atol=1e-5
    )


def test_full_strength_changes_more_than_gentle_strength() -> None:
    pictures = torch.rand(12, 3, PLATE_HEIGHT, PLATE_WIDTH)
    gentle = (
        (augment(pictures, torch.Generator().manual_seed(3), strength=0.2) - pictures).abs().mean()
    )
    full = (
        (augment(pictures, torch.Generator().manual_seed(3), strength=1.0) - pictures).abs().mean()
    )
    assert full > gentle > 0


def test_augmentation_is_repeatable_for_a_seed() -> None:
    pictures = torch.rand(3, 3, PLATE_HEIGHT, PLATE_WIDTH)
    a = augment(pictures, torch.Generator().manual_seed(5))
    b = augment(pictures, torch.Generator().manual_seed(5))
    assert torch.allclose(a, b)


@pytest.mark.skipif(
    not os.environ.get("ANPR_SLOW_TESTS"), reason="about 2 minutes on a CPU; set ANPR_SLOW_TESTS=1"
)
def test_the_reader_learns_to_read_plates_and_its_weights_load_again(tmp_path: Path) -> None:
    texts = ["1871", "6098", "3404"]
    items = []
    for k, text in enumerate(texts * 3):  # three slightly shifted copies of each plate
        relative = f"train/{k}.png"
        (tmp_path / "train").mkdir(exist_ok=True)
        _plate_picture(text, shift=(k // len(texts)) * 3).save(tmp_path / relative)
        items.append(OcrItem(id=str(k), split="train", text=text, file=relative, edge_strength=2.0))
    seen: list[tuple[int, int]] = []
    params = OcrTrainParams(epochs=25, batch=9, device="cpu", patience=140, augmentation=0.0)
    weights = TorchOcr().train(
        tmp_path, items, items, params, lambda done, total: seen.append((done, total))
    )

    assert weights.is_file()
    assert seen[0] == (1, 25)
    assert seen[-1][0] == 25
    reads = TorchOcr().read(
        weights, [tmp_path / i.file for i in items], "cpu"
    )  # a fresh load from disk
    right = sum(r.text == i.text for r, i in zip(reads, items, strict=True))
    assert right >= 0.9 * len(items)


def test_pretraining_then_training_report_one_continuous_progress(tmp_path: Path) -> None:
    (tmp_path / "train").mkdir()
    (tmp_path / "weak").mkdir()
    typed, weak = [], []
    for k, text in enumerate(["1871", "6098"]):
        _plate_picture(text).save(tmp_path / f"train/{k}.png")
        typed.append(
            OcrItem(id=f"t{k}", split="train", text=text, file=f"train/{k}.png", edge_strength=2.0)
        )
        _plate_picture(text).save(tmp_path / f"weak/{k}.png")
        weak.append(
            OcrItem(id=f"w{k}", split="weak", text=text, file=f"weak/{k}.png", edge_strength=2.0)
        )
    seen: list[tuple[int, int]] = []
    params = OcrTrainParams(epochs=2, batch=2, device="cpu", pretrain_epochs=3, patience=100)
    weights = TorchOcr().train(
        tmp_path, typed, typed, params, lambda d, t: seen.append((d, t)), weak=weak
    )
    assert weights.is_file()
    assert seen == [
        (1, 5),
        (2, 5),
        (3, 5),
        (4, 5),
        (5, 5),
    ]  # three practice epochs, then two real ones


def test_weights_from_another_alphabet_are_refused(tmp_path: Path) -> None:
    bad = tmp_path / "bad.pt"
    torch.save({"state": PlateReader().state_dict(), "alphabet": "ABC"}, bad)
    _plate_picture("1871").save(tmp_path / "x.png")
    with pytest.raises(ValueError, match="different alphabet"):
        TorchOcr().read(bad, [tmp_path / "x.png"], "cpu")


def test_pictures_load_as_a_batch(tmp_path: Path) -> None:
    (tmp_path / "t").mkdir()
    _plate_picture("1871").save(tmp_path / "t/a.png")
    batch = load_pictures(
        tmp_path, [OcrItem(id="a", split="t", text="1871", file="t/a.png", edge_strength=1.0)]
    )
    assert batch.shape == (1, 3, PLATE_HEIGHT, PLATE_WIDTH)
    assert encode("1871") == [2, 9, 8, 2]


def test_recolouring_changes_the_colour_but_not_the_shape_or_the_range() -> None:
    from anpr_ml.torch_ocr import recolour

    pictures = torch.stack(
        [torch.from_numpy(np.array(_plate_picture("1871"))).permute(2, 0, 1).float() / 255] * 40
    )
    out = recolour(pictures, torch.Generator().manual_seed(1))
    assert out.shape == pictures.shape
    assert float(out.min()) >= 0.0
    assert float(out.max()) <= 1.0
    changed = [not torch.allclose(a, b) for a, b in zip(out, pictures, strict=True)]
    assert 5 < sum(changed) < 40  # some plates change colour, some are left alone
    assert torch.allclose(recolour(pictures, torch.Generator().manual_seed(1), 0.0), pictures)
    assert torch.allclose(out, recolour(pictures, torch.Generator().manual_seed(1)))
