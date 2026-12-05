# Deblurring experiment (2026-12-06)

Question: can a deblurring network make smeared plates readable? Run on a laptop, outside CI
(`experiments/` is excluded from lint and type checks). Paths in the scripts point at `/tmp/deblur`
and the old project's digit reader; adjust them to repeat the run.

- `lib.py`: plate crops, a realistic streak-blur generator (line kernel, over-exposure, noise, JPEG),
  and the old company digit reader (CNN + BiLSTM, CTC) used as the measuring instrument.
- `train.py`: a small U-Net (1.9 M parameters) trained on sharp plates with random blur added on
  the fly. The split is by **plate number**, so no test plate is ever seen in training.
- `evaluate.py`: on held-out plates whose digits are known for sure (the reader and the device
  agree on a sharp plate), blur them, deblur them, and count how often the reader is right.
- `real.py`: the same network on real smeared plates, for looking at.

The result and what to do with it are in `.docs/16-reading-the-plate.md`.
