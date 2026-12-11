# 22. Model training plan for every ANPR use case (revision 3, after six judges)

Status: written 11 Dec 2026, revised the same day after four reviews (a detector trainer, an OCR trainer, an evaluation lead, a delivery engineer). The owner wants the system working by Monday 14 Dec. Nothing here is built yet. Anything not finished by Monday is listed as not done, not claimed.

## Revision 3: what six judges scored and what changed (11 Dec)

Revision 2 scored 5.0 out of 10 (detector trainer 5.5, OCR trainer 6, evaluation lead 5, code checker 5.5, delivery engineer 4, daily users 4). Weakest steps: scorecard 2, reader gate 3, held and unreadable stratum 3, motion rule 3, `rear_side` class 3.5, reader as a whole 4, blind audit 4.5, schedule 4.3. Strongest: principles 6.6, form and category fields 7, S0 6.3.

### Corrections to facts in revision 2

- **Plate detection runs on every frame, before the front check** (`pipeline.py`). Decision 4 ("nothing else runs") is false as built. A rear stays out of reading and the backend only because no event is sent. Fix: run the plate detector only after a front is kept, with a test that a pass with no front never calls the reader or the backend. Until then Monday's protection is the weakest one and the release note says so.
- **Silver (backend-confirmed digits) is not safe for the hub reader.** The hub trains a joint digits-and-letters CRNN, so digit-only labels teach it that the letter zone is blank. Silver is out of every reader training run until the 100-plate check passes and a digits-only head exists.
- **The hub CRNN read 0 of 37 golden plates from scratch.** The 80% `plate_digits` candidate came from the laptop script `experiments/ocr_finetune`, not a hub job. The champion baseline is 71%, not 80%. The reader stays unchanged on Monday. After Monday: turn that script into a hub job so it can be repeated.
- **The weak tier does not match its description.** The code has no "old reader 90% sure" filter and no per-plate cap, accepts 3 to 6 digits (Omani plates go to 7), lets one photo sit in both weak and silver tiers, and does not exclude exam plates. All of this is fixed in the reader work, with tests.
- **A background-only retrain cannot be promoted today.** `decide` needs a gain in mAP on a golden set of fronts, and a release accepts only a champion. Fix: the scorer feeds a pilot release that does not change champion status. A person presses release. The registry is not touched until the pilot is judged.
- **The release pin needs more than a field.** `_offer` ignores the device, `_current_version` has no device argument, and the fleet's current release is the newest version for every gate, so other gates must skip a pinned release.
- **Far fronts and rears still feed training wrongly.** Far fronts train as positives, and rears (empty annotations) train the plate finder as "no plate" even when a plate is visible. Fix in the data export: skip not-fronts for the plate task.
- **Naming:** the function is `choose_golden`. A rear's `x<id>` group token only applies when no digits were read.

### Corrected statistics

| Claim | Corrected |
| --- | --- |
| Audit rate | At about 24 accepted reads a day, a 10% audit gives 2.4 a day. 300 audited reads would take about 125 days, 3,000 about 1,250 days. **Audit every accepted read** until the 99% bound is reached, then drop to a sample. At 100% the 300-read bound takes about 13 days and the 3,000-read bound about 125 days |
| False-front gate | A third of 40 baseline false fronts is 13 fixes. With an exact one-sided paired test, 7 fixed and 1 broken passes (p = 0.035); 6 fixed and 1 broken fails (p = 0.0625). Judge the median of 3 seeds, never the best |
| Reader gain | About 400 plates detect a gain of 4 to 5 points, not 1. The "1-point" row is deleted. The gate is net fixes of at least a third of baseline errors, with digits and letters each no worse than minus 3 points (a bound that 400 plates can show), buckets reported but descriptive |
| Hand-over 0.1% | "Wrong accepts times collision rate" is not a bound. Report an upper bound times an upper bound, using neighbouring-plate confusions for the collision rate. The claim stays unreachable until about 4 months of 100% audit |
| Unit | One pass is one item, for every rate. Repeat passes by one truck are not independent, so cluster by vehicle |
| Exam reuse | An exam is burned after 3 promotion decisions. Refresh a third of it each time |

### Exam fix

- "Near" is a person's answer (`near_enough`), not the champion's box area, so the labels do not move with the model.
- The exam is drawn from raw gate frames (the video job, about 6 hours), so a candidate's new false fronts and a changed threshold are visible. Rears the champion rejected finally appear.
- S0 reports **precision**: false fronts among a random sample of the champion's accepted passes. That is measurable now. Recall on rejected rears needs the raw frames.
- Split by vehicle: link repeat trucks across days by typed plate for every item, not only backend-confirmed ones.
- A held and unreadable stratum is added to the plate exam: at least 60 passes, correct means held, report wrong accepts there with a bound.
- Size first for what people can type: 150 non-fronts and 300 near fronts by Monday, grown to 300 and 500 after.

### Screens people need before the plan works (the daily users scored 4)

- **Blind mode.** The device read and the Gemini suggestion hidden until after save, for exam and audit items. Today the form pre-fills the read and asks Gemini by itself, which quietly contaminates the numbers.
- **Queues:** Audit (random picks already chosen, "3 of 3 done today"), Hard cases (with the reason), Exam (daily batches of about 60, progress bar).
- **Bulk "Not a front" must ask what it is** (rear, side, no vehicle). Today those rows get no label and do not feed the false-front count.
- **Form:** focus the plate box after Y and C, key hints on screen.
- **Gates page:** "last event at" and events since release, per gate. A red banner when a gate goes quiet. A push message is deferred.
- **Rears line for the gate supervisor:** "rears ignored today: N, no action needed", with a plain sentence on what the gate does with a truck that shows only its rear. Add a target for wrongly held trucks, not only hand-overs.
- **Camera page:** a per-version card (reads, unreadable, held) and a "go back to version N" button.
- **Scorecard:** four lines (right when accepted, wrongly held, gates quiet, checks done) with "not enough data yet, expect it by <date>". Until it exists, a hand-written weekly note.
- Say results as "right N of N audited, at least X% sure, claim possible by <date>", not "below X%".

### Monday scope, cut to what can work (judges: about 7 out of 10 when cut)

Build order: (1) copy `near_enough` and `not_front_kind` to the image, add the `exam` field with split exclusion, a seeded random sort; (2) S0 precision script with Wilson intervals; (3) `negative_repeat` and `seed` options, launch 3 seeds; (4) a pure scorer function and a plain command-line tool, result stored on the model record, no new job kind; (5) per-gate pin with pinned drafts and pilot release; (6) "last event" on the Gates page; (7) blind mode and queues; (8) a person presses release to one gate.

Parked after Monday: motion rule (needs a per-frame box in the log, an event change and an edge release, 12 to 16 hours), `rear_side` class (14 hours or more plus about 300 drawn boxes), reader work, plate finder (unchanged until the detector ships), scorecard page, push alerts.

Honest hours: about 33 for the engineering set plus about 12 for the screens. The earlier 25 was too low. Anything not done by Monday is said not done. The canary gate sees 10 to 20 passes a day, enough to show silence or a gross fault, not a false-front rate. The "clean" test is written before release: events by noon, and the not-front share of checked captures, with every send from the canary gate reviewed by a person.

Also open: the Ultralytics AGPL sign-off in `overnight-status.md` must be answered before a new model ships.


## What the judges changed

| Draft said | Judges found | Now |
| --- | --- | --- |
| Backend-confirmed passes are free positives for the front detector | A rear with a tailgate plate gives the same digits, so the backend confirms a rear. The error would grow every week | Removed for the detector. The backend tier trains the reader only |
| A plate low in the front box tells a rear from a front | A tailgate plate is also low in the box | Removed. The cue that works is motion: a front coming in grows across frames, a rear leaving shrinks |
| The 0.918 mAP is the detector baseline | The exam has fronts only, so the score cannot see a rear accepted as a front | First job: measure the champion's false-front rate. mAP stays a box-quality check |
| "Backend confirms" measures the pipeline | It confirms any read that matches a registered vehicle, so a wrong truck or wrong letters still pass | It is a pipeline signal. Accuracy comes from a blind audit sample |
| 150 to 200 plates, 400 front passes | Too few to show a one-point change or the 99% and 0.1% claims | Sizes and arithmetic below |
| Letters after Monday | The device reads letters right 23% of the time. Whole-plate accuracy stays low however good the digits get | Letters run in parallel from the start |
| Add a `vehicle_other` class | Every task is single class in the code, 52 examples, no boxes drawn. About 10 to 12 hours | Cut. Background-only first |
| Scorecard, shadow run, letters reader by Monday | About 25 hours of must-have work, the rest cannot finish | Cut or moved, see the schedule |

## The use cases and what each is judged on

| # | Use case | Model | Judged on |
| --- | --- | --- | --- |
| U1 | Front of the vehicle nearest the gate, near enough | `truck_front` detector plus rules | False-front rate (rears, sides, far trucks accepted) and near-front recall, per pass, at the gate's own threshold |
| U2 | Where is the plate | `plate` detector | Recall on true near fronts, and box overlap with the typed plate |
| U3 | What does it say, digits and letters | reader | Exact match on blind-typed plates, digits and letters separately and together, by blur bucket and Day or Night |
| U4 | Accept or hold | rule, maybe a policy later | Accepted accuracy with a lower bound, coverage, hand-over events with an upper bound |
| U5 | Backend confirms | not a model | A pipeline signal only. Never reported as accuracy |

## What the data says, and what the code does (checked 11 Dec)

- 2947 hub images, 677 typed plates, 311 unreadable, 52 rears or sides, 201 golden, 179 backend-confirmed. 2101 come from the old `wb1-right` flow. The live gates have 536 captures, 129 with per-frame reads, 77 checked.
- Champions: `truck_front` 0.918 mAP50-95, `plate` 0.537, `plate_digits` 80% exact on 150 typed plates. Gemini 3.1 Pro reads 93% of digits.
- The edge keeps a front only if its box is at least 3% of the frame (`MIN_FRONT_AREA` in `front_rules.py`). My draft said 8%. The 8% only raises a review flag.
- The golden set takes checked fronts only and skips background images (`pick_golden`). The exam cannot see a false front.
- Events and images exist only where the champion called a front. A rear it rejected never appears, so "false fronts out of all rears" cannot be measured from them. Raw frames from video would fix that (`video_api.py`, about 6 hours). Until then the metric is: of the champion's false fronts, how many the candidate rejects, plus recall on checked near fronts.
- `assign_splits` treats auto-accepted images as trusted, so they can sit in training and validation. Validation then partly scores the model's own earlier output.
- `group_key` is device, date and plate token. A rear's token is `x<id>`. One truck on two days is two groups, so a split "by plate" leaks across days.
- The hub trains `plate_ocr` (a CRNN, `torch_ocr.py`). The gates load `plate_digits` through `anpr_edge.digit_net`, and a release needs exactly `truck_front`, `plate`, `plate_digits`. A hub-trained reader cannot ship without a new edge reader and an edge release, about 12 to 16 hours, never run on a real Jetson. How the 80% `plate_digits` candidate was produced is not verified here. Check before promising a reader release.
- The silver tier writes digits-only text on a crop that also shows letters. That is fine for the digits reader we train now. It would teach a joint reader that the letter zone is blank.
- A detector that rejects real fronts makes the gate send nothing. The hub sees silence only. Nothing alerts on events per hour by release.
- Rollback is a withdraw. The gate then downloads the previous release again. It takes a heartbeat plus a download.
- Edge runs Ultralytics `.pt` files, not TensorRT. Gemini per-call cost is the real spend and is not tracked.

## Principles

1. **Measure first.** No retrain starts until the champion's false-front rate and the accepted-read accuracy are measured.
2. **One exam per use case, frozen, never trained on, typed blind** (no Gemini suggestion shown, no device read shown). Scored per pass, on the same items for champion and candidate.
3. **Label tiers.** Gold: typed blind by a person. Gold-assisted: a Gemini read a person confirmed. Usable for training, never in an exam. Silver: backend-confirmed digits, digits reader only, never in an exam or in any letters training. Bronze: the old device's file-name read, practice only.
4. **Split by vehicle.** Key on the backend vehicle id where there is one, else gate plus a 10-minute window. Hold out one gate and one fresh week. Record the settings version on every item. Auto-accepted images stay out of validation until audited.
5. **A random audit sample is the only source of accuracy rates.** 10% of accepted reads picked before anyone sees them, typed blind. Hard cases that people check go to training, not to the rates.
6. **A better picture beats a better model.** Camera settings and the hold rule come before model work on blur.
7. **Nothing changes a gate without a person's press, a one-gate trial first.**

## Sample sizes (95% one-sided)

| Claim | Needs |
| --- | --- |
| Accepted reads at least 99% right | about 300 audited accepted reads with 0 errors, 475 with 1, 630 with 2 |
| Wrong-vehicle hand-over at most 0.1% | about 3,000 audited accepted reads with 0 events. At about 40 vehicles a day with 60% accepted, four months or more |
| A reader gain of 1 point | about 400 blind-typed plates. 150 to 200 cannot show it. Two readers with no real gain would pass a 1-point gate about a third of the time |
| False-front rate down by a third | about 40 baseline false fronts, 6 to 8 fixed with at most 1 broken. That is about 200 passes where the baseline rate is 20%, about 400 where it is 10%. 100 rears can only show a rate that is already high |
| Near-front recall within 2 points | about 500 true near fronts, paired. 200 fronts give plus or minus 4 points |

Until the numbers exist the scorecard says "error is below X%" with the bound, not "99%". The 0.1% figure is reported as wrong accepts times the fleet's digit-collision rate, labelled as an estimate. The collision rate comes free from the fleet's plate list.

## Work plan

### 0. Measure first (Fri and Sat)

- Run the champion on checked captures and report its false-front rate, per gate, per pass, with an interval.
- Start the random audit sample: 10% of accepted reads, picked at random before anyone sees them, typed blind.
- Compare 100 backend-confirmed digits with a person's reading of the plate. Doc 16 says the backend's plates are always wrong. This plan uses them as silver. The number settles which is true.
- Check the 21 golden plates with no letters typed: do the plates have none, or were the letters never typed?
- Re-check the two probable mistyped golden labels (3423 vs 3422, 733 vs 713).

### 1. Front detector (U1)

1. **Hard-negative list.** Captures where the device found a front and the backend said "not found" (27), where frames disagree, or where the plate sits oddly. People check them with the new five-question form. Each rear or side becomes a background example. Tell the checkers that sampling is hard cases, so these do not set the rates.
2. **Add a category to the form** for "far front" and "no vehicle", and store `near_enough` on the image, not only on the event. Define far by box area, not opinion, and compare it with the 3% rule.
3. **Exam.** At least 300 passes where the picture is not a near front, plus about 500 near fronts. Chosen by vehicle and by gate, drawn from different captures than the mined training negatives. Add an `exam` field on images and exclude exam images in the split code.
4. **Scorer.** A front counts as accepted at the gate's own threshold and `MIN_FRONT_AREA`, run through `keep_nearest_vehicle`. New code in core plus an ml job and a new gate (about 8 to 10 hours). `decide` today compares mAP only.
5. **Retrain, background-only.** `train_handler` runs today (17 to 20 minutes on a spot GPU, under USD 1). Raise the share of hard negatives to about 10 to 15% of each epoch. Late mosaic close, night and motion-blur augmentation, no tiling. At least 3 seeds, since one run is noise.
6. **Motion rule.** Accept a front only if most frames in the pass agree and the box grows. Needs more frame data than the 129 captures now have, so it is built after the data grows. Class-agnostic NMS and the largest or lowest box picks the nearest vehicle.
7. **Experiment, later:** a `rear_side` class with drawn boxes (about 300 from live gates), against background-only. It needs class-map and gate work in the code (about 10 to 12 hours), so it is not part of Monday.
8. **Edge check.** Run the candidate on a Jetson at the gate's resolution and read `vehicle_ms` before any release.

Gate: paired test, p below 0.05, net fixes at least a third of the baseline false fronts, near-front recall paired lower bound no worse than minus 2 points.

### 2. Plate finder (U2)

Add live-gate checked plate boxes, day and night. Track box tightness because the reader depends on it. Needs its own small exam. No numbers promised yet.

### 3. Reader (U3), digits and letters in parallel

- **Two parts, not one string.** Digits and letters get their own head or a split at the boundary. Letters are a small classification problem of 20 to 30 classes.
- **Grammar.** List the real letter pairs from typed Omani plates. Reject or correct a pair that does not exist. Test on the current reader's top 3: fixes against new errors.
- **Arabic cross-check.** A small Arabic-letter classifier on the same typed crops. Agreement raises confidence, disagreement means hold. Test: how many wrong reads on the typed plates disagreement would catch.
- **Letter volume.** Gemini proposes, a person confirms, ordered by letter pairs the data lacks. These are gold-assisted, kept out of the exam. Synthetic plates (real fonts on real backgrounds) for rare pairs only, never in an exam.
- **Silver (backend digits).** Digits head only, weighted below gold, capped per plate and per day, balanced by gate and blur. One run without silver and one with, scored on unseen plate numbers.
- **Weak labels.** The weak tier keeps only plates the old reader was 90% sure of. That is easy plates and the old reader's mistakes. Do not rely on it for blur.
- **Blur and night.** Measure the real blur and contrast per gate and hour, then draw augmentation from those numbers. Model the IR wash-out (low contrast, lifted blacks, bloom, noise). Test realism: accuracy on synthetic blur against real blur of equal sharpness. Deblurred pictures are never labels.
- **Frame fusion.** Replay logged passes: average per-position character probabilities across frames, weighted by sharpness, against a plain vote.
- **Shipping.** A hub-trained reader cannot reach a gate until the edge reader and a release exist. Decide this first (see decisions below). Until then the reader is trained and scored, not shipped.

Gate: both readers scored on the same 400 blind-typed plates, paired test p below 0.05, net fixes at least a third of the baseline errors, digits and letters each no worse than minus 2 points, per blur bucket. The plate exam includes a held or unreadable stratum, since the gate must hold those passes and the old golden set has none.

### 4. Picture quality

Finish the night test on `wb1-left` (you save v5 from the camera page, I compare by settings version after a night). Then the IR lamp and defog write support (release 1.6.0). The settings version is recorded on every capture.

### 5. Accept policy (U4)

As in doc 21: replay logged passes with truth through rules, then a shadow rule on one gate. RL only if rules fall short and the data is enough. The shadow run and a per-gate pin are in the release work below.

### 6. Release safety

- Pin a release to one gate (`EdgeDevice` field, honoured in the offer and the heartbeat). About 3 hours.
- Alert on events per hour and review rate by release, so a detector that silences a gate is caught.
- Roll out to one gate Monday, watch, then fleet-wide only if clean.
- Real shadow evaluation (two model sets on one gate) is about 10 hours plus a device image. Cut. A one-gate canary and the by-release figures replace it.

## Corrected schedule

| When | Work | Hours |
| --- | --- | --- |
| Fri 11 | `exam` and category fields, split exclusion, regenerated types, form change. Start the random audit sample and the backend-digits check. People start checking the hard-negative list | about 7 |
| Sat 12 | Measure the champion's false-front rate. Front scorer and job. Evening: background-only retrain with the existing handler | 8 to 10 |
| Sun 13 | Per-gate release pin, events-per-hour alert. Retrain on the final data. Compare on the exam. Draft the release | about 6 |
| Mon 14 | Release to one gate only, watch events per hour and review rate. Fleet-wide Tuesday only if clean | |

Must-have set is about 25 hours. Everything beyond it moves after Monday.

## Not done by Monday (said now, not later)

- The reader release (needs the edge reader), the letters reader, the grammar and Arabic checks beyond a first test.
- The `rear_side` class, the motion rule, the shadow evaluation, the scorecard page.
- The 99% and 0.1% claims. They need the audit sample to grow for weeks.
- The 300-pass exam may not be fully checked by people by Monday. If not, the front gate runs on what is checked and says how many.

## Risks

- **Exam and training share the same mining.** Mitigation: draw the exam from different captures and a fresh week.
- **People tick through, and Gemini's errors become truth by habit.** Mitigation: blind typing for exam items, two answers before save, a sample checked twice to measure agreement.
- **A promoted detector rejects real fronts.** Mitigation: the recall gate, one-gate canary, events-per-hour alert.
- **The backend is not clean.** Mitigation: silver only, digits head only, sample checks.
- **Camera changes get credited to the model.** Mitigation: settings version on every item, and no model change on the same gate in the same week as a camera change.

## Decisions (owner, 11 Dec)

1. **Monday is a one-gate trial of the front detector only.** The reader stays as it is.
2. **Reader shipping keeps the `plate_digits` path the gates already load.** No edge reader for the hub's CRNN. How the 80% candidate was trained is still unverified; check before any reader release.
3. **Exam and audit plates are typed by hand by the team.** The priority is false detections as low as possible.
4. **A rear or side must never reach plate detection, reading or the backend.** It is labelled as the back of the vehicle. Today that holds only by silence: no front found, nothing else runs. To label it and to veto a rear overlapping a "front", the `rear_side` class moves from "later experiment" to wanted work after the Monday trial (about 10 to 12 hours: class maps, `wiring._detector`, the gate, the scorer). The form now records `not_front_kind` (rear, side, no vehicle) so the examples are counted and ready.
5. **Targets approved:** accepted reads at least 99% right, wrong-vehicle hand-over at most 0.1%, always reported with the bounds above.
6. **Partial backend matches never count as passes.** Omani plates run 3 to 7 digits, so a last-3 or first-3 match proves nothing.

## Build log

- 11 Dec: the check form asks what a not-front shows (rear, side, no vehicle), stored as `not_front_kind` (L50).
- Next: `exam` field on images with split exclusion, then the front scorer.
