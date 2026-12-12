# Data quality plan: two leaks in the training data (12 Dec)

Rule from the owner: no new hub features. Only work that makes the models better. Each step below fixes the data, or measures it, so a score means what it says.

## Problem A: the model learns from its own labels

1,482 of 4,051 pictures were accepted by the auto-accept rule (every box at 0.7 confidence or more, a front with a plate). No person looked at them. `ImageRecord.training_labels()` returns their boxes as trusted, so they go into train **and validation**.

Why it hurts:
- A model trained on its own confident boxes learns to repeat them. Its mistakes become labels.
- They are the easy pictures. The hard ones (dirty plates, night, odd angles) go to a person, so the model sees too few of them.
- Validation made of the model's own answers rewards agreeing with itself. The score goes up without the model getting better.

Golden and exam are already human-only. So the final scores are honest, but what the model learns and what the validation set says are not.

### Steps

**A1. Measure how wrong auto-accepted boxes are (no code, a script).**
- Plate text: the 10% audit sample is typed blind by a person. Compare with the device read.
- Boxes: when a person opens an auto-accepted picture and saves it, the original boxes are still in `proposals`. Compare them with the saved boxes (overlap). Report: share changed, share moved more than a small amount, by gate and by day or night.
- If fewer than about 100 pictures have been looked at, a person checks a random 150 auto-accepted pictures first.

**A2. Validation uses human-reviewed pictures only (small code change, do it now).**
In `assign_splits`, an auto-accepted picture can go to `train` but never to `val`. The score on validation then never rewards agreeing with the model. Test: no auto-accepted id is ever in `val`.

**A3. Test whether auto-accepted pictures help (one training pair).**
Train the plate finder twice on the same seed: human-only, and human plus auto-accepted. Compare on golden and on the exam. Keep the setting that scores higher. If human plus auto-accepted is not better by 0.01, switch them off for training: add a `train_on_auto_accepted` flag to the export, default decided by this result.

**A4. Lower what auto-accept lets through (only if A1 shows errors).**
If A1 finds more than 3% wrong boxes, raise the bar (0.7 to 0.85) or add a rule (box sizes inside normal limits). Then run `tidy`: pictures that no longer qualify go back to the review queue.

## Problem B: the same vehicle sits on both sides of the split

A picture's `group` is `gate/day/plate digits` taken from the file name. A truck that passes on two days, or at two gates, has two groups and can land in train, validation and golden. Three cases:

1. Same truck, a different day, one in train and one in golden. Exam already blocks this with the plate digits and a ten minute window (`ExamKeys`). **Golden does not**: `assign_splits` only excludes the golden group itself.
2. Same truck in train and validation. Validation is optimistic.
3. Same plate digits in the digit reader's training and golden. The digit export already blocks it, which is why the golden has 66 of 150 shared digits only for the older chosen reader.

The finder's score on golden is the number that picks models and releases, so case 1 matters most.

### Steps

**B1. Count it (script, read only).** Over all records: pictures in train or val that touch a golden picture (same digits, or same gate within ten minutes); pictures in val whose digits also appear in train. This tells how much each score was inflated.

**B2. Golden uses the exam rule (small code change).**
`assign_splits` excludes any picture that touches a golden picture, using `ExamKeys` with `member = golden`. Tests: a same-plate picture on another day is excluded; a same-gate picture five minutes later is excluded; an unrelated picture is kept. The golden set itself does not change.

**B3. One group per vehicle (code change plus a new seed).**
Join groups that share plate digits or sit within ten minutes at the same gate (union of groups). The split then keeps one truck on one side. Pictures without digits keep their old group. The split seed moves from `v1` to `v2` because pictures change sides. Scores from before and after are **not comparable**, so models are measured again after it (step C).

**B4. Say how many pictures were lost.** The export prints the number excluded by each rule. If more than about 15% of reviewed pictures leave, stop and read the list before training.

## Order and what each step costs

| Step | Needs | Done when |
|---|---|---|
| A1, B1 | data download (running), a script | numbers in `overnight-status.md` |
| A2, B2 | small code change plus tests | CI green |
| B3, B4 | code change plus tests, new seed | CI green, counts recorded |
| C. Re-measure every model on the golden set | the existing score job (step 9 of doc 26) | every model on the same golden set |
| A3 | two GPU runs of the plate finder | the better setting chosen by golden and exam, not by validation |
| A4 | only if A1 says so | |

Do not train a model for release before B2 and C. A new golden set (the person's labelled captures) goes in after B2, so it is checked by the same rule.

## What is not decided here

- The value of A3 and A4 depends on A1.
- Which captures from the person's labelled data become golden. They must be reviewed, never auto-accepted, and must not touch training pictures (B2 checks this).

## Measured on 12 Dec (4,054 records, read only; script not kept)

A1, auto-accepted pictures
- 1,482 are auto-accepted. All are old imported pictures from `wb1-right` (1,156) and `wb2-right` (326). No live gate capture is auto-accepted. None has typed or backend digits. The audit sample was already reviewed, so none is left to audit.
- Human-reviewed pictures that had a proposal (the model's box at the start): the plate box moved by more than 20% overlap in 53 of 772 (7%) and by more than half in 38 (5%). The truck front changed in 11 of 1,141 (1%). These are pictures a person looked at, mostly because the model was not confident, so the real error of auto-accepted boxes is probably lower. It is not measured. A person must check a random 150 to know.
- In the splits: 1,252 auto-accepted pictures train and 220 are in validation (1,185 human-reviewed pictures train). Auto-accepted pictures are 51% of train and 34% of validation.

B1, leaks
- 370 pictures in train or validation touch a golden picture (same digits or same gate within ten minutes): 318 in train, 52 in validation. That is 13% of the 2,873 trained and validated pictures.
- 76 of 436 validation pictures (17%) have plate digits that also appear in train.

New finding, golden
- All 201 golden pictures are old imports from `wb1-right` (102) and `wb2-right` (99). None is from `gate-wb1-left`, `gate-wb2-left` or a live edge capture, and no golden picture is a night, left-gate or recent capture. The golden score says how a model reads the old imports, not the live gates. Reviewed pictures from the live edge: `gate-wb1-right` 273, `gate-wb1-left` 199, `gate-wb2-left` 108, `gate-wb2-right` 94.
- So the new golden set must be drawn from live gate captures, spread over all four gates and day and night, by the person's labels and by the rule in B2.

## Built: steps A2, B2, B3, B4 (12 Dec, owner approved)

`anpr_core/splits.py` (`place_records`, `assign_splits`), `anpr_ml/dataset.py` (`left_out`), the train job result (`left_out`). The split seed is now `v2`.

Rules now:
- A vehicle is the groups that share typed or backend digits. One vehicle, one split. Time is not used for train and validation (a busy gate would chain a whole day into one vehicle); it is still used for golden and the exam.
- Anything touching a golden picture (group, digits, same gate within ten minutes) is left out, as for the exam.
- Validation is people's work only. A vehicle with no human-reviewed picture trains; an auto-accepted picture of a validation vehicle is left out.
- Not changed: the OCR splits (`assign_ocr_splits`), the exam and golden choice rules.

Effect on the 12 Dec records (golden unchanged, 201):

| | before (v1) | after (v2) |
|---|---|---|
| train | 2,437 | 2,349 |
| validation | 436 | 143 |
| train or validation touching golden | 370 | 0 |
| validation digits also in train | 76 | 0 |
| auto-accepted in validation | 220 | 0 |

Checked pictures left out by a rule: 554 (touches golden 420, touches exam 123, auto-accepted in validation 11), which is 18% of the 3,046 checked pictures; before it was 173. Most are other frames of golden trucks. Validation is smaller (13% of the human-reviewed pictures); it only picks the last epoch and draws the curves, the golden set gives the final score. Old scores (v1) and new scores (v2) are not comparable: measure every model again (step C).

Adding golden pictures leaves out more pictures. Each added golden picture takes about two others with it.

## Done: the check of 150 random auto-accepted pictures (12 Dec)

`tools/flag_audit_sample.py --apply` put a seeded random 150 of the 1,482 auto-accepted pictures into the audit queue (stats show 150 waiting). Nothing else changed. A person opens the Audit queue on the Check page, types each plate blind and corrects the boxes if they are wrong. A save keeps the AI's original boxes in `proposals`, so afterwards: share with a moved plate box, share with a moved truck front, and plate text against the device read. Decision rule (A4): more than 3% wrong boxes means raise the auto-accept bar and run `tidy`. Fewer than 3% means keep them and run the human-only against human-plus-auto training pair (A3).

## Result of the 150-picture check (12 Dec)

A person checked all 150 (149 saved, 1 marked unusable). Against the AI's original boxes:

| | pictures |
|---|---|
| Plate box on the wrong thing (no overlap) | 4 |
| Plate box moved a little (overlap 0.71) | 1 |
| Picture unusable | 1 |
| Front box changed | 0 |
| Plate unreadable (box fine) | 19 |

Wrong or unusable: 5 of 150 = 3.3% (a 95% range of about 1% to 8%). That is just over the 3% line, and with 150 pictures it cannot be told from 3% or from 5%. All auto-accepted pictures have plate confidence between 0.7 and 0.85 (the bar of 0.85 in this plan would remove all but one of 1,332). Not done: raising the bar and `tidy`; the test below answers whether these pictures help at all.

## Done: a new golden slice from live gates (12 Dec)

`tools/sample_live_golden.py --per-cell 10 --apply` marked 80 pictures golden: 10 for each of the four gates, day and night (07:00 to 17:00 Oman time is day). Checked by a person, with a plate and a front box, one per vehicle, not exam, not background. The set is now 282 (202 old right-gate imports, 80 live). Cost: about 170 training pictures left out because they touch the new golden (left gates lost the most). Models trained before today, including the chosen plate finder, saw these pictures in training, so their score on the new slice is too good. A run that leaves them out is the fair baseline. Every training job re-measures the chosen model on the current golden, so nothing else is needed.

## Run 1: plate finder trained on people's pictures only (12 Dec)

Job `36973e64c80f`, seed 0, 50 epochs, 8 minutes: 698 train, 97 validation, 282 golden; score 0.616. The chosen plate finder scored 0.637 on the same golden (it was trained on the 80 new live pictures, so that number is too good). The gate refused it (gain -0.021). 1,278 pictures the AI alone had accepted were left out. Run 2 (the same plus those pictures) was not started.

## Decision (owner, 12 Dec): the plate finder trains on people's work and backend-confirmed plates

The AI's own confidence no longer makes a picture trainable for the plate finder. A picture trains when a person checked it, or when the backend confirmed its digits (`backend_digits` and `backend_plate` are set); its label is then the plate box that read those digits. Such a picture only trains: it is never validation or golden. `plate_trusted()` in `anpr_ml/dataset.py`; the train result shows `left_out.ai_only` (1,332 now). Effect on today's data: about 1,050 pictures train (49 of them backend-confirmed and unchecked), against 2,349 before. Not changed: the front finder still trains on the AI-accepted pictures, because the check found 0 of 150 front boxes wrong (plate boxes: 4 of 150). Say if that should change too.

## Decision (owner, 12 Dec): a backend-confirmed capture is a success, and it trains both finders

When the backend confirms the digits, the gate found the front, found the plate and read it. That is the use case, so those captures train on their own. `ImageRecord.backend_front` now stores the front box around the plate (the plate box and digits were already stored). `backend_trusted()` in `anpr_ml/dataset.py` gives a picture nobody has checked, but the backend confirmed, the gate's box as its label: the plate box for the plate finder, the front box for the front finder. They only train, never validation. Auto-train counts them as waiting (captured after the last run began). Captures kept before this change have no front box until `POST /api/edge/backend-reads` runs once; until then they train the plate finder only.

Metric: the share of vehicles the backend confirms, per gate and per software version (Capture analytics, "Confirmed"). It is the end-to-end result the owner cares about. It is not golden: a picture cannot both train and check the model, and the gate's own boxes cannot show a better model. Golden stays people's work.

## Far vehicles (owner, 12 Dec): the gate ignores a front under 10% of the frame

People marked 251 fronts "close enough" (160) or "too far to read" (91). Far ones fill 4% in the middle and 14% at most; close ones 19% in the middle. At a 10% minimum the gate stops 87 of 91 far fronts and loses 15 of 160 close ones (9%). On 259 recent captures, 78% of those with a front of 12% or more were backend-confirmed, against 15% of the smaller ones. Close enough does not mean readable: 33 of the 160 still had an unreadable plate.

Built: `MIN_READABLE_FRONT_AREA = 0.10` in `front_rules.py`, the default of `accept_front` (so the gate and the front exam use it). The labelling rule `keep_nearest_vehicle` keeps its 3%, so no stored label changes. Edge config `min_front_area` (default 0.10); a gate can pin `0.03` to keep the old behaviour. The front exam now needs 10% too, so an exam score before and after this change is not comparable (a candidate and the chosen model are scored with the same rule in one run). Not released: the edge needs a new version (1.8.0) and a person updates one gate first. Not verified on a gate. After release, compare that gate's confirmed rate with the others over a few days.
