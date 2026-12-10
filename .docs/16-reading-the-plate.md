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

## The plate reader trainer (built 2026-12-06)

The flow the gate follows is: **truck front, plate detection, plate reading (OCR), backend check, hand-over**. The hub trains the first two stages (detectors, document 15) and now the third.

- **Job** `train_ocr` ("Train the plate reader (OCR)" on the Training page). It cuts each typed plate out of its reviewed photo (the human plate box, a small margin, resized to 192 x 64), splits the plates into train, validation and the golden test **by plate number** (every photo of one plate goes to one side, and other photos of a golden plate are kept out of training), trains, and measures the reader on the typed golden plates.
- **Model**: a small CRNN: convolutions, a two-layer bidirectional LSTM and CTC, about 1 M parameters, reading the full plate text (digits 0-9 and letters A-Z) in one pass. Trained from scratch on the typed plates only. Backend numbers are never used.
- **Blur practice**: while training, the pictures are blurred like a fast vehicle (a streak up to about a fifth of the plate, with over-exposure, noise, contrast and small shifts), raised gradually over the first 40% of training because a reader shown heavy blur from the start never learns (measured: 0 of 18 against 18 of 18 on a toy set). Setting `augmentation` (0 to 1) controls how hard it gets.
- **Measures on the golden plates**: whole plates exactly right, digits right, letters right, character accuracy, the same **by blur level** (sharp, medium, blurry), and how often a read the reader was at least 90% sure of is right (if that is low, confidence cannot be used to hold back wrong plates).
- **Promotion**: a reader is a candidate until you press Promote. The first one needs a golden set of at least 50 typed plates; a later one must beat the champion by at least 1 point of whole-plate accuracy without making digits or letters worse by more than 3 points.
- **More typed plates, better reader.** The quality follows the number of typed plates, especially for letters. Type the golden plates first (the "plate number missing" queue lists them first): they are the test the reader is marked on.

What this stage does **not** do yet: it does not check the read against the backend or hand anything over (that is the gate on the device, document 05), and it does not combine several frames of one vehicle (voting).

## First measurements (2026-12-06, on the 271 plates you typed; 37 of them golden)

The old production reader, run on the same plate pictures the new trainer uses and compared with what a person typed:

| | Exactly right |
|---|---|
| **Digits**, all typed plates | 217 of 271 = **80%** (golden plates: 78%) |
| Digits, sharp plates | 88% |
| Digits, medium blur | 51% |
| Digits, blurry plates | 27% |
| Digits, reads it was at least 90% sure of | 199 of 203 = **98%** (so its confidence can be trusted for digits) |
| Digits as the device stored them (file name) | 72% |
| **Letters** as the device stored them | 53 of 230 = **23%** |

So the weak part is **the letters** (23%), and then **digits on blurred plates** (51% and 27%). The digits on sharp plates are already good.

A plate reader trained **from scratch** did not work with this little text: on the 153 typed plates (plus 1,751 plates with the device's noisy digits for practice) it read 0 of 37 golden plates, and in a local test it fitted the plates it was shown (training error 0.1) but read unseen plates at chance. Few hundred plates are not enough to learn what digits look like from nothing, with a recurrent layer or with a convolutional one. The pipeline is built and tested; what it needs is a **starting point that already reads**.

Next steps, in order:
1. **Fine-tune the old digit reader** (its code and weights are in the old project) on the typed digits with blur practice, so it keeps its 80% and improves on blurred plates. This is the "fine-tune from the previous model" rule used for the detectors.
2. **Letters**: fine-tune the old letter reader, or train a small letter classifier, on the typed letters. Letters need the most typed plates: type those with letters, golden plates first.
3. Voting across several frames of one vehicle, the format check and the backend check at the gate.

## Fine-tuning the old digit reader (2026-12-09)

Typed plates: 659 (150 golden). The old production digit reader was fine-tuned from its own weights (`experiments/ocr_finetune/`): 266 typed plates plus 613 plates labelled where the old reader (at least 90% sure) and the device's own read agree, with synthetic motion blur raised during training. Every plate that shares its digits with a golden plate is kept out of the weak labels, and the typed plates of the same plate number as a golden one are kept out too (209 typed plates, because the same trucks keep coming back). The final checkpoint is used; nothing is picked by looking at a score.

| Digits exactly right | Old reader | Fine-tuned (two seeds) |
|---|---|---|
| All 150 golden plates | 71% (106) | **80% / 79%** (120 / 118) |
| 84 golden plates whose digits were **never seen** in training | 65% (55) | **70% / 70%** (59 / 59) |
| Sharp (123) | 81% | 88% / 86% |
| Medium blur (20) | 25% | 50% / 50% |
| Blurry (7) | 14% | 29% / 29% |
| Reads it was at least 90% sure of: how many are right | 97% | 94% / 92% |

How to read this:
- **The gain is real and repeatable, but smaller than the headline.** 66 of the 150 golden plates share digits with training plates (the same trucks pass again), and on those the reader partly remembers them. On plates it has never seen the gain is **5 points (65% to 70%)**. Remembering the regular fleet still helps in production, but it is not better reading.
- **Blurred plates improved most** (medium blur 25% to 50%), as intended, from only 20 and 7 test plates: treat as encouraging, not proven.
- **Its confidence got slightly less reliable** (94% and 92% right when 90% sure, against 97%), though it is sure about more plates (110 against 101). For the gate this matters: the hand-over threshold must be set again on the golden set.
- **Letters are not touched.** This reader reads digits only. Letters are still 23% from the device and are the biggest remaining gap.
- The fine-tuned weights are stored as a candidate at `gs://anpr-hub-lh-jss/models/plate_digits/d5b45bfa1f/best.pt` (with `metrics.json`). They are **not** in production and not in the hub's model list; the old reader stays in use until a person decides.

What would raise the unseen-plate score most, in order: more typed plates with **different** plate numbers (not repeat trucks), a smaller golden set that does not use up the distinct plates, and capturing sharper frames. Then letters.

## A vision model as a second reader (2026-12-10)

Question: could a vision-language model (VLM) propose plate text, so people confirm instead of typing? Vertex AI was enabled in `lh-jss` for this. `experiments/vlm_read/` sends each of the 150 golden typed plates to a Gemini model and scores it against what a person typed. The prompt asks for digits, Latin letters, "readable" and a confidence. Same plate pictures the gate reader sees.

| Exactly right | Old digit reader | Fine-tuned digit reader | Gemini 3.1 Pro | Gemini 3 Flash |
|---|---|---|---|---|
| Digits, all 150 | 71% | 80% | **93%** | 91% |
| Digits, sharp (123) | 81% | 88% | 98% | 96% |
| Digits, medium blur (20) | 25% | 50% | 90% | 90% |
| Digits, blurry (7) | 14% | 29% | 14% | 14% |
| Letters, all 150 | about 23% (device) | not read | 81% | 79% |
| Letters, the 129 plates where a person typed letters | | | **89%** (115) | |
| Whole plate, sharp | | | 87% | 86% |

What this means:
- **The VLM reads better than every reader we have**, including the letters, which are our biggest gap (23% to about 89%). On medium blur the digits go from 50% to 90%.
- **Blurry plates are still not readable** (7 plates, 0 right). The VLM said "unreadable" on 2 of them. That is the right answer for a smeared plate.
- **Confidence is usable**: of 133 reads the VLM was at least 90% sure of, 117 were whole-plate right (88%). Not good enough to skip a person.
- **Two mismatch kinds are not all the VLM's fault.** On 21 golden plates the person typed no letters, and the VLM added letters on 14: either the plate has letters nobody typed, or the VLM invents them. This needs a person to look at those 14. In 2 cases the VLM gave the letters in reverse order (`BY` for `YB`).
- **Only 150 plates and one prompt.** Treat the numbers as encouraging, not proven. The golden set is the same one our readers are marked on, and no golden plate was used to tune the prompt.

Decision (owner, 2026-12-10): a VLM may **propose** text in the review screen and a person confirms; only typed text becomes a label. It never writes a label by itself.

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
