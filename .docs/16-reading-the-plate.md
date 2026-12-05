# 16. Reading the plate (OCR): what the hub trains today and what is missing

## The gap

The hub trains **detectors**: it learns where the plate and the truck front are (boxes). It does not learn to **read** the characters. Reading is a separate model that needs a different label: the plate number as text. Reviewing boxes does not improve reading, and retraining the detectors does not either.

## What the data says (2026-12-06, 2,643 hub images)

- 2,641 images have a device record with the old reader's output (`ocr_plate`, letters) and 1,621 also have the backend's plate.
- Where both exist, the digits agree for 985 images (61%). Two independent sources agreeing makes those digits very likely correct: a free label for the digits of about 985 plates.
- Letters are a different story: for the images whose digits agree, the old reader's Latin letters match the backend's letters for only 45 of 985. The backend may use different letters than the plate shows (for example backend `1871WA` against device letters `MA` or `MM`). Neither source can be trusted for letters; **only a person looking at the plate can say what is written**.
- This is the first item of the accuracy programme in document 00: find out the true letter accuracy from human-read plates.

## Blurred plates

- About 11% of plates are smeared beyond reading and about 17% are blurry (sample of 150).
- Software deblurring does not recover them (tested; see document 15). Training on blurred examples teaches a reader to cope with **mild** blur, not to read a smear.
- What works: capture several frames of each vehicle and read the best ones, vote across frames, constrain the answer to the plate format, check against the backend, and hold the vehicle (no hand-over) when unsure. Camera exposure and frame rate matter most.

## Decisions from the person who knows the plates (2026-12-06)

- **The backend's plate numbers are always wrong. Ignore them**: not as labels, not as a check. Plate text comes only from people reading the picture. The device's own read (in the file name) is only a starting point for the person typing.
- Camera details will be shared later; the blur work waits for them.
- Typing the plate number in the review screen: yes (built, see below).

## Deblurring tested (2026-12-06)

A public project (zachdai/license-plate-deblurrer: a pix2pix-style network, plus a blind kernel search with a Wiener filter) was reviewed: it has no trained weights and no licence, so it is a recipe only. We tested the recipe on our own plates (`experiments/deblur/`): a small network trained on 317 of our sharp plates with realistic streak blur, tested on 155 held-out plates (112 with digits known for sure) whose plate numbers never appear in training. The measuring instrument is the company's old digit reader. Share of plates whose digits are read exactly right:

| Blur (px on a 192 px plate) | Blurred, no repair | After deblurring | Deblurred but read **wrong with over 80% confidence** (blurred alone) |
|---|---|---|---|
| 9 (5%) | 46% | **81%** | 15 (15) |
| 17 (9%) | 4% | **44%** | 39 (23) |
| 25 (13%) | 0% | 23% | 44 (14) |
| 33 (17%) | 0% | 14% | 57 (7) |
| 41 (21%) | 0% | 4% | 56 (5) |

What this means:
- **Mild blur is worth repairing**: about 5% of the plate width, reading goes from 46% to 81%.
- **From moderate blur on, the network invents digits.** The output looks sharp and convincing, which makes a wrong number look right, and the reader's own confidence does not warn (wrong reads at 0.8 or more). At 25 px and above about half of the plates are read wrong with high confidence.
- **A first version of this test overstated the benefit** (63% at 17 px instead of 44%) because the same plate number could be on both sides of the split, so the network had memorised some plates. Always split by plate number.
- About 16% of real plates are heavily smeared (sharpness score below 0.65). On those, deblurred output cannot be checked against anything, and for several the deblurred picture disagreed with the device's read.

Rules that follow (not built yet):
1. **Never use a deblurred picture to label data or to type a plate by eye.** A person typing from an invented digit would poison the training text. The review screen shows the original only.
2. At run time, deblur only after the blur strength is estimated and found mild, and treat the result as one more candidate read: accept a plate only when at least two independent frames agree on it.
3. The better fix is to train the reader on blurred plates (so it learns what blur looks like and reports low confidence) and to capture sharper frames (exposure, burst, best-frame choice). Deblurring is a supporting step, not the cure.

## Plan

1. **Collect text labels (built 2026-12-06).** The review screen has a "Plate number" field to the review screen, prefilled from the device reads where the digits agree with the backend, with an "unreadable" option. A person confirms or corrects, so each plate takes seconds, not a full typing job. Also gives us the blur label: unreadable or not.
2. **Build the reader data set.** Crop each plate using the reviewed boxes; keep a separate golden set of plates typed carefully and never trained on.
3. **Train the reader** with augmentation for blur (synthetic motion blur of several lengths), brightness and noise. Measure on the golden set: full-plate exact match, digit accuracy, letter accuracy, and each of those **by blur level**.
4. **Gate logic on the device:** best-frame choice, multi-frame voting, plate-format check, backend check, and abstain when the confidence is low. These matter as much as the model.
5. **Report honestly:** the share of plates read correctly, the share held, and the share wrong, by blur level.

## Decisions needed from the person who knows the plates

- Is the backend's plate the true plate, including letters? A person reading 100 plates answers this.
- Does the plate carry Arabic letters, Latin letters, or both, and which should be handed over?
- Camera details (model, exposure, frame rate, burst or video available) for the blur problem.
