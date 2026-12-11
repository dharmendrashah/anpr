# 22. Model training plan for every ANPR use case (revision 7)

Status: 11 Dec 2026. Scores by six judges (detector trainer, OCR trainer, evaluation lead, code checker, delivery engineer, daily users): revision 2 about 5.0, revision 4 about 6.1, revision 5 about 6.8, revision 6 about 7.4. This revision fixes every error the fourth round found. Built so far: the check form only (`ac760dd`, `ef0bb05`). Anything not finished is said so, not claimed. Scoring stops here: the remaining gaps are things that must be built and measured, not written.

Owner decisions (11 Dec):
1. The first release is a one-gate trial of the front detector only. The reader stays as it is.
2. Reader shipping keeps the `plate_digits` path the gates already load.
3. The team types the exam and audit plates by hand. False detections must be as low as possible.
4. A rear or side is labelled as the back of the vehicle and must never run plate reading or the backend.
5. Targets: accepted reads at least 99% right, wrong-vehicle hand-over at most 0.1%, always with bounds.
6. Partial backend matches (last 3, first 3) never count. Omani plates run 3 to 7 digits.

**Needs the owner's written yes or no** (section 0): (a) Monday 14 Dec is a measurement day and the pilot is Thu 17 Dec at the earliest. (b) Until edge 1.6.0 ships, rule 4 holds by detector silence only.

## 0. What Monday can and cannot be

- The build to the pilot is about 74 engineering hours (section 12). Room from Fri 11 to Thu 17 is about 76 (36 Fri to Sun, 40 Mon to Thu at 10 a day). That is no slack.
- **Proposed:** Monday is a **measurement day**: S0 numbers read, blind audit running, exam started, scorer and pin under test. The pilot goes to one gate on **Thu 17 Dec** at the earliest, only if the scorer, pin, pilot path and rollback drill are tested and the exam is decidable. Cut order if hours run short: bulk-kind screen, hard-cases filter, then the pilot slips to Fri 18. Blind mode, the Audit filter and the Gates banner are never cut.
- **Sunday 13:00 check:** scorer first half and exam field tested, or the plan says so and the dates move.
- "No difference, stay on the current detector" is a valid result. The exam needs at least 21 champion false fronts to be decidable. Fewer means "not decidable".
- **Rule 4 is not met until edge 1.6.0.** The plate detector runs before the front check (`pipeline.py:71`). Until 1.6.0 a rear stays out of reading and the backend only because no front is found. The release note says so. 1.6.0 gets its own one-gate canary on a different gate from the detector pilot.

## 1. Facts that shape the plan (checked against the code)

| Fact | Consequence |
| --- | --- |
| Edge keeps a front only if its box is at least 3% of the frame (`front_rules.py:21`). 8% only raises a review flag (`edge.py:92,122`) | "Near" is a person's answer. The box-area ratio (`EdgeEvent.vehicle_area`) is stored beside it. Disagreements over 10% of checked images trigger action (section 6.1) |
| Plate detection runs before the front check (`pipeline.py:71`) | Edge 1.6.0 moves it after, with a test that a pass with no front never calls the reader or the backend |
| `choose_golden` skips background images (`splits.py:67`) | A separate exam |
| Gate events exist only where the champion called a front. Imported device images with no front are stored UNUSABLE (`prelabel.py:98`) | The events-based exam holds only champion-accepted images. Those UNUSABLE imports are frames the champion rejected, so they supply the "new false front" side of the exam before raw frames exist (section 4) |
| `assign_splits` lets auto-accepted images into train and validation (`records.py:88`). `group_key` is device, date and plate token (`records.py:131`) | Section 4 |
| Reader data builders do not use `assign_splits`: `assign_ocr_splits` (`ocr.py:152`); `verified_samples` checks only `golden` (`ocr_dataset.py:138`); `weak_samples` includes auto-accepted images (L112) | Exam exclusion added in all four places, each with a test |
| `decide` compares front mAP only (`gate.py:35`), a release takes only a champion (`releases_api.py:172,178`), `promote_if_better` retires the old champion (`registry.py:154`). No restore exists | New `ModelRecord.front_exam` (`models.py:18`), a pilot path, a restore action |
| `TrainParams.seed` exists (`engine.py:99`). `TrainJobParams` (`job_params.py:46`, `extra="forbid"`) lacks it. `export_dataset` cannot repeat images | Add `seed`. `negative_repeat` writes duplicate files |
| `FrameRead` logs no box area, and `FrameRead.digits` allows 1 to 6 digits (`edge.py:159,166`). `EventIn` is `extra="forbid"` (`edge.py:332`) | One event-model change: box area and 1 to 7 digits. Event model, then hub, then edge 1.6.0 |
| The random sort goes in `edge_api._sorted` and `SORTS` (`edge_api.py:361`) | Named |
| `video_api.py` only serves playback | The frame sampler is new code |
| `ImageRecord` (`records.py:50`) has no `exam`, `near_enough`, `not_front_kind`, settings version, event id or capture time. For reviewed images these values sit on the event review | New fields `exam`, `near_enough`, `not_front_kind`, `front_area`, `settings_version`, `event_id`, `captured_at`; a backfill; regenerated types; a test that old records load |
| `backend_digits` allows 3 to 6 digits (`records.py:79`, `ocr_dataset.py:118`) | Raise to 7 |
| `MIN_FRONT_AREA` is already in core (`front_rules.py:21`). `vehicle_conf` 0.5 and `vehicle_imgsz` 960 live in `EdgeConfig` (`apps/edge/config.py:68,70`), which the hub cannot import | Those two constants move to core. A contract test checks the edge uses the same accept function |
| `digit_net.py` imports torch and sits in `apps/edge`. Core must not import ML (`AGENTS.md`). `apps/ml` is the home for heavy dependencies and the edge already depends on it (`apps/edge/pyproject.toml:6`) | Move `digit_net.py` into `apps/ml`. No new package. Root `pyproject.toml` lines 30, 54 and 58 hard-code the old path and are edited. A parity test: old and new nets give identical outputs on the same weights |
| The hub trains a joint CRNN (`ocr.py:18`) that read 0 of 37 plates from scratch (doc 16). The 80% `plate_digits` came from the laptop script `experiments/ocr_finetune`, registered next to a 71% champion (`register_digit_readers.py:27`) | Reader unchanged until the hub job exists (section 8) |
| `split_plate` returns empty for garbage, so two different garbage reads both score right (`ocr.py:56,118`) | Fix with a regression test |
| Release versions must rise (`releases_api.py:104`) | A pilot and a rollback each use a version number |
| The edge runs `.pt` files (`modelstore.py:64`). Rollback is a withdraw and the gate re-downloads | Stated time: one heartbeat plus the download |
| `look_reasons` (`edge.py:96`) has no plate-box check | That source is not used |
| `BoxIn.class_id` follows `HUB_CLASSES` (`edge_api.py:99`) | A new class passes review validation with no change there |
| `digit_net.py:25-27` has `BLANK_INDEX=10` and 11 classes | It is a CTC net. Whether the backbone can be split off is read on Fri |

## 2. Use cases and what each is judged on

| # | Use case | Judged on |
| --- | --- | --- |
| U1 | Front of the nearest vehicle, near enough | False fronts and near-front recall per exam image, exact paired tests |
| U2 | Plate position | Unchanged until U1 ships |
| U3 | Plate text | Per pass: accepted and right, accepted and wrong, or held. Digits and letters separately |
| U4 | Accept or hold | Accepted accuracy with an exact bound, coverage, wrongly held trucks, wrong-vehicle hand-overs |
| U5 | Backend confirms | A pipeline signal only. Never reported as accuracy |

**Definitions.** A wrong accept is an accepted read whose digits or letters differ from the typed plate. A **wrong-vehicle hand-over** is a wrong accept whose read equals another registered vehicle's plate. The 99% target counts wrong accepts. The 0.1% target counts hand-overs only. A truck-day with mixed outcomes counts as wrong if any accepted pass that day was wrong.

## 3. Measuring first (S0)

Nothing is retrained before S0.2 is read (schedule gate).

1. **Volumes.** From Firestore, per gate and for the fleet, by hour: accepted passes, night passes and the share of captures accepted (doc 21 showed 44 of 387, about 11%). The audit dates, the camera-test length and the quiet trigger come from these numbers.
2. **Precision now.** A seeded random sample of at least 200 champion-accepted passes, spread over the four gates (`sort=random&seed=` in `edge_api._sorted`), typed in blind mode. Report false fronts per gate and in total as k/n, the total weighted by each gate's volume. Unit: each not-front is its own unit; a truck-day counts as false if any of its passes is false. One method everywhere: exact Clopper-Pearson, with plates that repeat grouped and the bound taken on the group counts. No bootstrap.
3. **Backend digits against the plate.** 100 backend-confirmed reads drawn at random from the silver pool, stratified by gate, typed blind. Pass if at least 97 of 100 agree on all digits (lower bound about 92%).
4. **Golden labels.** Re-check 3423 vs 3422 and 733 vs 713. Count the 21 golden plates with no letters typed. Count distinct typed plate numbers.
5. **Raw frames (new code, about 6 hours, after the pilot).** A job samples frames at random times from gate video, runs the champion, and queues detections and non-detections for people. The unit is one frame. This is exam version 2.
6. **Pool count.** By Saturday noon the number of checked non-fronts is read and the pilot date is set from it (section 4).

## 4. Data rules: exams, splits, tiers, bias

- **Units.** Detector exam: one image per pass (the sharpest frame; frames of one pass are correlated and McNemar needs independent items). Audit and reader: one truck per day. Wrong reads of one plate on several days count separately (the conservative way), and the 629 must hold at least 400 distinct plates.
- **Tiers.** Gold: typed blind. Gold-assisted: a Gemini read a person confirmed, training only. Silver: backend-confirmed full-digit match, digits head only, never in an exam. Bronze: device file-name read, practice only.
- **Leak rule, from Monday.** An image is excluded from training and validation if it matches an exam image on the typed plate, or on the event id, or on the same gate within 10 minutes of `captured_at`. Imported images with no event fall back to the typed plate. A test checks each.
- **Auto-accepted images** stay out of validation until audited. **Hold out** one gate and a fresh week (the 7 days after the last training capture).
- **Detector exam composition.** 21 to 25 non-fronts and 150 near fronts drawn at random from champion-accepted passes. The non-fronts come from checked fronts-that-were-not and from the champion-rejected UNUSABLE imports. Exam false fronts must reach 21 or the result is "not decidable".
- **Non-front pool split.** Split by a seeded hash of the event id (imports by file name): 25 to the exam, 10 to a held-out negative set, the rest to training. Training needs at least 50, so the pool floor is 85. Below 85 there is no retrain and no pilot, and the report says "pool N of 85". The pool grows from daily checks and from raw frames.
- **Exam burn rule.** Each candidate counts as one look (its 3 seeds are one look, judged by the median seed). After 5 looks, a third of the exam is replaced from newly checked non-fronts that were not used in training.
- **Selection bias.** Hard-case checks go to training, not to rates. Rates come from random samples, per gate and per source, pooled with gate-volume weights.
- **Plate exam (week 2):** at least 400 blind-typed plates with distinct numbers, the 150 golden plates re-typed blind, and a held and unreadable group of at least 60 passes (two typists agree it is unreadable, correct means held, scored with a `held` field). The group is gated paired against the champion: wrong accepts no more than the champion's plus 2. It can bound wrong accepts at about 4.9% at best, so it cannot show 0.1%, and the report says so. The exam is enriched with risky reads (low confidence, blurry) and reported weighted back to the real mix, so it holds the wrong accepts the reader gate needs (section 5).

## 5. Sample sizes and gates (arithmetic re-derived)

| Claim | Needs |
| --- | --- |
| At least 99% right, 95% sure | One pre-declared test: 629 audited truck-days with at most 2 wrong (0.99^629 allows 2). Running counts are shown, labelled "not a claim". A third wrong read ends this test, the cause is fixed, and a new test starts on fresh reads. Failed data is never reused |
| Power of the 629 test | At a true 99.8% it passes about 86% of the time. At 99.5% only about 40%. The report says so |
| Reader or threshold change | Resets the count. Audit rows carry reader version, accept threshold and settings version. A front-detector or camera change does not reset it but is shown |
| Days to 629 truck-days at 100% audit | 4 a day: 158 days. 10 a day: 63. 24 a day: 27. 40 a day: 16. S0.1 picks the row. Over 60 days the plan says the claim is far off |
| Hand-over at most 0.1% | 2,995 audited truck-days with 0 hand-overs (0.999^2995 = 0.05). Direct count only |
| Detector rule | On the exam: exact one-sided McNemar p < 0.05, and fixes at least a third of the champion's false fronts. 7 fixed and 1 broken gives p = 0.035. 6 and 1 fails (0.0625). 5 and 0 passes the p rule (0.031), 4 and 0 fails, so the third-of-errors rule binds |
| Detector power | At least 21 champion false fronts in the exam (a third is 7). Fewer is "not decidable". 21 is a rule, not a derived floor |
| Limit on the pilot approval | The exam shows fixes, and with the UNUSABLE imports some new false fronts, but only from frames that exist. The pilot approval states this. Fleet-wide release needs exam version 2 from raw frames |
| Near-front recall floor | Champion-accepted near fronts cannot be gained, so the bound is the exact upper bound on lost/N (Clopper-Pearson) with N near fronts in the exam. It must be at most 2%. With 0 lost the bound is about 2.4% at N = 125 and 2.0% at N = 150, so the exam holds at least 150 near fronts and any loss fails the 2% bound unless N is larger. The pilot goes ahead only with every canary send reviewed and a written decision |
| Reader gate power | The paired exact test needs at least 5 fixes with 0 broken, so at least 15 baseline wrong accepts. At 1% wrong that is about 1,500 accepted truck-days; the exam is enriched with risky reads and weighted back so 15 exist. Otherwise "not decidable" |

**Audit.** Every accepted read is audited until the single 629 test is done. Repeat trucks are shown once per day. A 10% subsample is double-typed and disagreements are listed. An accepted read the checker calls unreadable counts as wrong. After the test the audit drops to 10%. Reported as: "N of 629 trucks checked (one per truck per day), k wrong, 95% sure at least X% right, claim possible between <date> and <date>".

**Detector gate.** Candidate and champion scored on the same exam images. Median of 3 seeds (the seed with the median false-front count), never the best. Reported at the gate's own threshold, plus the false-front count remaining with its upper bound. A threshold sweep is for reading only and is cut from the first scorer. A pass makes a candidate eligible for a pilot. A person presses release. `passed` is one rule written in the scorer: p < 0.05, fixes at least a third of the champion's false fronts, at least 21 false fronts present, and the recall upper bound at most 2%.

**Reader gate (after the pilot).** Per truck-day, three outcomes: accepted and right, accepted and wrong, held. Paired exact test on accepted-and-wrong, plus coverage: accepted-and-right coverage at most 3 points lower, shown with its interval. Net fixes at least a third of baseline wrong accepts. Digits exact and letters exact each at most 3 points worse. Buckets are descriptive. `decide_ocr` changes to match and `split_plate` is fixed.

## 6. Front detector work (U1), with the files

1. **Form and image fields (7 hours).** Built: front, near enough, what it is. To do: bulk "Not a front" asks the kind, plate box focused after Y and C, one key and Enter for a far front (no box, no "can't read"), key hints. Add the `ImageRecord` fields from section 1. A backfill copies the values for already-reviewed images from the event review. A test that old records load. Regenerate types.
   - If the person says "far" but the box is at least 3%: the rule kept a far front, which is a false front on the exam. If that is over 10% of checked images, a higher `MIN_FRONT_AREA` is tested on the exam with the scorer.
   - If the person says "near" but the box is under 3%: the rule dropped a near front. If that is over 10%, a lower value is tested the same way.
2. **Exam field (7 hours).** `exam` on `ImageRecord`, `choose_exam`, a toggle endpoint mirrored in review and undo like `golden`. Exclusion in `assign_splits`, `assign_ocr_splits`, `verified_samples` and `weak_samples`, each with a test, plus the leak-rule tests. Regression test first.
3. **Hard negatives.** Sources: `not_front_kind` answers, the small-vehicle flag, frames disagree, a front found but backend not found (weak, since an unregistered truck is common), disagreement between the champion and a candidate seed (once a candidate exists). The target is what exists, shown daily as "found / goal" in a Hard cases filter with reason chips (2 hours). A not-front has no boxes, so "drop negatives that hold a near front" means: drop any image whose review says near front is yes. Checkers stop when the goal is met.
4. **Scorer (15 hours).** `VEHICLE_CONF` and image size move to core. A pure function: a front counts if its score is at least the threshold and its box passes `keep_nearest_vehicle` and the area rule. Unit: one image per pass. A contract test checks the edge uses the same accept function on the same boxes (a small edge refactor, since `pipeline.py` inlines it). A hand-built paired table checks the exact p-values and the recall bound. A plain command-line tool takes the threshold, image size and the exam name as flags. The result goes in `ModelRecord.front_exam`. No new job kind. No sweep.
5. **Retrain (7 hours with seed and repeat).** `seed` added to `TrainJobParams`. `negative_repeat` writes copies of hard negatives, at most 5 repeats and about 10 to 15% of each epoch. 3 seeds in parallel on spot VMs, about 17 to 20 minutes each, under USD 1 per run. Overfit check: of the 10 held-out negatives (all accepted by the champion by construction), the candidate must reject at least 5. Waits if the pool is under 85. The spot launch is rehearsed first.
6. **Pilot path and restore (3 hours).** A candidate whose `front_exam` says "passed" may ride in a release to a pinned gate without becoming champion (`_champion` changes, with a test). A `restore champion` route and test, needed only after a promotion.
7. **Edge check (2 hours plus 2 for the Jetson load).** Run the exam through `wiring._detector` on a dev machine. Pass: edge decisions match the hub scorer on at least 99% of images, with mismatches listed by cause (preprocessing, NMS, threshold). One real load of the candidate on a Jetson on Tue 15, with `warm_up` and `mean_vehicle_ms` in `_by_release`.
8. **Plate finder (U2).** Unchanged until U1 ships. Not-fronts are skipped for the plate task in the export.

## 7. After the pilot: the veto and the motion rule

- **Edge 1.6.0 (about 6 hours).** The plate detector runs only after a front is kept, with the test. It logs front box area per frame and allows 1 to 7 digits in `FrameRead` (event model, hub, then edge). Release order: push the hub, wait for the deploy, tag `edge-v1.6.0`, one-gate canary on a gate that is not the detector pilot gate.
- **`rear_side` class (about 16 hours).** Box source until the frame sampler exists: the rear and side images the form already collected. After the sampler, raw frames. Code: `HUB_CLASSES` (`tasks.py:9`), `_labels_for_task` and `_write_yaml_files` (`dataset.py`), `handlers.py:245`, the one-front-box review rule (`edge_api.py:792`), `wiring._detector`, and the veto. **The veto decides**, not NMS: any `rear_side` box above its threshold that overlaps a front box with IoU of at least 0.5 rejects the pass, whatever the scores. NMS stays within each class. Tests: a vetoed pass never calls the reader or the backend, and a rear from a different vehicle (IoU under 0.5) does not veto a real front.
- **Motion rule.** After about 2 weeks of box logging, replay offline. It holds about 15 false fronts, so it can **reject** the rule but never approve it. Approval needs raw-frame replay at larger n. Bars written first: at least a third of false fronts removed, near-front loss at most 2 points. Parked until the data exists.

## 8. Reader work (after the pilot)

| Step | Plan |
| --- | --- |
| Reproduce the 80% | Read `digit_net.py` (Fri, 1 hour). Move it into `apps/ml`, fix the root paths, run the parity test. Turn `experiments/ocr_finetune` into a hub job (laptop paths and vendor imports removed). About 14 hours. Baseline 71% |
| Architecture | One shared backbone starting from the `plate_digits` weights, a CTC head for 3 to 7 digits, two fixed letter slots with a blank class, a masked loss for digits-only labels. Bars: digits exact no worse than 3 points below the champion, letters exact no worse than the champion. A test that masked-loss training leaves digits-only batches unchanged. The letter head trains only for letters with at least 10 examples each |
| Letter grammar | The official issued-series list, supplied by the team (confirm it exists first). If not supplied, pairs seen in typed plates flag only and never veto. Pass: net fixes of at least 5 with 0 broken on the exam, or the exact paired test |
| Arabic check | A separate small model and a Latin-to-Arabic letter table supplied by the team. The exam must hold at least 40 wrong letter reads (about 400 plates at 11% wrong), else "not decidable". Bar: catches at least 50% of wrong letter reads with at most 5% false holds |
| Letter volume | Gemini proposes, a person confirms, ordered by pairs the data lacks. A blind-typed slice of at least 100 plates measures agreement and checks letter order. Bar: the exact lower bound at least 80%. Below that Gemini is not used for labels |
| Silver | Only if section 3.3 passes. Digits head only, weight 0.5, capped per plate and per day, balanced by gate and blur, full matches only. The crop uses the plate-finder box (nobody typed these plates). Kept only if, on blurry exam plates, with silver gives at least 5 net fixes and 0 broken against without (the exact paired rule) and digits exact overall is no worse |
| Weak tier | Renamed "device digits" (the record stores no confidence). Fixes: 3 to 7 digits, no photo in two tiers, exam plates excluded, per-plate cap, validation digits excluded, auto-accepted excluded. A test for each |
| Blur and night | Measure real sharpness and contrast per gate and hour first. Realism needs at least 100 real plates per sharpness bucket. The exam over-samples blurry and night plates and reports weighted back to the real mix. With fewer, an interval criterion is used and called weak. Deblurred pictures are never labels |
| Frame fusion | String-level, weighted by sharpness and confidence. Replayed on at least 150 typed passes with a readable truth, drawn from the hard group. Bar: the exact paired rule, at least 5 net fixes with 0 broken against a plain vote |
| Shipping | A digits-only reader keeps the `plate_digits` path. A two-head reader, grammar, Arabic check and fusion need edge reader work (12 to 16 hours), week 2 |

## 9. Picture quality (S4)

- First count night passes per gate from S0.1. Alternate settings in night-only hour blocks on one gate, block order randomised, never the canary gate in the same week. Alternate automatically on the camera schedule where the feature allows, otherwise by hand by a named person. At least 60 passes per arm. A model-free plate sharpness metric on a fixed plate crop. Test at block level (Mann-Whitney on block medians) at alpha 0.05, median at least 20% higher. The duration is set from the measured night rate, not 10 a day. The read-share margin is dropped. Early stop: if holds rise by more than 10 points in an arm, switch back.
- Camera page: a per-version card (reads, unreadable, held, stop line) and a "go back to version N" button that states how long it takes. About 4 hours, built before the test starts.

## 10. Release safety and the people who watch it

- **Gates page (3 hours):** last event, events since release and `mean_vehicle_ms` per gate, with a red banner when quiet. Counted once, here.
- **Quiet trigger.** Set from each gate's measured hourly rate (S0.1): a gap longer than 4.6 mean gaps in the daytime (06:00 to 18:00 site time), which false-fires about 1% per gap, never under 2 hours. At 10 a day that is about 5.5 hours. After 14 days of history, the longest daytime gap in those 14 days, same floor.
- **Rollback trigger, written before release:** the quiet trigger fires, or at least 3 of the first 10 reviewed sends are marked not-front by a person, or more than 20% once at least 10 are reviewed. Review of sends happens after they are sent, so a rear can already have reached the backend. The written release decision says so.
- **Who is told.** The engineer on release day is the named watcher, and the owner names a gate-side supervisor. `tools/notify_human.py` reaches the owner only, so the owner forwards it, and the Gates banner is on the supervisor's screen. A one-line card for the gate while a gate is held: operators handle trucks by hand as they did before ANPR.
- **Pin (5 hours):** `EdgeDevice` field set through the API only. A release counts as pinned if any device's pin names it (`current_release` also needs to see devices). `_offer` and the heartbeat use the device. `_current_version` takes a device. The fleet release skips a pinned release. A withdrawn pin falls back to the fleet release. Types regenerated. Tests for each.
- **Rollback:** withdraw, then the gate re-downloads. Stated time: one heartbeat plus the download. A drill runs on Wed 16 with a named gate and a spare version number.
- **Gate supervisor line (1 hour):** "rears a person marked not-a-front today: N". It says "rears the gate rejected are not counted, because no event is created" until the veto exists. A truck showing only its rear: the gate sends nothing and the truck waits for the operator. Wrongly held trucks have "no count yet" until the operator's hold log exists.
- **Ultralytics AGPL:** the open sign-off in `overnight-status.md` must be answered before a new model ships.

## 11. Screens people need (in this order)

1. **Blind mode and an Audit filter (8 hours), first.** Blind mode hides the device read and the Gemini suggestion until after save, with a large plate and input. The Audit filter has the random picks already chosen, repeat trucks shown once, "3 of 3 done today", and a running "N of 629 trucks checked, k wrong, not a claim". A 20-plate dry run with the checker before the first real item. No audit or exam typing on today's pre-filled form. The 100-plate backend check is blind.
2. Bulk kind, plate-box focus, one-key far front, key hints, exam toggle (4 hours). Not on the cut list for the checkers' sake, but cut before blind mode.
3. Hard cases filter with reason chips and a count (2 hours, before the Saturday sweep).
4. Exam queue with progress bar and named typists (3 hours, before week 2).
5. Camera version card and go-back (4 hours).
6. Scorecard. Four lines (right when accepted N of 629 trucks with its bound, wrongly held, gates quiet, checks done today), this week against last, a false-fronts before-and-after line for the new detector, and one verdict. The verdict rule is written in advance: "Trusted" only if the single 629 test is met, "Not yet" otherwise, with a date range. Overview relabels: "mAP50-95" becomes "box accuracy on tests" and "Confirmed by backend" becomes "Matched by backend (not accuracy)". Until the scorecard exists, a weekly note written by the engineer on Mondays. Week 2.

## 12. People and hours

Engineering hours (to the pilot):

| Item | Hours | Block |
| --- | --- | --- |
| Read `digit_net.py` | 1 | Fri |
| S0: random sort, volume query, exact-interval script | 4 | Fri |
| Blind mode and Audit filter | 8 | Fri to Sat |
| Form and image fields, event id, capture time, settings version, backfill, types | 7 | Fri to Sat |
| Exam field, `choose_exam`, toggle, 4 exclusions, leak tests | 7 | Sat |
| Bulk kind, focus, one-key far front, hints, exam toggle UI | 4 | Sat to Sun |
| Hard cases filter | 2 | Sun |
| Scorer, first half (constants to core, pure function, tests) | 8 | Sun |
| **Fri to Sun** | **41** | room 36, so 5 spill to Mon |
| Scorer, second half (CLI, `front_exam`, contract test) | 7 | Mon to Tue |
| `seed`, `negative_repeat`, retrain launch and scoring | 7 | Mon to Tue |
| Pin | 5 | Tue |
| Pilot path and restore | 3 | Tue to Wed |
| Gates page and banner | 3 | Tue to Wed |
| Supervisor line | 1 | Wed |
| Edge replay on a dev machine | 2 | Tue |
| Jetson load of a candidate | 2 | Tue |
| Canary and rollback drill | 3 | Wed |
| **Mon to Thu** | **33** | room 40 |
| **Total to the pilot** | **74** | room 76, slack about 2 |
| After the pilot: raw-frame sampler 6, edge 1.6.0 6, `rear_side` 16, camera card 4, reader job 14, exam queue 3 | 49 | |

People (checking):

| Task | Count | Rate | Who |
| --- | --- | --- | --- |
| Precision sample | 200 passes | 100 a day | 2 people, 1 day |
| 100-plate backend check (blind) | 100 | 100 a day | 1 person, 1 day |
| First exam (what exists) | about 175 | 100 a day | 2 people, 1 day |
| Box drawing for `rear_side` | about 300 | 60 a day | 1 person, after the pilot starts |
| Daily read audit | S0.1 sets it | | a named person each day |
| Canary sends | 10 to 20 a day | | a named person each day |
| Plate exam | 610 plates | 60 a day per person | 2 people, 5 days, week 2 |

The weekend needs about 3 checkers (about 6 person-days for the first three tasks, all landing Sat and Sun once blind mode is up). With 2 the exam is partial and the result is "not decidable", which the plan allows. The owner names the checkers.

## 13. Schedule

| When | Work |
| --- | --- |
| Fri 11 | Read `digit_net.py`. S0 sort and volume query. Blind mode and Audit filter. Then image fields and exam field. No typing yet |
| Sat 12 | Blind mode done by morning (if not, everything slips). 20-plate dry run. Precision sample and 100-plate check start. Exam field with exclusions. Hard cases filter. Pool count at noon sets the pilot date |
| Sun 13 | Read S0.2 (earliest). Scorer first half. First exam typed. **13:00 check** (section 0) |
| Mon 14 | **Measurement day.** S0 numbers posted. Audit running. Scorer second half. `seed` and `negative_repeat` built |
| Tue 15 | Pin, edge replay, Jetson load of a candidate. Retrain 3 seeds if the pool is at least 85 and the exam is decidable |
| Wed 16 | Score. Pilot path, restore, Gates page. Rollback drill |
| Thu 17 | If passed and the owner has said yes: a person presses release to one gate and writes the clean test. If not, the plan says what slipped |
| Fri 18 and after | Raw-frame sampler, edge 1.6.0, exam version 2, `rear_side` boxes |
| Week 2 | `rear_side` training, scorecard, plate exam, camera card and the camera test, reader job |

If a step is not finished it moves later. It is not claimed.

## 14. Risks

- The exam and the training negatives come from one small pool. Mitigation: split by event-id hash, the leak rule, a fresh week, an overlap test. A pool under 85 means no retrain.
- A pilot judged on a thin exam that cannot see all harm. Mitigation: "not decidable" is valid, the UNUSABLE imports add some rejected frames, a person reviews every canary send, exam version 2 before any fleet-wide step.
- People tick through. Mitigation: blind typing, a dry run, a double-typed sample.
- Gemini errors become truth by habit. Mitigation: blind mode, and a Gemini-assisted label never enters an exam.
- A promoted detector rejects real fronts. Mitigation: the recall bound, one-gate canary, written rollback trigger, restore champion.
- New code (pilot path, restore, `_champion` change) breaks promotion. Mitigation: tests first, and the champion path stays unchanged for non-pilot releases.
- The `digit_net` move changes the production reader's import path. Mitigation: the parity test, and the edge reader is not released until it passes.
- Camera changes are credited to the model. Mitigation: settings version on every image, and no camera test on the canary gate.
- The 629 audit test fails or takes months. Mitigation: stated power and days table, a failed test restarts on fresh data, and the scorecard says "Not yet" with a date range.
- Staffing: 2 checkers instead of 3 over the weekend. Mitigation: smaller exam, "not decidable".
- Spot GPU capacity (lesson L12). Mitigation: retry, and the schedule leaves Tuesday and Wednesday for a retrain.
