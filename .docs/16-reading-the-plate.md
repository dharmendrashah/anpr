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
