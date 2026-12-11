# 22. Model training plan for every ANPR use case (revision 10)

Status: 11 Dec 2026. Scores by six judges (detector trainer, OCR trainer, evaluation lead, code checker, delivery engineer, daily users): revision 2 about 5.0, revision 4 about 6.1, revision 5 about 6.8, revision 6 about 7.4, revision 7 about 7.7, revision 8 about 8.0, revision 9 about 8.2. This revision fixes every error the seventh round found. Built so far: the check form only (`ac760dd`, `ef0bb05`). Anything not finished is said so, not claimed.

Owner decisions (11 Dec):
1. Measurement comes first. The first release is a one-gate trial of the front detector only, and only if the exam is decidable. The reader stays as it is.
2. Reader shipping keeps the `plate_digits` path the gates already load.
3. The team types the exam and audit plates by hand. False detections must be as low as possible.
4. A rear or side is labelled as the back of the vehicle and must never run plate reading or the backend.
5. Targets: accepted reads at least 99% right, wrong-vehicle hand-over at most 0.1%, always with bounds.
6. Partial backend matches (last 3, first 3) never count. Omani plates run 3 to 7 digits.

**Answered by the owner on 11 Dec:** (a) Monday 14 Dec is a measurement day and the planned pilot is Mon 21 Dec. (b) Until edge 1.6.0 ships, rule 4 holds by detector silence only, and the rear fix is the first edge release. (c) the checkers and the gate-side people use the hub themselves, so no names, no messages and no alert channel are needed. (d) The Ultralytics AGPL use is signed off. (e) The 3% recall bound is approved. (f) The Oman issued-series list and the Latin-to-Arabic letter table do not exist, so the flag-only fallback is the plan. The hub token stays as it is for now (the owner will rotate it later). Camera v5 on `wb1-left` is saved and working.

No owner answer is open. The pilot press is still a person's decision on the day, after the exam passes.

## 0. What Monday can and cannot be

- The build to the pilot is about 88 engineering hours (section 12). Room is about 76 to Thu 17, 86 to Fri 18 and 96 to Mon 21. 88 does not fit Fri 18. Mon 21 leaves about 7 hours (7%) if the press takes an hour. So **Mon 21 is the planned and earliest pilot date.** The date is confirmed on Wed 16 from real progress.
- **Monday 14 is a measurement day:** S0 numbers read, blind audit running, exam started, scorer under test.
- **Honest odds.** The pilot needs a pool of at least 75 champion-accepted non-fronts, at least 21 champion false fronts in the exam, a candidate that fixes at least a third of them, the owner's answers (all given on 11 Dec). The likely result is "not decidable, stay on the current detector". That is a valid result, and the useful Monday output is the S0 numbers.
- **Sunday 13:00 check:** exam field and bulk kind tested (the scorer's first half starts then and finishes Mon), or the plan says so and the dates move.
- Cut order if hours run short: key hints, then the exam toggle screen, then the hard-cases filter. Blind mode, the Audit filter, bulk kind, plate focus, the one-key far front, the hold log and the Gates banner are never cut.
- **Rule 4 is not met until edge 1.6.0.** The plate detector runs before the front check (`pipeline.py:71`). Until 1.6.0 a rear stays out of reading and the backend only because no front is found. The release note says so. 1.6.0 gets its own one-gate canary on a different gate from the detector pilot.

## 1. Facts that shape the plan (checked against the code)

| Fact | Consequence |
| --- | --- |
| Edge keeps a front only if its box is at least 3% of the frame (`front_rules.py:21`). 8% only raises a review flag (`edge.py:92,122`) | "Near" is a person's answer. The box-area ratio (`EdgeEvent.vehicle_area`) is stored beside it. Disagreements over 10% of checked images trigger action (section 6.1) |
| Plate detection runs before the front check (`pipeline.py:71`). `pipeline.py:76` composes core functions; the confidence threshold is applied in the detector (`wiring.py:70`, `engine.py:172`) | Edge 1.6.0 moves plate detection after the front check, with a test that a pass with no front never calls the reader or the backend |
| `choose_golden` skips background images (`splits.py:67`) | A separate exam |
| Gate events exist only where the champion called a front. Imported device images with no front found are stored UNUSABLE (`prelabel.py:98`) | The events exam holds only champion-accepted images. The imports are champion-rejected frames. They form a separate "rejected set" used only to check that a candidate does not newly accept them (section 4). They never count toward the 21 false fronts or the pool |
| `assign_splits` lets auto-accepted images into train and validation (`records.py:88`). `group_key` is device, date and plate token (`records.py:131`) | Section 4 |
| Reader data builders do not use `assign_splits`: `assign_ocr_splits` (`ocr.py:152`); `verified_samples` checks only `golden` (`ocr_dataset.py:138`); `weak_samples` includes auto-accepted images (L112) | Exam exclusion added in all four places, each with a test |
| `decide` compares front mAP only (`gate.py:35`), a release takes only a champion (`releases_api.py:172,178`), `promote_if_better` retires the old champion (`registry.py:154`). No restore exists | New `ModelRecord.front_exam` (`models.py:18`), a pilot path, a restore action |
| `TrainParams.seed` exists (`engine.py:99`). `TrainJobParams` (`job_params.py:46`, `extra="forbid"`) lacks it. `export_dataset` cannot repeat images | Add `seed`. `negative_repeat` writes duplicate files |
| `FrameRead` logs no box area, and `FrameRead.digits` and `EventIn.digits` allow 1 to 6 digits (`edge.py:159,166,340`). `EventIn` is `extra="forbid"` (`edge.py:332`) | One event-model change in edge 1.6.0: box area and 1 to 7 digits in both fields. Event model, then hub, then edge |
| `PLATE_PATTERN` is 1 to 6 digits (`records.py:94`) and the form check matches it | Raised to 7 with the image fields. The web regex is generated from core (`classes.gen.ts:6`), so it follows after regenerating types. `split_plate` (`ocr.py:56`) has no limit and only gets a 7-digit test |
| The random sort goes in `edge_api._sorted` and `SORTS` (`edge_api.py:361`) | Named |
| `video_api.py` only serves playback | The frame sampler is new code |
| `ImageRecord` (`records.py:50`) has no `exam`, `near_enough`, `not_front_kind`, settings version, event id or capture time. For reviewed images these values sit on the event review (`CaptureReview.image_id`, `edge.py:88`) | New fields `exam`, `near_enough`, `not_front_kind`, `front_area`, `settings_version`, `event_id`, `captured_at`; a backfill; regenerated types; a test that old records load |
| `backend_digits` allows 3 to 6 digits (`records.py:79`, `ocr_dataset.py:118`) | Raise to 7 |
| `MIN_FRONT_AREA` is already in core (`front_rules.py:21`). `vehicle_conf` 0.5 and `vehicle_imgsz` 960 live in `EdgeConfig` (`apps/edge/config.py:68,70`), which the hub cannot import | Both move to core. One core function `accept_fronts` is called by the scorer and by the edge detector (`wiring.py:70` and the confidence call at `engine.py:172`). A contract test on the repo checks they agree. The dev replay (section 6.7) checks the released edge version |
| `digit_net.py` imports torch and sits in `apps/edge`. Core must not import ML (`AGENTS.md`). `apps/ml` is the home for heavy dependencies and the edge already depends on it (`apps/edge/pyproject.toml:6`) | Move `digit_net.py` into `apps/ml` as part of the reader job (section 8). It ships in edge 1.7.0 with the reader, not in 1.6.0, so a failed parity test cannot delay the rear fix. Edits: root `pyproject.toml` line 30 (ruff exclude path) and line 54 (mypy override module name), the string import at `wiring.py:52`, and a torch extra in `apps/ml/pyproject.toml`. Line 58 (coverage) and `check.sh` need no edit. A parity test: outputs saved from the old net before the move match the new net on the same weights (runs locally, torch is not in CI) |
| The hub trains a joint CRNN (`ocr.py:18`) that read 0 of 37 plates from scratch (doc 16). The 80% `plate_digits` came from the laptop script `experiments/ocr_finetune`, registered next to a 71% champion (`register_digit_readers.py:27`) | Reader unchanged until the hub job exists (section 8) |
| `split_plate` returns empty for garbage, so two different garbage reads both score right (`ocr.py:56,118`) | Fix with a regression test |
| Release versions must rise (`releases_api.py:104`) | A pilot and a rollback each use a version number |
| The edge runs `.pt` files (`modelstore.py:64`). Rollback is a withdraw and the gate re-downloads | Stated time: one heartbeat plus the download |
| `look_reasons` is at `edge.py:106` (line 96 is the reason tuple) and has no plate-box check | That source is not used |
| `BoxIn.class_id` follows `HUB_CLASSES` (`edge_api.py:99`) | A new class passes review validation with no change there |
| `digit_net.py:25-27` has `BLANK_INDEX=10` and 11 classes | It is a CTC net. Whether the backbone can be split off is read after the pilot |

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
   - **First reading, Fri 11 Dec** (`tools/read_volumes.py`, events 9 to 11 Dec only, so 3 site days; "read" is the device's own decision and still contains false fronts, and plates seen twice a day are not merged): fleet 553 captures, 231 read, about 77 read a day over four gates. Read per day: `wb1-left` 31.7 (56% of its captures), `wb1-right` 23.7 (33%), `wb2-right` 12.3 (49%), `wb2-left` 9.3 (32%). Night (outside 06:00 to 18:00 site time): 9.7, 10.0, 2.0 and 0.0 a day. So the doc 21 share of about 11% is not the share of captures the device reads (32 to 56%): it was a share of something stricter, and the plan uses the numbers above. "About 40 a day" is not per gate (a busy gate has about 30 and a quiet one about 10) and not the fleet (about 77). Monday re-reads this over a longer window.
   - **Gate names are inconsistent in the events:** the `gate` field is `WB02 right` and `wb02-left` on the two WB02 gates while the camera ids are `WB2-RIGHT` and `wb2-left`. Stratifying by gate must use `device_id` (`gate-wb2-right`), not `gate`, or the same gate is split in two.
2. **Precision now.** A random sample of at least 200 champion-accepted passes, drawn in proportion to each gate's volume (seeded, `sort=random&seed=` in `edge_api._sorted`) and typed in blind mode. Because the draw is proportional, the pooled count is self-weighting. Report an exact Clopper-Pearson bound per gate and one for the pooled count. No weights and no bootstrap anywhere. Unit: each not-front is its own unit; plates that repeat are grouped and the bound is taken on group counts.
3. **Backend digits against the plate.** 100 backend-confirmed reads drawn at random from the silver pool, stratified by gate, typed blind. Pass if at least 97 of 100 agree on all digits (lower bound about 92%).
4. **Golden labels.** Re-check 3423 vs 3422 and 733 vs 713. Count the 21 golden plates with no letters typed. Count distinct typed plate numbers.
5. **Raw frames (new code, about 6 hours, after the pilot).** A job samples frames at random times from gate video, runs the champion, and queues detections and non-detections for people. The unit is one frame. This is exam version 2 and the source for `rear_side` boxes.
6. **Pool count.** Sunday 18:00 and again Monday morning, the number of checked champion-accepted non-fronts is read and the pilot date is set from it (section 4).

## 4. Data rules: exams, splits, tiers, bias

- **Units.** Detector exam: one image per pass, the frame the edge stored (best confidence times sharpness, else the largest vehicle: `passes.py:73,130`), because frames of one pass are correlated and McNemar needs independent items. A check shows the champion reproduces its own accepts on these stored images (at least 99%), because the gate decides over several frames. Audit and reader: one truck per day. Wrong reads of one plate on several days count separately (the conservative way), and the 629 must hold at least 400 distinct plates.
- **Tiers.** Gold: typed blind. Gold-assisted: a Gemini read a person confirmed, training only. Silver: backend-confirmed full-digit match, digits head only, never in an exam. Bronze: device file-name read, practice only.
- **Leak rule, from Monday.** An image is excluded from training and validation if it matches an exam image on the typed plate, or on the event id, or on the same gate within 10 minutes of `captured_at`. Imported images have no event id: their capture time is parsed from the file name, and an import within 10 minutes of an exam image on the same gate is excluded too. File-name times: edge-stored names are UTC (`image_uri_for`); the older device-saved imports (`images/sohar/`) are local time, as the owner confirmed on 11 Dec. The zone to use is the gate's own site setting on the hub (`Asia/Muscat`), not a fixed offset, and the window is 10 minutes. A function `leaks_exam()` does this, with a test for each case.
- **Auto-accepted images** stay out of validation until audited. **Hold out** one gate and a fresh week (the 7 days after the last training capture).
- **Detector exam composition.** 25 non-fronts and 160 near fronts, all drawn from champion-accepted passes (non-fronts from checked fronts-that-were-not, near fronts at random). At least 21 of the 25 must be champion false fronts or the result is "not decidable". Plus the **rejected set**: the UNUSABLE imports (rejected at import time by whichever detector ran then). A person confirms each one is not a front, and any that is a real front is dropped. The set holds at least 30 confirmed non-fronts. The champion is run on it first (items it accepts today are dropped, since they are not new). The candidate may newly accept at most 1, with the exact upper bound reported. With fewer than 30 the rule is reported as weak. The set never counts toward 21. The exam alone cannot show new false fronts (every non-front in it was accepted by the champion), so a candidate could pass by accepting fewer things. The recall bound and this rule are what stop that, and fleet release needs exam version 2.
- **Non-front pool.** The pool is the checked champion-accepted non-fronts only. Split by a seeded hash of the event id: 25 to the exam, the rest to training. `choose_exam` takes the 25 lowest hashes among non-fronts and the 160 lowest among checked near fronts. The exam is frozen as a stored list the first time the scorer runs. Items checked later go to training or to the next refresh (the burn rule), never into the exam silently. Imports go to the rejected set, not the pool. Training needs at least 50, so the pool floor is 75. **Counted Fri 11 Dec: 154 checked not-front events, all live (none are imports), all with a stored frame:** 94 from `wb1-right`, 26 `wb1-left`, 24 `wb2-left`, 10 `wb2-right`; the device had decided 102 no plate, 37 held and 15 read. The earlier "52" was an old count. So the floor of 75 is cleared today and 154 minus the exam's 25 leaves 129 for training. Two cautions: 94 of 154 come from one gate, and not-front events are the ones a person chose to check, so the pool is skewed to the cases the review queue showed first. It is not a random sample of the champion's false fronts, and that is why the exam's near fronts are drawn at random. `not_front_kind` is empty on all 154 (the form that asks it is newer than these checks), so rear versus side is unknown. If the pool were under 75 by Sunday 18:00 the retrain would be skipped. A pool of 60 to 74: no retrain, the champion is still scored on the exam, and checking continues until 75. The pool grows from daily checks and from raw frames.
- **Median seed.** The 3 seeds are ordered by false-front count on the exam. The middle one is the candidate; ties go to the lower near-front loss. The best seed is never used.
- **Exam burn rule.** Each candidate counts as one look (its 3 seeds are one look). After 5 looks, a third of the exam is replaced from newly checked non-fronts that were not used in training.
- **Selection bias.** Hard-case checks go to training, not to rates. Rates come from random samples, per gate and per source. The exam non-fronts are never used for rates. Each stratum gets its own exact bound. Any figure weighted back to the real mix is a labelled point estimate with no bound, and nothing is claimed from it.
- **Plate exam (week 2):** at least 400 blind-typed plates with distinct numbers, the 150 golden plates re-typed blind, a held and unreadable group of at least 60 passes (two typists agree it is unreadable, correct means held, scored with a `held` field), and a blind-typed letter slice of 100 plates. The held group is gated paired against the champion: the candidate's net extra wrong accepts (its wrong accepts minus the champion's, on the same passes) at most 2. It can bound wrong accepts at about 4.9% at best, so it cannot show 0.1%, and the report says so.
- **Reader exam strata.** A **risky stratum**: accepted reads within 0.1 of the accept threshold, or accepted and blurry (below the median sharpness), from edge events with frames since 9 Dec and a typed truth. It is enriched until it holds at least 15 champion wrong accepts. On Sunday the supply is counted; if 15 do not exist the reader gate is "not decidable". A **random stratum**: the audit's accepted, blind-typed trucks (at least 400), at the real mix. The gating paired test runs on the risky stratum, unweighted. On the random stratum the candidate's accepted-and-wrong count has an exact 95% upper bound of at most 3% (6 wrong of 400 pass, 7 fail; a sanity guard, not the claim) and is at most the champion's plus 2. The reader gate therefore waits for the audit to reach 400 accepted trucks. Coverage and harm weighted back to the real mix are reported, not gated.

## 5. Sample sizes and gates (arithmetic re-derived)

| Claim | Needs |
| --- | --- |
| At least 99% right, 95% sure | One pre-declared test: 629 audited truck-days with at most 2 wrong (0.99^629 allows 2). Running counts are shown, labelled "not a claim". A third wrong read ends the test. A new test starts only on a changed, frozen system with the change recorded and on fresh reads. The page shows "test 2 (test 1 failed with 3 wrong)". Failed data is never reused |
| Power of the 629 test | At a true 99.8% it passes about 87% of the time. At 99.5% only about 39%. The report says so |
| What resets the count | A reader version, accept threshold or settings version change starts a new test. During a camera test, the test gate's reads are excluded from the 629 and counted on their own. Audit rows carry reader version, threshold and settings version |
| Days to 629 truck-days at 100% audit | 4 a day: 158 days. 10 a day: 63. 24 a day: 27. 40 a day: 16. S0.1 picks the row. Over 60 days the plan says the claim is far off |
| Hand-over at most 0.1% | 2,995 audited truck-days with 0 hand-overs (0.999^2995 = 0.05). At 24 a day that is 125 days. Direct count only |
| Detector rule | On the exam: exact one-sided McNemar p < 0.05, and fixes at least a third of the champion's false fronts. 7 fixed and 1 broken gives p = 0.035. 6 and 1 fails (0.0625). 5 and 0 passes the p rule (0.031), 4 and 0 fails, so the third-of-errors rule binds |
| Reader random guard | At least 400 accepted, blind-typed trucks. Exact 95% upper bound on wrong at most 3%: 6 wrong of 400 pass (2.9%), 7 fail. A reader truly at 1% wrong passes about 89% of the time; one at 2% about 31%. A sanity guard, not the claim |
| Rejected-set rule | At least 30 confirmed non-fronts, champion run first. At most 1 newly accepted, exact bound reported. Under 30 it is reported as weak |
| Detector power | At least 21 champion false fronts in the exam (a third is 7 at 21 and 9 at 25: the bar is a third of the false fronts actually present, rounded up). Fewer is "not decidable". 21 is a rule, not a derived floor |
| Near-front recall bound | Champion-accepted near fronts cannot be gained, so the bound is the exact one-sided 95% upper bound on lost/N (Clopper-Pearson). It must be at most 3%. With N = 160: 0 lost gives about 1.9%, 1 lost about 3.0% (passes), 2 lost about 3.9% (fails). A candidate that truly loses 1% passes about 52% of the time, one that loses 0.5% about 81%. A pass is not proof of no loss: the pilot approval says so and every canary send is reviewed. Fleet release needs exam version 2 |
| Limit on the pilot approval | The exam shows fixes, and through the rejected set some new false fronts, but only from frames that exist. Fleet release needs exam version 2 from raw frames |
| Reader gate power | The paired exact test needs at least 5 fixes with 0 broken, so at least 15 baseline wrong accepts in the risky stratum. Fewer is "not decidable" |

**Audit.** Every accepted read is audited until the single 629 test is done. Repeat trucks are shown once per day. A 10% subsample is double-typed and disagreements are listed. An accepted read the checker calls unreadable counts as wrong. After the test the audit drops to 10%. Reported as: "N of 629 trucks checked (one per truck per day), k wrong, 95% sure at least X% right, claim possible between <date> and <date>". The page also shows "this test has N days left at today's pace". Camera settings change only on the camera-test gate or at planned times, so the count is not restarted by accident.

**Detector gate.** Candidate and champion scored on the same exam images. Reported at the gate's own threshold, plus the false-front count remaining with its upper bound. A threshold sweep is for reading only and is cut from the first scorer. `passed` is one rule written in the scorer: p < 0.05, fixes at least a third of the champion's false fronts, at least 21 false fronts present, and the recall upper bound at most 3% with N at least 160. The rejected-set rule and the champion self-reproduction check (section 4) must also pass. Jetson latency (benchmark script, the same Jetson for champion and candidate) must be at most 1.25 times the champion's: that is a release checklist item, not part of `passed`. For fleet release (not the pilot) exam version 2 needs at least 60 champion false fronts, and the exact one-sided 95% upper bound on the share the candidate still accepts must be at most 25% (about 8 of 60 pass, 9 fail), so a candidate that fixes only a third cannot go fleet-wide. A pass makes a candidate eligible for a pilot. A person presses release. There is no separate overfit check: the exam is the check, and the 10-image held-out set is dropped.

**Reader gate (after the pilot).** Per truck-day, three outcomes: accepted and right, accepted and wrong, held. Paired exact test on accepted-and-wrong in the risky stratum, plus the random-stratum rule in section 4 and coverage: accepted-and-right coverage at most 3 points lower, shown with its interval. Net fixes at least a third of baseline wrong accepts. Digits exact at most 3 points worse. Letters: exact lower bound at least 80% on plates with letters, else letters are held for a person. Buckets are descriptive. `decide_ocr` changes to match and `split_plate` is fixed.

## 6. Front detector work (U1), with the files

1. **Form and image fields (8 hours).** Built: front, near enough, what it is. To do: bulk "Not a front" asks the kind, plate box focused after Y and C, one key and Enter for a far front (no box, no "can't read"), key hints. Add the `ImageRecord` fields from section 1, raise `PLATE_PATTERN` to 7. A backfill copies the values for already-reviewed images from the event review. A test that old records load. Regenerate types.
   - If the person says "far" but the box is at least 3%: the rule kept a far front, which is a false front on the exam. If that is over 10% of checked images, a higher `MIN_FRONT_AREA` is tested on the exam with the scorer.
   - If the person says "near" but the box is under 3%: the rule dropped a near front. If that is over 10%, a lower value is tested the same way.
2. **Exam field (9 hours).** `exam` on `ImageRecord`, `choose_exam`, a toggle endpoint mirrored in review and undo like `golden`. Exclusion in `assign_splits`, `assign_ocr_splits`, `verified_samples` and `weak_samples`, plus `leaks_exam()`, each with a test. Regression test first. The exam toggle screen is built after the pilot.
3. **Hard negatives.** Sources: `not_front_kind` answers, the small-vehicle flag, frames disagree, a front found but backend not found (weak, since an unregistered truck is common), disagreement between the champion and a candidate seed (once one exists). The target is what exists, shown daily as "found / goal" and "pool N of 75" in a Hard cases filter with reason chips (2 hours). A not-front has no boxes, so "drop negatives that hold a near front" means: drop any image whose review says near front is yes. Checkers stop when the goal is met.
4. **Scorer (19 hours).** `VEHICLE_CONF` and image size move to core with `accept_fronts` (a small refactor of `wiring.py:70` and the confidence call at `engine.py:172`). A pure function: a front counts if its score is at least the threshold and its box passes `keep_nearest_vehicle` and the area rule. Unit: one image per pass. A named exam loader reads the stored event image per pass, and the rejected set from the imports. A contract test checks the scorer and the edge use `accept_fronts`. A hand-built paired table checks the exact p-values and the recall bound. A plain command-line tool takes the threshold, image size and the exam name as flags. The result goes in `ModelRecord.front_exam`. No new job kind. No sweep. The champion self-reproduction check, the rejected-set rule and the exam freeze are part of the scorer (3 of its 19 hours). Latency is not part of `passed`. When the veto exists (section 7) the scorer applies it, with a threshold tuned on raw-frame data (section 7).
5. **Retrain (7 hours with seed and repeat).** `seed` added to `TrainJobParams`. `negative_repeat` writes copies of hard negatives, at most 5 repeats and about 10 to 15% of each epoch. 3 seeds in parallel on spot VMs, about 17 to 20 minutes each, under USD 1 per run. Waits if the pool is under 75. The export prints the training size and the share of negative copies (target 10 to 15% of each epoch, repeats adjusted to hit it). The pre-declared minimum effect is the gate's third-of-false-fronts rule. Expected effect, written before launch: removing 20 to 40% of false fronts (a guess from 50 negatives). A miss is a result, not an error, and the champion stays. The repeat cap of 5 wins over the 10 to 15% share (the share is lowered instead). Launch is Wed 16 after `seed` is built, scored Thu 17. The spot launch is rehearsed first.
6. **Pilot path and restore (3 hours).** A candidate whose `front_exam` says "passed" may ride in a release to a pinned gate without becoming champion (`_champion` changes, with a test). A `restore champion` route and test, needed only after a promotion.
7. **Edge check (2 hours plus 4 for the Jetson load and benchmark script).** Run the exam through the released edge version's detector on a dev machine. Pass: edge decisions match the hub scorer on at least 99% of images, with mismatches listed by cause (preprocessing, NMS, threshold). One real load of the median-seed candidate on a Jetson on Thu 17 or Fri 18, measured by a benchmark script, on the same Jetson for the champion and the candidate (a manual load sends no events, so `_by_release` cannot give the latency). The Wed replay runs the champion, since no candidate exists until Thu. Device access and the candidate's readiness are confirmed first.
8. **Plate finder (U2).** Unchanged until U1 ships. Not-fronts are skipped for the plate task in the export.

## 7. After the pilot: the veto and the motion rule

- **Edge 1.6.0 (about 6 hours).** The plate detector runs only after a front is kept, with the test. It logs front box area per frame and allows 1 to 7 digits in `FrameRead` and `EventIn` (event model, hub, then edge). Release order: push the hub, wait for the deploy, tag `edge-v1.6.0`, one-gate canary on a gate that is not the detector pilot gate. It does not carry the `digit_net` move: that ships with the reader in edge 1.7.0, after a `plate_digits` Jetson load and the parity test, so a failed parity test cannot delay the rear fix.
- **`rear_side` class (about 16 hours).** Box drawing starts only after the frame sampler exists (the 154 known not-fronts are also the negative pool and cannot supply 300 boxes; many are side or other views, not rears). Code: `HUB_CLASSES` (`tasks.py:9`), `_labels_for_task` and `_write_yaml_files` (`dataset.py`), `handlers.py:245`, the one-front-box review rule (`edge_api.py:792`), `wiring._detector`, and the veto. **The veto decides**, not NMS: any `rear_side` box above its threshold that overlaps a front box with IoU of at least 0.5 rejects the pass, whatever the scores. The threshold is tuned on raw-frame data from the sampler and only approved on the exam, so the approving exam does not also tune it. NMS stays within each class. Tests: a vetoed pass never calls the reader or the backend, and a rear from a different vehicle (IoU under 0.5) does not veto a real front.
- **Motion rule.** After about 2 weeks of box logging, replay offline. It holds about 15 false fronts, so it can **reject** the rule but never approve it. Approval needs raw-frame replay with at least 60 false fronts. Bars written first: at least a third of false fronts removed, near-front loss at most 3% bound. Parked until the data exists.

## 8. Reader work (after the pilot)

| Step | Plan |
| --- | --- |
| Reproduce the 80% | Read `digit_net.py`. Move it into `apps/ml` with the edits in section 1, run the parity test. Turn `experiments/ocr_finetune` into a hub job (laptop paths and vendor imports removed). About 15 hours. Baseline 71%. The move ships in edge 1.7.0 |
| Architecture | One shared backbone starting from the `plate_digits` weights, a CTC head for 3 to 7 digits, two fixed letter slots with a blank class, a masked loss for digits-only labels. Bars: digits exact no worse than 3 points below the champion, letters per section 5. A test that masked-loss training leaves digits-only batches unchanged. The letter head trains only for letters with at least 10 examples each |
| Letter grammar | The official issued-series list does not exist (owner answer (f)), so pairs seen in typed plates flag only and never veto. One rule: at least 5 net fixes with 0 broken on the exam |
| Arabic check | A separate small model and a Latin-to-Arabic letter table. The table does not exist (owner answer (f)), so the team builds it from typed plates first; until then this check is not built. The exam must hold at least 40 wrong letter reads, else "not decidable". Bar: exact lower bound of the catch rate at least 50%, and exact upper bound of false holds at most 5% |
| Letter volume | Gemini proposes, a person confirms, ordered by pairs the data lacks. A blind-typed slice of 100 plates measures agreement and checks letter order. Bars: exact lower bound of agreement at least 80%, and letter order agreement at least 95%. Below that Gemini is not used for labels |
| Silver | Only if section 3.3 passes. Digits head only, weight 0.5, capped per plate and per day, balanced by gate and blur, full matches only. The crop uses the plate-finder box (nobody typed these plates). Kept only if, on at least 100 blurry exam plates, with silver gives at least 5 net fixes and 0 broken against without, and overall digits exact is not more than 1 point lower than without (same plates, interval reported) |
| Weak tier | Renamed "device digits" (the record stores no confidence). Fixes: 3 to 7 digits, no photo in two tiers, exam plates excluded, per-plate cap, validation digits excluded, auto-accepted excluded. A test for each |
| Blur and night | Measure real sharpness and contrast per gate and hour first. Realism test: the read rate on synthetically blurred plates must be within 5 points (point estimates) of the read rate on real plates of the same blur bucket, with exact intervals shown. At 100 real plates per bucket the intervals are about 10 points wide, so a pass there is called "consistent, not shown"; 400 per bucket narrows them to about 5 points. The exam over-samples blurry and night plates. With fewer plates, an interval criterion is used and called weak. Deblurred pictures are never labels |
| Frame fusion | String-level, weighted by sharpness and confidence. Replayed on at least 150 typed passes with a readable truth, drawn from the plate exam's risky stratum (week 2). Sunday: count passes with frames and a typed truth; under 150 by week 2 means fusion is "not decidable". The coverage gain (held reads turned accepted and right) is counted on held passes separately. Bar: at least 5 net fixes with 0 broken against a plain vote |
| Shipping | A digits-only reader keeps the `plate_digits` path. A `plate_digits` Jetson load comes before the 1.7.0 tag. A two-head reader, grammar, Arabic check and fusion need edge reader work (12 to 16 hours), week 2 or later |

## 9. Picture quality (S4)

- First count night passes per gate from S0.1. Alternate settings in night-only hour blocks on one gate, block order randomised, never the canary gate in the same week. Alternate automatically on the camera schedule where the feature allows, otherwise by hand by the owner's team. Whether the schedule can alternate is tested on one real camera on Mon 14 with the probe, before the test is planned. At least 6 blocks per arm and at least 60 passes per arm. A model-free plate sharpness metric on a fixed plate crop. Test at block level (Mann-Whitney on block medians) at alpha 0.05, median at least 20% higher. The length is published up front from the measured night rate. The read-share margin is dropped. Early stop: if holds rise by more than 10 points in an arm, switch back.
- Camera page: a per-version card (reads, unreadable, held, stop line) and a "go back to version N" button that states how long it takes. About 4 hours, built before the test starts.

## 10. Release safety and the people who watch it

- **Gates page (5 hours, with the capture-count query):** last event, events since release and `mean_vehicle_ms` per gate, with a red banner when quiet. Counted once, here.
- **Quiet trigger.** Set from each gate's measured hourly rate (S0.1): a gap longer than 4.6 mean gaps in the daytime (06:00 to 18:00 site time), which false-fires about 1% per gap, never under 2 hours. At 10 a day that is about 5.5 hours, so silence is caught late; the owner can choose a 2-hour trigger and accept more false alarms. During the pilot the pilot gate uses the 2-hour floor, plus, only if Friday's check shows rejected passes reach the hub as captures, a second signal: no accepted read in the last N captures, with N from the gate's measured accept share p so that (1-p)^N is at most 0.1% (N = 60 at 11%; run continuously that false-alarms about once in 110 days at 90 captures a day). If rejected passes are not visible, a reject counter in the edge heartbeat (edge 1.6.0) is the signal, and until then only the 2-hour trigger runs. After 14 days of history, the longest daytime gap in those 14 days, same floor.
- **Rollback trigger, written before release and anchored to S0.2.** Let r be the champion's measured false-front rate. With the first 10 reviewed sends, the trigger is the smallest k with P(Binomial(10, r) at least k) at most 5%. At r = 15% that is 4 of 10 (3 of 10 would false-fire 18% of the time). The trigger catches a candidate about as bad as the champion or worse. A modestly worse one is the exam's job. The 200-pass estimate of r is uncertain, so its exact upper bound is written down beside it. After 20 reviewed sends the same rule runs on 20. Also the quiet trigger fires. Review of sends happens after they are sent, so a rear can already have reached the backend. The written release decision says so.
- **Who is told.** The engineer on release day is the named watcher. The checkers and gate-side people use the hub themselves (owner answer (c)), so there is no supervisor channel and no alert is sent to them. The Gates banner is on their screen. `tools/notify_human.py` reaches the owner for urgent items only. A one-line card for the gate while a gate is held: operators handle trucks by hand as they did before ANPR.
- **Pin (5 hours):** `EdgeDevice` field set through the API only. A release counts as pinned if any device's pin names it (`current_release` also needs to see devices). `_offer` and the heartbeat use the device. `_current_version` takes a device. The fleet release skips a pinned release. A withdrawn pin falls back to the fleet release. Types regenerated. Tests for each, including the fallback after withdraw.
- **Rollback:** withdraw, then the gate re-downloads. Stated time: one heartbeat plus the download. A drill runs on Fri 18 on the pilot gate with the next free release version number reserved (the engineer proposes a gate that is not the camera-test gate and the owner confirms it at the press).
- **Gate supervisor line (1 hour):** "rears a person marked not-a-front today: N". It says "rears the gate rejected are not counted, because no event is created" until the veto exists. A truck showing only its rear: the gate sends nothing and the truck waits for the operator.
- **Hold log (3 hours, before the pilot, Thu 17):** a one-tap "held by operator" on the Gates page, tapped by the supervisor. The page shows how many holds were tapped against trucks held. It is the only source for wrongly held trucks. Until it exists the line reads "no count yet".
- **Ultralytics AGPL:** the open sign-off in `overnight-status.md` must be answered before a new model ships.

## 11. Screens people need (in this order)

1. **Blind mode and an Audit filter (8 hours), first, done by Sat 12:00.** Blind mode hides the device read and the Gemini suggestion until after save, with a large plate and input. The Audit filter has the random picks already chosen, repeat trucks shown once, "3 of 3 done today", and a running "N of 629 trucks checked, k wrong, not a claim". A 20-plate dry run with the checker before the first real item: a second typist types the same 20, at least 18 must agree, and every difference between a dry-run answer and the reveal is reviewed together. No audit or exam typing on today's pre-filled form. The 100-plate backend check is blind.
2. Bulk kind, plate-box focus, one-key far front, key hints (3 hours, Sunday. Bulk kind, focus and the far-front key are never cut, key hints may be. The Saturday precision sample and backend check use blind mode only, so these serve the Sunday exam). A simple Exam filter on the Review list (1 hour, Sunday) gives the first exam a screen.
3. Hard cases filter with reason chips, "found / goal" "pool N of 75" and "N more needed today" (2 hours, Saturday; it shows the reasons that exist then: small vehicle, frames disagree, backend not found. The "what it is" chip fills after Sunday's bulk kind).
4. Exam queue with progress bar, named typists and the exam toggle screen (5 hours, Mon 21 to Wed 23, before the plate exam, counted in the after-pilot hours).
5. Camera version card and go-back (4 hours).
6. Scorecard and relabels (5 hours, Tue 22 to Wed 23, in the after-pilot hours; by Wed 23 Dec). Four lines (right when accepted N of 629 trucks with its bound, wrongly held, gates quiet, checks done today), this week against last, a false-fronts before-and-after line for the new detector, and one verdict. If the pilot is "not decidable" the line reads "not decidable: needs N more false fronts". The verdict rule is written in advance: "Trusted" only if the single 629 test is met, "Not yet" otherwise, with a date range. Overview relabels: "mAP50-95" becomes "box accuracy on tests" and "Confirmed by backend" becomes "Matched by backend (not accuracy)". Until the scorecard exists, a weekly note written by the engineer on Mondays.

## 12. People and hours

Engineering hours (to the pilot):

| Item | Hours | Block |
| --- | --- | --- |
| S0: random sort, volume query, exact-interval script | 4 | Fri |
| Blind mode and Audit filter | 8 | Fri to Sat noon |
| Form and image fields, event id, capture time, settings version, `PLATE_PATTERN`, backfill, types | 8 | Sat to Sun morning |
| Exam field, `choose_exam`, toggle API, 4 exclusions, `leaks_exam` | 9 | Sat to Sun |
| Bulk kind, focus, far-front key, hints | 3 | Sun |
| Hard cases filter | 2 | Sat |
| Exam filter on the Review list | 1 | Sun |
| Scorer, first half (constants to core, `accept_fronts`, pure function, tests) | 8 | 1 Sun, 7 Mon |
| **Fri to Sun** | **43** | room 36 (Fri 10, Sat 13, Sun 13), so 7 spill to Mon |
| Scorer, second half (CLI, exam loader, `front_exam`, contract test, rejected set, self-reproduction, freeze) | 11 | Mon to Wed |
| `seed`, `negative_repeat`, retrain launch and scoring | 7 | Tue to Wed (launch Wed, score Thu) |
| Pin | 5 | Wed |
| Edge replay on a dev machine (champion) | 2 | Wed |
| Pilot path and restore | 3 | Thu |
| Gates page, banner and capture query | 5 | Thu |
| Supervisor line | 1 | Thu |
| Hold log | 3 | Thu to Fri |
| Jetson load and benchmark script | 4 | Fri |
| Camera schedule probe | 1 | Mon |
| **Mon to Thu** | **42** | room 40, plus 7 spill is 49, so 9 spill to Fri |
| Canary and rollback drill | 3 | Fri 18 |
| **Total to the pilot** | **88** | Fri 18 holds 12 (10 room), so 2 spill to Mon 21. Room 76 to Thu 17, 86 to Fri 18, 96 to Mon 21 |
| After the pilot: raw-frame sampler 6, edge 1.6.0 6, `rear_side` 16, camera card 4, reader job with `digit_net` move 15, exam queue 5, scorecard and relabels 5 | 57 | |

Hours exclude CI and deploy waits (about 3 minutes per push, longer for the edge image). The 2 hours that spill to Mon 21 and the press leave about 7 hours of buffer (7%). Fri 18 does not fit. If the weekend slips, the pilot moves to Tue 22 and the plan says so.

People (checking):

| Task | Count | Rate | Who |
| --- | --- | --- | --- |
| Precision sample | 200 passes | 100 a day | 2 people, 1 day |
| 100-plate backend check (blind) | 100 | 100 a day | 1 person, 1 day |
| First exam (what exists) | about 185 | 100 a day | 2 people, 1 day |
| Box drawing for `rear_side` | about 300 | 60 a day | 1 person, after the sampler |
| Daily read audit | S0.1 sets it | | the owner's team each day |
| Canary sends | 10 to 20 a day | | the owner's team each day |
| Plate exam | 610 plates | 60 a day per person | 2 people, 5 days, week 2 |
| Letter slice (blind) | 100 plates | 60 a day | 1 person, 2 days, week 2 |
| Rejected-set confirmation | 30 or more imports | 100 a day | 1 person, half a day |
| Camera settings by hand (if the schedule cannot alternate) | per block | | the owner's team |

The weekend needs about 3 checkers, starting Saturday afternoon once blind mode and the dry run are done (about 5 person-days for the first three tasks). With 2 the exam is partial and the result is "not decidable", which the plan allows. The owner names the checkers.

## 12b. Build status (Fri 11 Dec, evening)

Built, tested and pushed: random sort with seed, exact intervals, volume reader; audit view with blind typing; 1 to 7 digit plates on the hub; image fields and their backfill (526 images); the `exam` field with its exclusion from all four training tiers and a leak guard in both exports; `choose_exam` and the exam endpoints; the plate data set leaves out not-front images (L52); the edge plate finder runs only after a front is kept, and each logged frame carries the front's area; `accept_front` and the front scorer (`front_exam.py` rule with the sign test, bounds and champion reproduction check; `front_scorer.py`; `tools/score_front.py` with the frozen exam list written on its first run); `seed` and `negative_repeat` on the training job; bulk not-front with rear, side or no vehicle; a "Why look" filter on the capture list; the tally shows the not-front pool against 75 and the exam size.

Also built (Fri evening): the pilot path. A release can name one gate (`pinned_to`); only that gate is offered it, the rest keep the fleet release, and the heartbeat and the Gates page's up-to-date flag follow each gate's own release. A pilot's front finder may be a candidate whose `front_exam.passed` is true (champion path unchanged for fleet releases). `tools/score_front.py --record` keeps the exam score on the candidate's model record. Withdrawing the pilot sends its gate back to the fleet release, so no separate restore route is needed until a promotion exists. `tools/edge_replay.py` replays the exam through the gate's own pipeline, lists every disagreement with the scorer (pass: 99% agree) and prints time per picture (run it on the Jetson with `--device cuda` for the latency check). None of it has run on real weights yet.

The check form already had the far-front key (F) and key hints on its buttons; it now moves to the plate field after the two answers when nothing is typed (Y, C, digits, Enter).

The capture list has an Exam filter (`exam=1`), which lists the captures whose training image is in the exam.

Raw-frame sampler (built, Fri 11 Dec; use `--near-events` to take moments around the gate's own passes, because random moments are an empty gate, L54): `tools/sample_frames.py --device gate-wb2-left --camera wb2-left --start <UTC> --end <UTC> --count 100` takes pictures at random moments of a camera's recorded video (ffmpeg over HTTPS, one picture each, reading only the bytes around the moment), saves them in the hub's own bucket under `images/edge/raw/<gate>/<date>/` (named in UTC, one group per frame, so the exam time rule covers them) and adds image records. Run again with the same seed and it adds nothing. The recordings bucket is only read. A live run of 3 moments added 2 real 2688x1520 pictures (1 moment had no video) in 65 seconds, mostly listing and reading file lengths. Next steps: run the champion over them (the existing pre-label job), people review them as one frame each, and the false fronts become the `rear_side` boxes and exam version 2.

Edge 1.6.0: code and version are on `main` and the hub is deployed. The tag `edge-v1.6.0` is pushed but its image build was refused by GitHub: "recent account payments have failed or your spending limit needs to be increased" (Billing & plans). Main-branch builds ran fine before it. Nothing reaches a gate without the owner's press anyway.

`rear_side` class and veto, code side built (Fri 11 Dec, not yet in a released gate): `HUB_CLASSES` is now plate, truck_front, rear_side (appended, old ids unchanged). The front task trains both classes (`Task.also`, `Task.model_classes`; dataset labels and yaml, job names, scorer and replay use them; a model with fewer classes, like today's champion, is scored on the classes it has and the promotion gate says they differ). The veto is inside `front_rules.accept_front`, so the gate, the scorer and the replay share it: a rear box (score at least the threshold) that overlaps the kept front with IoU of 0.5 or more returns no front, so the plate finder, reader and backend never run; a rear beside the front does not veto. A person's boxes follow the same rule (422 when a rear box lies on the front). An image with only rear boxes can be accepted on the Review page: it is saved as a not-front (`background`), needs no plate, and trains the front finder. Veto threshold is the same as the front threshold for now; tuning it on raw frames comes with the labels. Still needed before it does anything: about 300 `rear_side` boxes drawn on sampled frames, a retrain, exam v2, edge 1.7.0. Today's champion never emits the class, so no gate behaves differently.

Not built yet: the "found / goal" display for the exam. The exam is half chosen: on Fri 11 Dec the 25 non-fronts were set aside (`POST /api/exam/sample` with `fronts=0`: 10 `wb1-right`, 7 `wb2-left`, 6 `wb1-left`, 2 `wb2-right`). The 160 near fronts cannot be chosen yet, because `near_enough` is empty on all 204 checked fronts (the question is newer than those checks). A "Close enough?" filter on the capture list (`near=unanswered`, with the Checked view) lists them so people can answer; new checks already ask it. The 25 are not yet typed blind and the list freezes at the first scorer run.

## 13. Schedule

| When | Work |
| --- | --- |
| Fri 11 | S0 sort, volume query, interval script. Blind mode started. Owner answers all in. Pool counted (154). Import file-name time zone: answered, local (gate's site setting) |
| Sat 12 | Blind mode done by noon (if not, everything slips). 13:00 dry run. Precision sample and 100-plate check start. Image fields. Exam field. Hard cases filter |
| Sun 13 | Exam field done. Scorer first half started (1 hour). First exam typed. Bulk kind, hints and the Exam filter. **13:00 check** (section 0). Pool count at 18:00 |
| Mon 14 | **Measurement day.** Read S0.1 and S0.2. Pool count final. Spill work. Scorer second half. Probe on one camera whether the schedule can alternate settings |
| Tue 15 | Scorer second half. `seed` and `negative_repeat` built |
| Wed 16 | Launch 3 seeds if the pool is at least 75 and the exam is decidable. Pin. Edge replay. Pilot date confirmed |
| Thu 17 | Score the median seed. Pilot path, restore, Gates page, supervisor line, hold log |
| Fri 18 | Jetson benchmark. Rollback drill. Leftover build hours |
| Mon 21 | Planned and earliest pilot: a person presses release to one gate and writes the clean test. If not passed, the plan says what slipped |
| Week 2 | Raw-frame sampler, edge 1.6.0, `rear_side`, exam queue and scorecard (Mon 21 to Wed 23), plate exam, camera card and camera test, reader job |

If a step is not finished it moves later. It is not claimed.

## 14. Risks

- The exam and the training negatives come from one small pool. Mitigation: split by event-id hash, the leak rule with `leaks_exam()`, a fresh week, a pool floor of 75.
- A pilot judged on an exam that cannot see all harm. Mitigation: "not decidable" is valid, the rejected set adds some harm checks, a person reviews every canary send, exam version 2 before any fleet-wide step.
- The recall bound lets one lost near front through. Mitigation: canary reviews every send, written rollback trigger, restore champion.
- People tick through. Mitigation: blind typing, a dry run, a double-typed sample.
- Gemini errors become truth by habit. Mitigation: blind mode, and a Gemini-assisted label never enters an exam.
- New code (pilot path, restore, `_champion` change) breaks promotion. Mitigation: tests first, and the champion path stays unchanged for non-pilot releases.
- The `digit_net` move changes the production reader's import path. Mitigation: the parity test and a `plate_digits` Jetson load before the 1.7.0 tag.
- Camera changes are credited to the model. Mitigation: settings version on every image, a new audit test on a settings change, no camera test on the canary gate.
- The 629 audit test fails or takes months. Mitigation: stated power and days table, a failed test restarts on fresh data, and the scorecard says "Not yet" with a date range.
- Staffing: 2 checkers instead of 3 over the weekend. Mitigation: smaller exam, "not decidable".
- One engineer, no spare hours. Mitigation: a buffer of about 7 hours to Mon 21 and a written cut order.
- Spot GPU capacity (lesson L12). Mitigation: retry, and the schedule leaves Tuesday and Wednesday for a retrain.
