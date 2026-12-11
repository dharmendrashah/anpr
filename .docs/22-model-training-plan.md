# 22. Model training plan for every ANPR use case (revision 4)

Status: 11 Dec 2026. Revision 2 scored 5.0 out of 10 by six judges (detector trainer, OCR trainer, evaluation lead, code checker, delivery engineer, daily users). This revision applies the change each judge said would lift each low score. Nothing here is built yet except the check form (`ac760dd`, `ef0bb05`). Anything not finished is said so, not claimed.

Owner decisions (11 Dec):
1. Monday 14 Dec is a one-gate trial of the front detector only. The reader stays as it is.
2. Reader shipping keeps the `plate_digits` path the gates already load.
3. The team types the exam and audit plates by hand. False detections must be as low as possible.
4. A rear or side is labelled as the back of the vehicle and must never run plate reading or the backend.
5. Targets: accepted reads at least 99% right, wrong-vehicle hand-over at most 0.1%, always with bounds.
6. Partial backend matches (last 3, first 3) never count. Omani plates run 3 to 7 digits.

## 1. Facts that shape the plan (checked in the code)

| Fact | Consequence |
| --- | --- |
| The edge keeps a front only if its box is at least 3% of the frame (`MIN_FRONT_AREA`). 8% only raises a review flag | "Near" is judged by a person, not by box area, so labels do not move with the model |
| Plate detection runs on every frame, before the front check (`pipeline.py`). A rear stays out of reading and the backend only because no event is sent | Fix first: run the plate detector only after a front is kept, with a test that a pass with no front never calls the reader or the backend. Until then the Monday release note says the protection is "silence" |
| `choose_golden` skips background images, so the exam cannot see a false front | A new exam with rears, sides and far fronts |
| Events and images exist only where the champion called a front | Precision is measurable now. Recall on rejected rears needs raw gate frames |
| `assign_splits` lets auto-accepted images into train and validation. `group_key` is device, date and plate token | Split by vehicle and keep auto-accepted images out of validation (section 4) |
| `decide` promotes on mAP of fronts only, and a release accepts only a champion | A background-only retrain cannot ship today. A scorer and a pilot release path are needed |
| The hub trains `plate_ocr`, a joint digits-and-letters CRNN. It read 0 of 37 plates from scratch. The 80% `plate_digits` came from the laptop script `experiments/ocr_finetune`. The champion baseline is 71% | The reader stays unchanged Monday. After Monday it becomes a repeatable hub job |
| `FrameRead` logs no box area | The motion rule has no data to replay. Logging it is a small edge change (section 7) |
| The release pin needs `_offer` to use the device, `_current_version` to take a device, and the fleet "current release" to skip a pinned release | About 4 hours, not a one-line field |
| Not-fronts have empty annotations and train the plate finder as "no plate" even when a plate is visible | Skip not-fronts for the plate task in the export |
| The edge runs Ultralytics `.pt`, not TensorRT. Rollback is a withdraw and the gate re-downloads | A canary gate and a "go back" step with a stated time |

## 2. Use cases and what each is judged on

| # | Use case | Judged on |
| --- | --- | --- |
| U1 | Front of the nearest vehicle, near enough | False fronts per pass at the gate's own threshold, near-front recall, both with exact bounds |
| U2 | Plate position | Unchanged until U1 ships |
| U3 | Plate text | Error among accepted reads at a fixed threshold, digits and letters separately, on blind-typed plates |
| U4 | Accept or hold | Accepted accuracy with a lower bound, coverage, wrongly held trucks, hand-over events with an upper bound |
| U5 | Backend confirms | A pipeline signal only. Never reported as accuracy |

## 3. Measuring first (S0)

1. **Precision now.** From champion-accepted passes, draw a random sample (seeded `sort=random` in the capture query) of at least 200, spread over the four gates. A person answers the five-question form. Report false fronts per gate and in total as k/n with a Wilson interval. The unit is a pass.
2. **Recall on rejected rears.** Needs raw frames. A job samples frames from gate video (`video_api.py`, about 6 hours) at random times, runs the champion, and queues those with no front and those with a front. People label them. This is the only way to see rears the champion rejects and a candidate newly accepts.
3. **Backend digits against the plate.** A person compares 100 backend-confirmed reads with the plate. Pass if at least 97 of 100 agree on all digits. Below that, silver (section 5) is not used.
4. **Golden labels.** Re-check 3423 vs 3422 and 733 vs 713. Count the 21 golden plates with no letters typed.

## 4. Data rules: exams, splits, tiers, bias

- **Tiers.** Gold: typed blind. Gold-assisted: a Gemini read a person confirmed, training only. Silver: backend-confirmed digits, digits head only, never in an exam. Bronze: device file-name read, practice only.
- **Split by vehicle.** One vehicle id per item: the typed plate where there is one, else the backend id, else gate plus a 10-minute window. Repeat trucks are linked across days by the typed plate for every item, not only backend-confirmed ones. Exam vehicles are reserved at selection time, before any mining reaches training. Auto-accepted images stay out of validation until audited. Hold out one gate and one fresh week.
- **Settings version** is recorded on every item. No model change and camera change on the same gate in the same week.
- **Exam burn rule.** An exam is burned after 3 promotion decisions. A third is refreshed each time.
- **Selection bias.** Hard-case checks go to training, not to the rates. Rates come from the random audit and from stratified random samples, weighted by sampling probability, and always reported per gate and per source (old `wb1-right` flow, live gates).
- **Front exam, first size by Monday:** 150 non-fronts and 300 near fronts. Non-fronts include at least 50 rears or sides, 50 far fronts, the rest no vehicle. Grown to 300 and 500 after Monday. "Near" is the person's answer. Drawn from raw frames and from different captures than the mined training negatives.
- **Plate exam:** at least 400 blind-typed plates with distinct plate numbers (the fleet repeats trucks, so count numbers, not photos), the current 150 golden plates re-typed blind because they were prefilled from device reads, plus a **held and unreadable stratum of at least 60 passes**. In that stratum "correct" means held, and wrong accepts are reported with a bound.

## 5. Sample sizes and gates (fixed arithmetic)

| Claim | Needs |
| --- | --- |
| At least 99% right | 298 audited accepted reads with 0 errors, 474 with 1, 629 with 2 |
| Hand-over at most 0.1% | 2,996 audited accepted reads with 0 events |
| False-front rate down by a third | With 40 baseline false fronts: 13 fixed. Exact one-sided paired test: 7 fixed and 1 broken passes (p = 0.035), 6 and 1 fails (p = 0.0625) |
| Near-front recall | Exact paired bound, margin 2 points, about 500 near fronts. With fewer, report the interval and a person decides |
| Reader gain | 400 plates show a 4 to 5 point change. The 1-point claim is dropped |

**Audit design.** At about 24 accepted reads a day, a 10% sample gives 2.4 a day and would need 125 days for 300 reads. So every accepted read is audited until 298 are done with at most 2 errors (about 13 days), then the sample drops to 10%. A subsample of 10% is double-typed and disagreements are listed. An accepted read the checker calls unreadable counts as an error. The 3,000-read claim takes about 125 days at 100%. Until then reports say "right N of N audited, at least X% sure, claim possible by <date>".

**0.1% reporting.** An upper bound on wrong accepts times an upper bound on the chance a wrong read lands on another registered vehicle, taken from confusions of neighbouring plates (3 and 8, 1 and 7), not random plates. Labelled as an estimate.

**Detector gate.** Candidate and champion scored on the same exam, per pass. Median of 3 seeds, never the best. Exact paired test for false fronts, exact paired bound for recall. Reported at the gate threshold and as false fronts at matched recall across a threshold sweep. Passing makes a candidate eligible for a pilot release. A person presses release.

**Reader gate (after Monday).** Error among accepted reads at a fixed threshold, paired test in code, net fixes at least a third of baseline errors, digits and letters each no worse than minus 3 points. Buckets (blur, Day or Night, gate) are descriptive. `decide_ocr` changes to match, and `split_plate` is fixed so two different garbage reads are not both counted right.

## 6. Front detector work (U1)

1. **Form (built).** Front yes or no, near enough, what it is (rear, side, no vehicle). Still to do: bulk "Not a front" asks what it is, plate box focused after Y and C, key hints on screen. Copy `near_enough` and `not_front_kind` to the image record and regenerate the types, with a test that old records still load.
2. **Exam field (3 hours).** `exam` on `ImageRecord`, excluded in `assign_splits` and so in `ocr_dataset`. Mirror the `golden` code path in review and undo. Regression test first.
3. **Hard-negative sources.** Not "backend said not found" alone: that mostly means an unregistered truck. Mine by: `not_front_kind` answers, raw-frame sweep, frames disagree, a plate box that sits outside or low in the front box, and disagreement between two models (champion against a candidate seed). Target yield: 100 rears or sides by Saturday evening, 300 after Monday. Counts shown daily.
4. **Scorer (about 10 hours).** A pure function in core: a front counts as accepted at the gate's threshold and `MIN_FRONT_AREA`, run through `keep_nearest_vehicle`. A unit test on a known paired table. A plain command-line tool, result stored on the model record, no new job kind. A pass counts as accepted if the pass would have been sent.
5. **Retrain.** `train_handler` with new options: `seed`, and `negative_repeat` that repeats hard negatives up to 5 times and about 10 to 15% of each epoch, dropping any negative that also holds a near front. 3 seeds in parallel on spot VMs, about 17 to 20 minutes each, under USD 1 per run. Needs at least 100 checked not-fronts by Saturday evening. If fewer exist, the retrain waits until Sunday.
6. **Pilot release.** A candidate that passes the exam is released as a pilot to one gate without changing champion status. A "restore champion" action exists so a bad candidate never becomes the base of the next retrain.
7. **Edge check.** Replay the exam through the real edge code (`wiring._detector`, threshold, rules) on a Jetson, and show `mean_vehicle_ms` by release on the Gates page.
8. **Plate finder (U2).** Unchanged until U1 ships. After that, add live checked plate boxes and a small exam of its own.

## 7. After Monday: the veto and the motion rule

- **`rear_side` class (target Wed 16 to Fri 18 Dec, 14 hours).** People draw about 300 rear and side boxes starting Saturday, from the same raw frames, using the existing box editor with a rear class. Then: class maps in `dataset.py`, `evaluate_model`, `wiring._detector`, class-agnostic NMS, and a rule that a `rear_side` box overlapping a front with a higher score rejects the pass. A test confirms a vetoed pass never calls the reader or the backend. Compared with background-only on the exam. This is the step that enforces owner decision 4 properly.
- **Motion rule.** Release 1.6.0 logs the front box area per frame (`FrameRead`, `EventIn`, event model first, then the hub, then the edge). After about 2 weeks and at least 150 checked passes, replay offline: accept only if most frames agree and the box grows. A stopped truck falls back to the existing rule. Built only if the replay shows it cuts false fronts without cutting near fronts.

## 8. Reader work (after Monday, parallel to section 7)

| Step | Plan |
| --- | --- |
| Reproduce the 80% | Turn `experiments/ocr_finetune` into a hub job so it is repeatable. Baseline 71% |
| Architecture | One shared backbone, a CTC head for the 3 to 7 digits, a small head for 1 to 2 letters. Show digits do not regress |
| Letter grammar | Pairs from the official issued-series list, not only the typed plates, and single letters allowed. Tested on the current top 3: fixes against new errors |
| Arabic check | A separate small model, not a shared backbone. Report false holds as well as errors caught |
| Letter volume | Gemini proposes, a person confirms, ordered by pairs the data lacks. A blind-typed 10% slice measures agreement and checks letter order. A synthetic-only ablation for rare pairs, never in an exam |
| Silver | Only if the 100-plate check passes. Digits head only, weighted below gold, capped per plate and per day, balanced by gate and blur, full matches only, human plate box. A run without silver is compared with one with it on unseen plate numbers |
| Weak tier (code fixes) | 3 to 7 digits, no photo in two tiers, exam plates excluded, per-plate cap, validation digits excluded, auto-accepted images excluded |
| Blur and night | Measure real sharpness and contrast per gate and hour, draw augmentation from them. Pass test: accuracy on synthetic blur within 5 points of real blur at equal sharpness, in each sharpness bucket. Deblurred pictures are never labels |
| Frame fusion | String-level, weighted by sharpness and confidence. Replay on at least 150 typed passes against a plain vote |
| Shipping | A digits-only reader keeps the `plate_digits` path. A two-head reader, grammar, Arabic check and fusion need the edge reader work (12 to 16 hours, never run on a Jetson), scheduled week 2 |

## 9. Picture quality (S4)

- Alternate settings by day on the same gate (version A one day, version B the next), at least 60 passes per arm per gate, with a model-free plate sharpness metric. Pass: median sharpness at least 20% higher and read share not lower. Weather and traffic are noted.
- The camera page gets a per-version card (reads, unreadable, held) and a "go back to version N" button.
- IR lamp and defog write support follows in a later release, once the numbers are decoded.

## 10. Release safety and the people who watch it

- **Before the release, not after:** the Gates page shows last event and events since release per gate, with a red banner when a gate goes quiet. A written rollback trigger: no events for 3 daytime hours, or more than 20% of the canary gate's sends marked not-front by a person.
- **The canary gate** sends 10 to 20 passes a day: enough to show silence or a gross fault, not a rate. Every send from it is reviewed by a person for the trial.
- **Pin to one gate:** `EdgeDevice` field, `_offer` and the heartbeat use the device, other gates skip a pinned release, types regenerated. A pinned draft or pilot can hold a candidate.
- **Rollback:** withdraw, then the gate re-downloads. Stated time: one heartbeat plus the download. A restore-champion action keeps the registry clean.
- **Release note says:** until section 6.1 (plate detector after the front check) and section 7 are done, a rear is kept out by detector silence only.
- **Gate supervisor line:** "rears ignored today: N, no action needed", and one sentence on what the gate does with a truck that shows only its rear. A target for wrongly held trucks sits next to the hand-over target.
- **Push alerts:** deferred. A person watches Monday.
- **Ultralytics AGPL:** the open sign-off in `overnight-status.md` must be answered before a new model ships.

## 11. Screens people need (in order)

1. Blind mode for exam and audit items: the device read and the Gemini suggestion hidden until after save, a large plate and a big input.
2. Queues: Audit (random picks already chosen, "3 of 3 done today"), Hard cases (with the reason and a count), Exam (batches of about 60, progress bar, checked-twice sample).
3. Bulk "Not a front" asks the kind. Plate box focused after Y and C.
4. Gates page: last event, events since release, banner.
5. Camera page version card and go-back button.
6. Scorecard, four lines: right when accepted (N of N, bound), wrongly held, gates quiet, checks done today. "Not enough data yet, expect it by <date>". Until it exists, a hand-written weekly note. Built in week 2.

## 12. People and hours

- **Typing load.** Blind typing is about 100 to 200 a day per person. Monday's exam (150 non-fronts, 300 near fronts) plus the 200-pass precision sample is about 650 checks: two people, about 3 days. Batches of about 60 a day each, shared, with a checked-twice sample. If not done by Monday the gate runs on what is checked and says how many.
- **Engineering hours.** S0 script 3, `negative_repeat` and `seed` 3, category copy 2, exam field 3, scorer 10 to 12, retrain 4, pin 4, rollback and restore 2, Gates page 2, edge check 2, canary 3: about 33. Screens (blind mode, queues, bulk kind): about 12. Total about 45. Not 25.

## 13. Schedule

| When | Work | Person-hours of checking |
| --- | --- | --- |
| Fri 11 | Category copy, exam field and split exclusion, seeded random sort, bulk kind, form focus. Start the 200-pass precision sample and the 100-plate backend check | about 12 |
| Sat 12 | S0 precision script, `negative_repeat` and `seed`. If 100 checked not-fronts exist: 3 seeds on spot VMs in the evening. Scorer starts. Box drawing for `rear_side` starts | about 14 |
| Sun 13 | Scorer, pin, Gates page, blind mode and queues. Retrain on final data if Saturday waited. Score. Draft the pilot release | about 14 |
| Mon 14 | A person presses release to one gate. The written "clean" test: events by noon, not-front share of checked sends. Watch. Fleet-wide Tuesday only if clean | |
| Tue to Fri | Plate detector after front check, raw-frame job, `rear_side`, edge 1.6.0 logging, reader job reproduction, scorecard | |

If a step is not finished it moves later. It is not claimed.

## 14. Risks

- The exam and the training negatives share the same mining. Mitigation: reserved at selection, different captures, fresh week.
- People tick through. Mitigation: blind typing, a checked-twice sample, two answers before save.
- Gemini errors become truth by habit. Mitigation: blind mode, and a Gemini-assisted label never enters an exam.
- A promoted detector rejects real fronts. Mitigation: the recall bound, one-gate canary, a person reviews the canary's sends, written rollback trigger.
- Camera changes are credited to the model. Mitigation: settings version on every item.
- Spot GPU capacity (lesson L12). Mitigation: retry, and the schedule allows a Sunday retrain.
