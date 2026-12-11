# 22. Model training plan for every ANPR use case (revision 6)

Status: 11 Dec 2026. Scores by six judges (detector trainer, OCR trainer, evaluation lead, code checker, delivery engineer, daily users): revision 2 about 5.0, revision 4 about 6.1, revision 5 about 6.9. This revision fixes every error the third round found. Built so far: the check form only (`ac760dd`, `ef0bb05`). Anything not finished is said so, not claimed.

Owner decisions (11 Dec):
1. The first release is a one-gate trial of the front detector only. The reader stays as it is.
2. Reader shipping keeps the `plate_digits` path the gates already load.
3. The team types the exam and audit plates by hand. False detections must be as low as possible.
4. A rear or side is labelled as the back of the vehicle and must never run plate reading or the backend.
5. Targets: accepted reads at least 99% right, wrong-vehicle hand-over at most 0.1%, always with bounds.
6. Partial backend matches (last 3, first 3) never count. Omani plates run 3 to 7 digits.

**Needs the owner's written yes or no** (section 0): (a) Monday 14 Dec is a measurement day and the pilot is Wed 16 at the earliest. (b) Until edge 1.6.0 ships, rule 4 holds by detector silence only.

## 0. What Monday can and cannot be

- The Monday-to-pilot path is about 66 engineering hours (section 12). Friday to Sunday holds about 36. It does not fit, so the plan says so now instead of on Sunday.
- **Proposed:** Monday is a **measurement day**: S0 numbers read, blind audit running, exam started, pin and scorer under test. The pilot goes to one gate on **Wed 16 Dec** at the earliest, only if the scorer, pin and pilot path are tested and the exam is decidable.
- **Sunday 13:00 check:** if the scorer constants are in core and the pin has tests, the pilot may move up to Tuesday. Never to Monday unless every item in section 12 "Mon to Wed" is done.
- "No difference, stay on the current detector" is a valid result. The exam needs at least 21 champion false fronts to be decidable. Fewer means "not decidable".
- **Rule 4 is not met until edge 1.6.0.** The plate detector runs before the front check (`pipeline.py:71`). Until 1.6.0 a rear is kept out of reading and the backend only because no front is found. The release note says so. 1.6.0 gets its own one-gate canary.

## 1. Facts that shape the plan (checked against the code)

| Fact | Consequence |
| --- | --- |
| Edge keeps a front only if its box is at least 3% of the frame (`front_rules.py:21`). 8% only raises a review flag (`edge.py:92,122`) | "Near" is a person's answer. The box-area ratio (`EdgeEvent.vehicle_area`) is stored beside it and disagreements are reported. A disagreement rate over 10% triggers a review of the rule |
| Plate detection runs before the front check (`pipeline.py:71`) | Edge 1.6.0 moves it after, with a test that a pass with no front never calls the reader or the backend |
| `choose_golden` skips background images (`splits.py:67`) | A separate exam |
| Gate events exist only where the champion called a front. Imported device images with no front are stored UNUSABLE (`prelabel.py:98`) | Every Monday exam image was accepted by the champion. "Broken" can never occur there, so McNemar acts as a sign test and cannot see a candidate's new false fronts. Raw frames fix this (section 3.5) |
| `assign_splits` lets auto-accepted images into train and validation (`records.py:88`). `group_key` is device, date and plate token (`records.py:131`) | Section 4 |
| Reader data builders do not use `assign_splits`: `assign_ocr_splits` (`ocr.py:152`); `verified_samples` checks only `golden` (`ocr_dataset.py:138`); `weak_samples` includes auto-accepted images (L112) | Exam exclusion added in all four places, each with a test |
| `decide` compares front mAP only (`gate.py:35`), a release takes only a champion (`releases_api.py:172,178`), `promote_if_better` retires the old champion (`registry.py:154`). No restore exists | New `ModelRecord.front_exam` (`models.py:18`), a pilot path, a restore action |
| `TrainParams.seed` exists (`engine.py:99`). `TrainJobParams` (`job_params.py:46`, `extra="forbid"`) lacks it. `export_dataset` cannot repeat images | Add `seed`. `negative_repeat` writes duplicate files |
| `FrameRead` logs no box area, and `FrameRead.digits` allows 1 to 6 digits (`edge.py:159,166`). `EventIn` is `extra="forbid"` (`edge.py:332`) | One event-model change: box area and 1 to 7 digits. Event model, then hub, then edge 1.6.0 |
| The random sort goes in `edge_api._sorted` and `SORTS` (`edge_api.py:361`), not `capture_query` | Named correctly now |
| `video_api.py` only serves playback | The frame sampler is new code |
| `ImageRecord` (`records.py:50`) has no `exam`, `near_enough`, `not_front_kind` or settings version. For already-reviewed images these values sit only on the event review | New fields, a backfill, regenerated types, a test that old records load |
| `backend_digits` allows 3 to 6 digits (`records.py:79`, `ocr_dataset.py:118`) | Raise to 7 |
| `EdgeConfig` (vehicle confidence 0.5, image size, `MIN_FRONT_AREA`) lives in `apps/edge`. The hub cannot import it | The scorer's constants move to core. A contract test checks the edge uses the same accept function |
| `digit_net.py` imports torch and lives in `apps/edge`. Core must not import ML (`AGENTS.md`) | A new small package `packages/anpr-nets` holds torch nets and is imported by both ml and edge |
| The hub trains a joint CRNN (`ocr.py:18`) that read 0 of 37 plates from scratch (doc 16). The 80% `plate_digits` came from the laptop script `experiments/ocr_finetune`, registered next to a 71% champion (`register_digit_readers.py:27`) | Reader unchanged until the hub job exists (section 8) |
| `split_plate` returns empty for garbage, so two different garbage reads both score right (`ocr.py:56,118`) | Fix with a regression test |
| Release versions must rise (`releases_api.py:104`) | A pilot and a rollback each use a version number |
| The edge runs `.pt` files (`modelstore.py:64`). Rollback is a withdraw and the gate re-downloads | Stated time: one heartbeat plus the download |
| `look_reasons` (`edge.py:96`) has held, no_plate, backend_not_found, backend_failed, small_vehicle, frames_disagree. It has no plate-box check | The "plate-box-low" source is dropped |

## 2. Use cases and what each is judged on

| # | Use case | Judged on |
| --- | --- | --- |
| U1 | Front of the nearest vehicle, near enough | False fronts and near-front recall per exam image, exact paired tests |
| U2 | Plate position | Unchanged until U1 ships |
| U3 | Plate text | Per pass: accepted and right, accepted and wrong, or held. Digits and letters separately |
| U4 | Accept or hold | Accepted accuracy with an exact bound, coverage, wrongly held trucks, wrong-vehicle hand-overs |
| U5 | Backend confirms | A pipeline signal only. Never reported as accuracy |

**Definitions.** A wrong accept is an accepted read whose digits or letters differ from the typed plate. A **wrong-vehicle hand-over** is a wrong accept whose read equals another registered vehicle's plate. The 99% target counts wrong accepts. The 0.1% target counts hand-overs only, so it is not stricter than 99% by construction.

## 3. Measuring first (S0)

Nothing is retrained before S0.2 is read (schedule gate).

1. **Volumes.** From Firestore, per gate and for the fleet: accepted passes per day, and the share of captures accepted (doc 21 showed 44 of 387, about 11%). The audit dates come from these numbers.
2. **Precision now.** A seeded random sample of at least 200 champion-accepted passes, spread over the four gates (`sort=random&seed=` in `edge_api._sorted`). A person answers the form. Report false fronts per gate and total as k/n. The unit is the vehicle-day (all passes of one plate on one day count once). With no repeats the interval is exact (Clopper-Pearson). With repeats, a cluster-level exact bound is used. One method for the whole plan, never a bootstrap at 0 or few events.
3. **Backend digits against the plate.** 100 backend-confirmed reads drawn at random from the silver pool, stratified by gate, typed blind by a person. Pass if at least 97 of 100 agree on all digits (lower bound about 92%).
4. **Golden labels.** Re-check 3423 vs 3422 and 733 vs 713. Count the 21 golden plates with no letters typed. Count distinct typed plate numbers across all items.
5. **Raw frames (new code, about 6 hours, after Monday).** A job samples frames at random times from gate video, runs the champion, and queues detections and non-detections for people. The unit is one frame. This is the only way to see rears the champion rejects and a candidate newly accepts. It gives exam version 2.

If the champion's measured false-front rate in S0.2 is under 14%, the 150-item exam cannot hold 21 false fronts, and the plan says "not decidable" before any retrain is judged.

## 4. Data rules: exams, splits, tiers, bias

- **Units.** Detector exam: one image ("would the gate send a front from this image"). Audit and reader: one vehicle-day. Repeat passes by one truck are not independent.
- **Tiers.** Gold: typed blind. Gold-assisted: a Gemini read a person confirmed, training only. Silver: backend-confirmed full-digit match, digits head only, never in an exam. Bronze: device file-name read, practice only.
- **Leak rule, from Monday.** An image is excluded from training and validation if any of these match an exam image: the typed plate, the capture id, the pass id, or the same gate within a 10-minute window. A test checks each. This covers rears and far fronts that have no typed plate.
- **Auto-accepted images** stay out of validation until audited. **Hold out** one gate and a fresh week, defined as the 7 days after the last training capture.
- **Settings version** is a new field on every image.
- **Non-front pool split.** Non-fronts are split by a seeded hash of the capture id: the first 25 go to the exam, 10 to a held-out negative set, the rest to training. Training needs at least 50. If the checked non-fronts total under 85, the retrain waits and the plan says so.
- **Exam burn rule.** Every candidate scored on an exam counts as one look, each of the 3 seeds included. After 5 looks, a third of the exam is replaced.
- **Selection bias.** Hard-case checks go to training, not to rates. Rates come from random samples, per gate and per source.
- **Plate exam (week 2):** at least 400 blind-typed plates with distinct numbers, the 150 golden plates re-typed blind, and a held and unreadable group of at least 60 passes (two typists agree it is unreadable, correct means held, scored with a `held` field). The held group is gated paired against the champion (wrong accepts no higher). It can bound wrong accepts at about 4.9% at best, so it cannot show 0.1%, and the report says so.

## 5. Sample sizes and gates (arithmetic re-derived)

| Claim | Needs |
| --- | --- |
| At least 99% right, 95% sure | One pre-declared test: 629 audited vehicle-days with at most 2 wrong (0.99^629 allows 2). No claim is made earlier. Running counts are shown, labelled "not a claim" |
| Why one test | Stopping at 299/0, 474/1 or 629/2 is three looks and gives about a 10% false-claim chance, nearly double 5% |
| Days to 629 vehicle-days at 100% audit | 4 a day: 157 days. 10 a day: 63. 24 a day: 26. 40 a day: 16. S0.1 picks the row. If it is over 60 days the plan says the claim is far off |
| Hand-over at most 0.1% | 2,995 audited vehicle-days with 0 hand-overs (0.999^2995 = 0.05). Direct count only |
| Detector rule | On the exam: exact one-sided McNemar p < 0.05, and fixes at least a third of the champion's false fronts. 7 fixed and 1 broken gives p = 0.035. 6 and 1 fails (0.0625) |
| Detector power | At least 21 champion false fronts in the exam (a third is 7). Fewer is "not decidable". The 21 is a convention that gives 7 fixes, not a derived floor. 5 fixes and 0 broken already pass the p rule, so the third-of-errors rule is the binding one |
| Limit on the pilot approval | The Monday-era exam has only champion-accepted images, so it shows fixes, not new false fronts. The pilot approval states this, and fleet-wide release needs exam version 2 from raw frames |
| Near-front recall floor | The upper bound on (near fronts lost minus gained) at most 2% of near fronts, exact binomial on the discordant pairs. About 500 near fronts. With 300 the bound is about plus or minus 2 points, so the pilot goes ahead only with every canary send reviewed and a written decision |
| Reader gate power | With 400 passes the paired exact test needs at least 5 fixes with 0 broken, so at least 15 baseline wrong accepts (3.75%). Fewer is "not decidable". At about 1% wrong accepts it can never pass, so the reader is judged on a larger exam or reported as "not decidable" |

**Audit.** Every accepted read is audited until the single 629 test is done. A 10% subsample is double-typed and disagreements are listed. An accepted read the checker calls unreadable counts as wrong. After the test the audit drops to 10%. Results read: "right N of N audited vehicle-days, at least X% sure, claim possible by <date>".

**Detector gate.** Candidate and champion scored on the same exam images. Median of 3 seeds (the seed with the median false-front count), never the best. Reported at the gate's own threshold, plus the false-front count remaining with its upper bound. A threshold sweep is for reading only and is cut from the first scorer. A pass makes a candidate eligible for a pilot. A person presses release.

**Reader gate (after Monday).** Per vehicle-day, three outcomes: accepted and right, accepted and wrong, held. Paired exact test on accepted-and-wrong over all items, plus a coverage rule: accepted-and-right coverage at most 3 points lower, as a point estimate with its interval shown. Net fixes at least a third of baseline wrong accepts. Digits exact and letters exact each at most 3 points worse. Power as above. Buckets are descriptive. `decide_ocr` changes to match and `split_plate` is fixed.

## 6. Front detector work (U1), with the files

1. **Form and image fields (5 hours).** Built: front, near enough, what it is. To do: bulk "Not a front" asks the kind, plate box focused after Y and C, key hints. Add to `ImageRecord`: `near_enough`, `not_front_kind`, front-box area ratio, settings version. A backfill copies the values for already-reviewed images from the event review. A test that old records load. Regenerate types.
2. **Exam field (7 hours).** `exam` on `ImageRecord`, `choose_exam`, a toggle endpoint mirrored in review and undo like `golden`. Exclusion in `assign_splits`, `assign_ocr_splits`, `verified_samples` and `weak_samples`, each with a test, plus the leak-rule test from section 4. Regression test first.
3. **Hard negatives.** Sources: `not_front_kind` answers, the small-vehicle flag, frames disagree, a front found but backend not found (weak, since an unregistered truck is common), disagreement between the champion and a candidate seed. The target is what exists, shown daily as "found / goal". A not-front has no boxes, so "drop negatives that hold a near front" means: drop any image whose review says near front is yes.
4. **Scorer (15 hours).** `VEHICLE_CONF`, image size and `MIN_FRONT_AREA` move to core. A pure function: a front counts if its score is at least the threshold and its box passes `keep_nearest_vehicle`. Unit: one image. A contract test checks the edge uses the same accept function on the same boxes. A hand-built paired table checks the exact p-values and the recall bound. A plain command-line tool takes the threshold and image size as flags. The result goes in `ModelRecord.front_exam`. No new job kind. No sweep, no bootstrap in the first version.
5. **Retrain (7 hours with seed and repeat).** `seed` added to `TrainJobParams`. `negative_repeat` writes copies of hard negatives, at most 5 repeats and about 10 to 15% of each epoch. 3 seeds in parallel on spot VMs, about 17 to 20 minutes each, under USD 1 per run. Overfit check: the candidate must accept no more of the 10 held-out negatives than the champion does. Waits if fewer than 50 training negatives exist.
6. **Pilot path and restore (3 hours).** A candidate whose `front_exam` says "passed" may ride in a release to a pinned gate without becoming champion (`_champion` changes, with a test). A `restore champion` route and test.
7. **Edge check (2 hours).** Run the exam through `wiring._detector` on a dev machine. Pass: edge decisions match the hub scorer on at least 99% of images. The first load on the canary gate (with `warm_up`) and its `mean_vehicle_ms` in `_by_release` are the Jetson check.
8. **Plate finder (U2).** Unchanged until U1 ships. Not-fronts are skipped for the plate task in the export.

## 7. After the pilot: the veto and the motion rule

- **Edge 1.6.0 (about 6 hours).** The plate detector runs only after a front is kept, with the test. It logs front box area per frame and allows 1 to 7 digits in `FrameRead` (event model, hub, then edge). Release order: push the hub, wait for the deploy, tag `edge-v1.6.0`, one-gate canary.
- **`rear_side` class (about 16 hours).** Box source until the frame sampler exists: the rear and side images the form has already collected (52 today). After the sampler, raw frames. Code: `HUB_CLASSES` (`tasks.py:9`), `_labels_for_task` and `_write_yaml_files` (`dataset.py`), `handlers.py:245`, the one-front-box review rule (`edge_api.py:792`), `wiring._detector`, and the veto. **The veto decides**, not NMS: a `rear_side` box overlapping a front with an IoU of at least 0.5 and a higher score rejects the pass. NMS stays within each class. Tests: a vetoed pass never calls the reader or the backend, and a rear from a different vehicle (IoU under 0.5) does not veto a real front.
- **Motion rule.** After about 2 weeks of box logging, replay offline. Accept only if most frames agree and the box grows. A stopped truck falls back to the current rule. The replay holds only about 15 false fronts, so it can **reject** the rule but never approve it. Bars written first: at least a third of false fronts removed, near-front loss at most 2 points. Parked until the data exists.

## 8. Reader work (after the pilot)

| Step | Plan |
| --- | --- |
| Reproduce the 80% | First confirm `plate_digits` is a CTC net with a separable backbone (read `digit_net.py`, Friday, 1 hour). Move the nets to the new `packages/anpr-nets`, then turn `experiments/ocr_finetune` into a hub job (laptop paths and vendor imports removed). About 15 hours. Baseline 71% |
| Architecture | One shared backbone starting from the `plate_digits` weights, a CTC head for 3 to 7 digits, two fixed letter slots with a blank class, a masked loss for digits-only labels. Bar: digits exact no worse than 3 points below the champion on the exam. The letter head trains only for letters with at least 10 examples each |
| Letter grammar | The official issued-series list, supplied by the team. If not supplied, pairs seen in typed plates flag only and never veto. Reader: the new two-head reader. Pass: net fixes of at least 3 on the exam |
| Arabic check | A separate small model and a Latin-to-Arabic letter table supplied by the team. Needs at least 40 wrong letter reads in the exam to be testable, else "not decidable". Bar: catches at least 50% of wrong letter reads with at most 5% false holds |
| Letter volume | Gemini proposes, a person confirms, ordered by pairs the data lacks. A blind-typed slice of at least 100 plates measures agreement (plus or minus 7 points at 85%) and checks letter order. Bar: at least 85%. Below that Gemini is not used for labels |
| Silver | Only if section 3.3 passes. Digits head only, weight 0.5, capped per plate and per day, balanced by gate and blur, full matches only. The crop uses the plate-finder box (nobody typed these plates, so there is no human box). Kept only if, with silver, digits exact on the exam is no worse and the blurry bucket is at least 1 point better than without |
| Weak tier | Renamed "device digits" (the record stores no confidence, so a confidence filter is not possible). Fixes: 3 to 7 digits, no photo in two tiers, exam plates excluded, per-plate cap, validation digits excluded, auto-accepted excluded. A test for each |
| Blur and night | Measure real sharpness and contrast per gate and hour first. Realism needs at least 100 real plates per sharpness bucket. The exam is stratified to supply them (blurry and night plates over-sampled). With fewer, an interval criterion is used and called weak. Deblurred pictures are never labels |
| Frame fusion | String-level, weighted by sharpness and confidence. Replayed on at least 150 typed passes, drawn from the held and hard groups (not only accepted ones). Bar: at least 3 net fixes over a plain vote |
| Shipping | A digits-only reader keeps the `plate_digits` path. One real Jetson load of a `plate_digits` candidate on Wed 16 Dec. A two-head reader, grammar, Arabic check and fusion need edge reader work (12 to 16 hours), week 2 |

## 9. Picture quality (S4)

- Alternate settings in night-only hour blocks on one gate, with the block order randomised, never the canary gate in the same week. At least 60 passes per arm. A model-free plate sharpness metric. Test: Mann-Whitney on per-pass sharpness, median at least 20% higher. At about 10 passes a gate a day, 120 passes take about 12 days. The read-share margin is dropped (about plus or minus 12 points at n = 60). Hold rate is the early-stop: if holds rise by more than 10 points in an arm, switch back.
- Camera page: a per-version card (reads, unreadable, held) and a "go back to version N" button that states how long it takes. About 4 hours, built before the test starts.

## 10. Release safety and the people who watch it

- **Gates page (3 hours):** last event, events since release and `mean_vehicle_ms` per gate, with a red banner when quiet. Counted once, here.
- **Quiet trigger.** A fixed 3 daytime hours without an event (daytime is 06:00 to 18:00 site time) until 14 days of history exist, then the longest daytime gap in the previous 14 days, never under 2 hours.
- **Rollback trigger, written before release:** the quiet trigger fires, or more than 20% of the canary gate's sends are marked not-front by a person. "Fewer than 3 events by noon" is dropped (noise at 10 to 20 sends a day). Review of sends happens after they are sent, so a rear can already have reached the backend. The written release decision says so.
- **Named watcher:** the engineer on release day, and the owner names a gate-side person. When the rollback trigger fires on the canary gate, the engineer sends one message with `tools/notify_human.py`. No other push alerts are built yet.
- **Pin (5 hours):** `EdgeDevice` field set through the API only. A release counts as pinned if any device's pin names it. `_offer` and the heartbeat use the device. `_current_version` takes a device. The fleet release skips a pinned release. A withdrawn pin falls back to the fleet release. Types regenerated. Tests for each.
- **Rollback:** withdraw, then the gate re-downloads. Stated time: one heartbeat plus the download. A drill runs before the first pilot. `restore champion` is needed only after a promotion.
- **Gate supervisor line:** "rears a person marked not-a-front today: N". It says "rears the gate rejected are not counted, because no event is created" until the veto exists. One sentence on what happens to a truck showing only its rear: the gate sends nothing and the truck waits for the operator. The line costs 1 hour. The target for wrongly held trucks needs a count, which needs the operator's hold log, so it is "no count yet" until then.
- **Ultralytics AGPL:** the open sign-off in `overnight-status.md` must be answered before a new model ships.

## 11. Screens people need (in this order)

1. **Blind mode and an Audit filter (8 hours), first.** Blind mode hides the device read and the Gemini suggestion until after save, with a large plate and input. The Audit filter has the random picks already chosen, "3 of 3 done today", and a running "N of 629, k wrong, not a claim". No audit or exam typing happens on today's pre-filled form. The 100-plate backend check is done in blind mode.
2. Bulk kind, plate-box focus, key hints, exam toggle (4 hours). Not on the cut list.
3. Hard cases filter with reason chips and a count (before the Saturday sweep, 2 hours).
4. Exam queue with progress bar and named typists (before week 2).
5. Camera version card and go-back (4 hours).
6. Scorecard. Four lines (right when accepted N of N vehicle-days with its bound, wrongly held, gates quiet, checks done today), this week against last, and one verdict. The verdict rule is written in advance: "Trusted" only if the single 629 test is met, "Not yet" otherwise, with the date. Overview relabels: "mAP50-95" becomes "box accuracy on tests" and "Confirmed by backend" becomes "Matched by backend (not accuracy)". Until the scorecard exists, a weekly note written by the engineer on Mondays. Week 2.

## 12. People and hours

Engineering hours (Monday-to-pilot path):

| Item | Hours | Block |
| --- | --- | --- |
| S0: random sort, volume query, exact-interval script | 4 | Fri to Sun |
| Form and image fields, settings version, backfill, types | 5 | Fri to Sun |
| Exam field, `choose_exam`, toggle, 4 exclusions, leak tests | 7 | Fri to Sun |
| Blind mode and Audit filter | 8 | Fri to Sun |
| Bulk kind, focus, hints, exam toggle UI | 4 | Fri to Sun |
| Scorer, first half (constants to core, pure function, tests) | 8 | Sun |
| Scorer, second half (CLI, `front_exam`, contract test) | 7 | Mon to Wed |
| `seed`, `negative_repeat`, retrain launch and scoring | 7 | Mon to Wed |
| Pin | 5 | Mon to Wed |
| Pilot path and restore | 3 | Mon to Wed |
| Gates page and banner | 3 | Mon to Wed |
| Edge replay on a dev machine | 2 | Mon to Wed |
| Canary and rollback drill | 3 | Mon to Wed |
| **Total to the pilot** | **66** | Fri to Sun 36, Mon to Wed 30 |
| After the pilot: raw-frame sampler 6, edge 1.6.0 6, `rear_side` 16, camera card 4, reader job 15 | 47 | |

Fri to Sun holds 36 hours, so Friday to Sunday has no spare time. If a Fri to Sun item slips, the pilot slips with it.

People (checking):

| Task | Count | Rate | Who |
| --- | --- | --- | --- |
| Precision sample | 200 passes | 100 a day | 2 people, 1 day |
| 100-plate backend check (blind) | 100 | 100 a day | 1 person, 1 day |
| First exam (what exists) | about 150 to 250 | 100 a day | 2 people, 1 day |
| Box drawing for `rear_side` | about 300 | 60 a day | 1 person, after the pilot starts |
| Daily read audit | S0.1 sets it | | a named person each day |
| Canary sends | 10 to 20 a day | | a named person each day |
| Plate exam | 610 plates | 60 a day per person | 2 people, 5 days, week 2 |

The weekend needs about 3 checkers (about 6 person-days over Fri to Sun for the first three tasks). With 2 the exam is partial and the result is "not decidable", which the plan allows.

## 13. Schedule

| When | Work |
| --- | --- |
| Fri 11 | Read `digit_net.py` (1 hour). S0 sort, volume query, intervals. Form and image fields, exam field with exclusions. Blind mode and Audit filter start. Precision sample and the 100-plate check start once blind mode is up (Sat morning at the latest) |
| Sat 12 | Blind mode and Audit filter done. Read S0.1 and S0.2. Bulk kind, focus, hints. Scorer first half. Hard cases filter. Typing continues. Seeds launch only if section 4's pool rule is met |
| Sun 13 | Scorer first half done. **13:00 check** (section 0). Retrain only if the gate in section 3 passes |
| Mon 14 | **Measurement day.** S0 numbers posted. Audit running. Exam in progress. Scorer second half, pin start |
| Tue 15 | Pin, pilot path, restore, Gates page. Edge replay. Retrain and score if the exam is decidable |
| Wed 16 | Rollback drill. Jetson load of a `plate_digits` candidate. If passed: a person presses release to one gate and writes the clean test. If not: the plan says what slipped |
| Thu to Fri | Raw-frame sampler, edge 1.6.0, exam version 2, `rear_side` boxes |
| Week 2 | `rear_side` training, scorecard, plate exam, camera card and the camera test, reader job |

If a step is not finished it moves later. It is not claimed.

## 14. Risks

- The exam and the training negatives come from one small pool. Mitigation: split by capture-id hash, the leak rule, a fresh week, an overlap test. A pool under 85 means no retrain.
- A pilot judged on a thin exam that cannot see harm. Mitigation: "not decidable" is valid, a person reviews every canary send, exam version 2 before any fleet-wide step.
- People tick through. Mitigation: blind typing, a checked-twice sample.
- Gemini errors become truth by habit. Mitigation: blind mode, and a Gemini-assisted label never enters an exam.
- A promoted detector rejects real fronts. Mitigation: the recall bound, one-gate canary, written rollback trigger, restore champion.
- New code (pilot path, restore, `_champion` change) breaks promotion. Mitigation: tests first, and the champion path stays unchanged for non-pilot releases.
- Camera changes are credited to the model. Mitigation: settings version on every image, and no camera test on the canary gate.
- Staffing: 2 checkers instead of 3 over the weekend. Mitigation: smaller exam, "not decidable".
- Spot GPU capacity (lesson L12). Mitigation: retry, and the schedule leaves Tuesday for a retrain.
