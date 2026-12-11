# 22. Model training plan for every ANPR use case (revision 5)

Status: 11 Dec 2026. Revision 2 scored 5.0 out of 10 and revision 4 scored about 6.1 (six judges: detector trainer, OCR trainer, evaluation lead, code checker, delivery engineer, daily users). This revision fixes every error the second round found. Built so far: the check form only (`ac760dd`, `ef0bb05`). Anything not finished is said so, not claimed.

Owner decisions (11 Dec):
1. Monday 14 Dec is a one-gate trial of the front detector only. The reader stays as it is.
2. Reader shipping keeps the `plate_digits` path the gates already load.
3. The team types the exam and audit plates by hand. False detections must be as low as possible.
4. A rear or side is labelled as the back of the vehicle and must never run plate reading or the backend.
5. Targets: accepted reads at least 99% right, wrong-vehicle hand-over at most 0.1%, always with bounds.
6. Partial backend matches (last 3, first 3) never count. Omani plates run 3 to 7 digits.

## 0. What Monday can and cannot be (read this first)

- **Needed by Monday:** about 44 engineering hours, or 56 with the small screens (section 12). Fri to Sun has room for about 36. So Monday is at risk and the plan says so now.
- **Decision point, Sunday 13:00.** If the scorer, the pin and the pilot path are not tested by then, Monday is a measurement day (S0 numbers, exam started) and the pilot moves to Tue or Wed. A late pilot is better than an unscored one.
- **Acceptable outcome.** "No difference, stay on the current detector" is a valid result. The Monday exam holds only as many false fronts as exist today (section 5). If there are too few to decide, the result is "not decidable", not a pass.
- **Rule 4 is not met on Monday.** The plate detector runs before the front check (`pipeline.py:71`). Fixing it changes the edge, so it needs an edge release (1.6.0, with frame-box logging, Tue to Wed). Until then a rear is kept out by detector silence only, and the release note says so.

## 1. Facts that shape the plan (checked against the code)

| Fact | Consequence |
| --- | --- |
| Edge keeps a front only if its box is at least 3% of the frame (`front_rules.py:21`). 8% only raises a review flag (`edge.py:92,122`) | "Near" is a person's answer. The box-area ratio is stored beside it and disagreements are reported |
| Plate detection runs before the front check (`pipeline.py:71`) | Fix in edge 1.6.0 with a test that a pass with no front never calls the reader or the backend |
| `choose_golden` skips background images (`splits.py:67`), so golden cannot show a false front | A separate exam |
| Gate events exist only where the champion called a front. Imported device images with no front are stored as UNUSABLE (`prelabel.py:98`) | Precision is measurable now. Recall on rejected rears needs raw frames |
| `assign_splits` lets auto-accepted images into train and validation (`records.py:88`). `group_key` is device, date and plate token (`records.py:131`) | Section 4 |
| The reader data builders do not use `assign_splits`: `assign_ocr_splits` (`ocr.py:152`) splits on the typed plate; `verified_samples` checks only `golden` (`ocr_dataset.py:138`); `weak_samples` includes auto-accepted images (L112) | The exam exclusion must be added in all three, each with its own test |
| `decide` compares front mAP only (`gate.py:35`) and a release takes only a champion (`releases_api.py:172,178`). `registry.promote_if_better` retires the old champion (L154). There is no restore | New: scorer result on `ModelRecord` (new field, `models.py:18`), a pilot path, a restore action |
| `TrainParams.seed` exists (`engine.py:99`). `TrainJobParams` (`job_params.py:46`, `extra="forbid"`) lacks it. `export_dataset` cannot repeat images | Add `seed` to the job params. `negative_repeat` writes duplicate files |
| `FrameRead` logs no box area (`edge.py:159`). `EventIn` is `extra="forbid"` (`edge.py:332`) | Event model first, then hub, then edge 1.6.0 |
| `list_spec` (`capture_query.py:90`) has no sort. `video_api.py` only serves playback | Random sort and a frame sampler are new code |
| `ImageRecord` (`records.py:50`) has no settings version, `exam`, `near_enough` or `not_front_kind` | New fields, regenerated types, a test that old records load |
| `backend_digits` is limited to 3 to 6 digits (`records.py:79`, `ocr_dataset.py:118`) | Raise to 7 |
| The hub trains a joint digits-and-letters CRNN (`ocr.py:18`) that read 0 of 37 plates from scratch (doc 16). The 80% `plate_digits` came from the laptop script `experiments/ocr_finetune`, registered next to a 71% champion (`register_digit_readers.py:27`) | Reader unchanged Monday. Turning the script into a hub job is bigger than it looks (section 8) |
| `split_plate` returns empty for garbage, so two different garbage reads both score right (`ocr.py:56,118`) | Fix with a regression test |
| Release versions must rise (`releases_api.py:104`) | A pilot and a rollback each use a version number |
| The edge runs `.pt` files (`modelstore.py:64`). Rollback is a withdraw and the gate re-downloads | Stated time: one heartbeat plus the download |

## 2. Use cases and what each is judged on

| # | Use case | Judged on |
| --- | --- | --- |
| U1 | Front of the nearest vehicle, near enough | False fronts and near-front recall, per exam item, exact paired tests |
| U2 | Plate position | Unchanged until U1 ships |
| U3 | Plate text | Per pass: accepted and right, accepted and wrong, or held. Digits and letters separately. Blind-typed plates |
| U4 | Accept or hold | Accepted accuracy with an exact bound, coverage, wrongly held trucks, hand-over events with an exact bound |
| U5 | Backend confirms | A pipeline signal only. Never reported as accuracy |

## 3. Measuring first (S0)

Nothing is retrained before S0.1 is read (schedule gate).

1. **Volumes.** From Firestore: accepted passes per day per gate and for the fleet, and the share of captures accepted (doc 21 showed 44 of 387, about 11%). The audit dates below come from these numbers, not from an assumed 40 a day.
2. **Precision now.** A seeded random sample of at least 200 champion-accepted passes, spread over the four gates (new `sort=random&seed=` in `capture_query`). A person answers the form. Report false fronts per gate and in total as k/n with an exact (Clopper-Pearson) interval. A simple random sample uses the exact interval. Any stratified or weighted sample uses a bootstrap by vehicle.
3. **Backend digits against the plate.** 100 backend-confirmed reads drawn at random from the silver pool, stratified by gate. A person types the plate blind. Pass if at least 97 of 100 agree on all digits (the lower bound is then about 92%, so silver is trained at weight 0.5 to absorb the noise). Below 97, silver is not used.
4. **Golden labels.** Re-check 3423 vs 3422 and 733 vs 713. Count the 21 golden plates with no letters typed. Count distinct typed plate numbers across all items.
5. **Raw frames (new code, about 6 hours, after Monday's first exam).** A job samples frames at random times from gate video, runs the champion, and queues both detections and non-detections for people. The unit is one frame. This is the only way to see rears the champion rejects and a candidate newly accepts.

## 4. Data rules: exams, splits, tiers, bias

- **Unit.** The detector exam unit is one image: "would the gate send a front from this image". The reader and audit unit is one pass. Repeat passes by one truck are not independent, so intervals cluster by vehicle (bootstrap by vehicle).
- **Tiers.** Gold: typed blind. Gold-assisted: a Gemini read a person confirmed, training only. Silver: backend-confirmed full-digit match, digits head only, never in an exam. Bronze: device file-name read, practice only.
- **Vehicle id, first version (Monday).** Any image that shares a typed plate with an exam image is excluded from training. A test checks that no exam typed plate appears in train or validation. A full canonical vehicle map (typed plate, else backend id, else gate plus 10 minutes) is built after Monday.
- **Auto-accepted images** stay out of validation until audited. **Hold out** one gate and one fresh week (the week after the last training capture).
- **Settings version** is a new field on every image, so a model change and a camera change on the same gate in the same week are never mixed.
- **Exam burn rule (one rule).** Every candidate scored on an exam counts as one look. After 5 looks, a third of the exam is replaced.
- **Selection bias.** Hard-case checks go to training, not to the rates. Rates come from the random audit and random samples, reported per gate and per source (old `wb1-right` flow, live gates).
- **Front exam, Monday version.** Built from what exists: live captures people have checked, the 52 rears and sides, far fronts, no-vehicle frames. Its size is whatever exists, stated with n. "Near" is the person's answer. A second version from raw frames follows (section 3.5). The exam and the training negatives are different images, chosen at selection time before mining.
- **Plate exam (week 2):** at least 400 blind-typed plates with distinct plate numbers, the 150 golden plates re-typed blind (they were prefilled from device reads), and a held and unreadable group of at least 60 passes. In that group "correct" means held. Two typists agree an item is unreadable. Scored with a new `held` field in the scorer.

## 5. Sample sizes and gates (arithmetic re-derived)

| Claim | Needs |
| --- | --- |
| At least 99% right, 95% sure | 299 audited accepted reads with 0 wrong. 474 with 1, 629 with 2 (0.99^299 = 0.0495) |
| Hand-over at most 0.1% | 2,995 audited accepted reads with 0 events. One definition only: the direct count. The product of bounds is dropped |
| Days to 299 audited reads at 100% audit | 10 a day: 30 days. 24 a day: 13 days. 40 a day: 8 days. The S0.1 count picks the row |
| Detector, primary rule | On non-near-front items: exact one-sided McNemar p < 0.05 and fixes at least a third of the champion's false fronts. 7 fixed and 1 broken gives p = 0.035. 6 and 1 gives 0.0625 and fails |
| Detector power | A pass needs at least 21 champion false fronts in the exam (7 is a third of 21). With fewer the result is "not decidable" and the champion stays. A 150-item non-front exam holds that many only if the champion's false-front rate is at least 14%, which S0.2 measures first |
| Near-front recall floor | The upper bound on (near fronts lost minus gained) is at most 2% of near fronts, from an exact binomial on the discordant pairs. About 500 near fronts are needed. With 300 the bound is marginal (about plus or minus 2 points), so the pilot may go ahead only with every canary send reviewed and a person deciding in writing |
| Reader | 400 plates show a change of 4 to 5 points. A 1-point claim is dropped |

**Audit design.** Every accepted read is audited until 299 are done with 0 wrong. If a read is wrong, the target moves to 474, then 629. The stopping targets are fixed in advance. A 10% subsample is double-typed and disagreements are listed. An accepted read the checker calls unreadable counts as wrong. After the target is reached the audit drops to 10%. Results read: "right N of N audited, at least X% sure, 99% claim possible by <date>".

**0.1% reporting.** Direct count only, 2,995 audited reads with no hand-over, so the claim is held back until then and the report says the date.

**Detector gate.** Candidate and champion scored on the same exam items. Median of 3 seeds (the seed with the median false-front count), never the best. Reported at the gate's own threshold and as false fronts at matched recall over a threshold sweep. The sweep is for reading only. It never picks the threshold. A pass makes a candidate eligible for a pilot. A person presses release.

**Reader gate (after Monday).** Per pass, three outcomes: accepted and right, accepted and wrong, held. Paired exact test on accepted-and-wrong counts over all passes, plus a coverage bound (accepted-and-right coverage at most 3 points lower). Net fixes at least a third of baseline wrong accepts. Digits exact and letters exact each at most 3 points worse. Buckets (blur, Day or Night, gate) are descriptive. Clustered by plate number. `decide_ocr` changes to match and `split_plate` is fixed.

## 6. Front detector work (U1), with the files

1. **Form.** Built: front, near enough, what it is. To do (2 hours): bulk "Not a front" asks the kind. Focus the plate box after Y and C, key hints on screen. Add to `ImageRecord`: `near_enough`, `not_front_kind`, front-box area ratio, settings version. Test that old records load. Regenerate types.
2. **Exam field (5 hours).** `exam` on `ImageRecord`, `choose_exam`, a toggle endpoint, mirrored in review and undo like `golden`. Excluded in `assign_splits`, in `assign_ocr_splits`, in `verified_samples` and in `weak_samples`, each with its own test. Regression test first.
3. **Hard negatives.** Sources: `not_front_kind` answers, the small-vehicle flag and plate-box-low checks in `look_reasons`, frames disagree, a front found but backend not found (an unregistered truck is common, so this is a weak source), disagreement between the champion and a candidate seed. The Saturday target is whatever exists today (52 rears or sides plus what the sample adds), shown daily as "found / goal". A not-front has no boxes, so "drop negatives that hold a near front" means: drop any image whose review says near front is yes.
4. **Scorer (11 hours).** A pure function in core. Unit: one image. A front counts if its score is at least the gate threshold (read from `EdgeConfig`) and its box passes `MIN_FRONT_AREA` through `keep_nearest_vehicle`. A unit test on a hand-built paired table checks the exact p-values. A plain command-line tool. The result is stored in a new `ModelRecord.front_exam` field. No new job kind.
5. **Retrain (4 hours).** `seed` added to `TrainJobParams`. `negative_repeat` writes copies of hard negatives, at most 5 repeats and about 10 to 15% of each epoch. 3 seeds in parallel on spot VMs, about 17 to 20 minutes each, under USD 1 per run. An overfit check scores held-out negatives, not only the exam. If fewer than 50 checked negatives exist by Saturday evening, the retrain waits for Sunday morning.
6. **Pilot path and restore (3 hours).** A candidate whose `front_exam` result is "passed" may ride in a release to a pinned gate without becoming champion (`_champion` in `releases_api.py` changes, with a test). A `restore champion` action (route and test) brings back a retired champion.
7. **Edge check.** Use the canary gate's `mean_vehicle_ms` by release (new in `_by_release`) and the existing `warm_up`. A replay on a Jetson comes later, with a criterion: edge decisions match the hub scorer on at least 99% of the exam.
8. **Plate finder (U2).** Unchanged until U1 ships. Not-fronts are skipped for the plate task in the export (a plate visible on a rear must not train as "no plate").

## 7. After Monday: the veto and the motion rule

- **Edge 1.6.0 (Tue to Wed, about 6 hours).** The plate detector runs only after a front is kept, with a test that a pass with no front never calls the reader or the backend. It also logs front box area per frame (`FrameRead`, `EventIn`, hub, edge). Release order: push hub, wait for the deploy, tag `edge-v1.6.0`.
- **`rear_side` class (Wed 16 to Fri 18 Dec, about 16 hours).** People draw about 300 rear and side boxes from the raw frames. Code: `HUB_CLASSES` (`tasks.py:9`), `_labels_for_task` and `_write_yaml_files` (`dataset.py`), `handlers.py:245`, the one-front-box review rule (`edge_api.py:792`), `wiring._detector`, class-agnostic NMS (`UltralyticsDetector._options` has none), and a veto when a `rear_side` box overlaps a front with an IoU of at least 0.5 and a higher score. Tests: a vetoed pass never calls the reader or the backend, and a rear from a different vehicle (IoU under 0.5) does not veto a real front. Compared with background-only on the exam.
- **Motion rule.** After about 2 weeks of box logging, replay offline. Accept only if most frames agree and the box grows. A stopped truck falls back to the current rule. Replay needs at least 150 checked passes but those hold only about 15 false fronts, so the replay is reported as an estimate. Built only if it cuts false fronts without cutting near fronts, with the bars written first: at least a third of false fronts removed, near-front loss at most 2 points.

## 8. Reader work (after Monday)

| Step | Plan |
| --- | --- |
| Reproduce the 80% | Turn `experiments/ocr_finetune` into a hub job. It is bigger than it looks: the script hard-codes laptop paths and vendor imports, and `digit_net` lives in `apps/edge` while the edge already imports ml, so ml cannot import it. The net moves to core first. About 12 hours. Baseline 71% |
| Architecture | One shared backbone starting from the `plate_digits` weights, a CTC head for 3 to 7 digits, fixed letter slots (two, with a blank class) for the letters, a masked loss for digits-only labels. Bar: digits exact no worse than 3 points below the champion on the exam |
| Letter grammar | The official Oman issued-series list, supplied by the team. If it is not supplied, pairs seen in typed plates are used only to flag, never to veto. Reader used: the new two-head reader. Pass: net fixes at least 0 on the exam |
| Arabic check | A separate small model. Needs a Latin-to-Arabic letter table, supplied by the team. Bar: catches at least 50% of wrong letter reads with at most 5% false holds |
| Letter volume | Gemini proposes, a person confirms, ordered by pairs the data lacks. A blind-typed 10% slice measures agreement. Bar: at least 85% agreement. Below that, Gemini is not used for labels. A synthetic-only ablation for rare pairs, never in an exam |
| Silver | Only if section 3.3 passes. Digits head only, weight 0.5, capped per plate and per day, balanced by gate and blur, full matches only, human plate box. Compared with a run without it on unseen plate numbers |
| Weak tier (code fixes) | 3 to 7 digits, no photo in two tiers, exam plates excluded, per-plate cap, validation digits excluded, auto-accepted images excluded, and the old-reader confidence filter added (the code never had one) or the tier is renamed "device digits only". Tests for each |
| Blur and night | Measure real sharpness and contrast per gate and hour first. Realism test needs at least 100 real plates per sharpness bucket. With fewer, use an interval criterion and say it is weak. Deblurred pictures are never labels |
| Frame fusion | String-level, weighted by sharpness and confidence. Replayed on at least 150 typed passes. The 73 missing passes come from the daily audit and the exam typing. Bar: net fixes at least 0 against a plain vote, replayed before any release |
| Shipping | A digits-only reader keeps the `plate_digits` path. One real Jetson load of a `plate_digits` candidate happens before week 2. A two-head reader, grammar, Arabic check and fusion need edge reader work (12 to 16 hours), week 2 |

## 9. Picture quality (S4)

- Alternate settings in hour blocks within a day on the same gate, never the canary gate in the same week. At least 60 passes per arm. A model-free plate sharpness metric. Test: Mann-Whitney on per-pass sharpness, median at least 20% higher, and read share (passes with at least 3 digits read) not lower by more than 3 points. At about 10 passes per gate a day this takes about 6 days. Weather and traffic are noted.
- Early stop: if holds rise by more than 10 points in an arm, switch back.
- Camera page: a per-version card (reads, unreadable, held) and a "go back to version N" button that states how long it takes. About 4 hours, after Monday.

## 10. Release safety and the people who watch it

- **Before the release:** the Gates page shows last event, events since release and `mean_vehicle_ms` per gate, with a red banner when a gate is quiet (about 3 hours, new in `_stats`, `_by_release`).
- **Quiet trigger.** Longer than the gate's longest daytime gap in the previous 14 days, and never under 2 hours. A person watches Monday. Push messages are deferred.
- **Rollback trigger, written before release:** a quiet banner, or more than 20% of the canary gate's sends marked not-front by a person, or fewer than 3 events by noon on a normal weekday. Review of the canary's sends happens after they are sent, so a rear can already have reached the backend. The release note says so.
- **Pin to one gate (5 hours):** `EdgeDevice` field set through the API only. `_offer` and the heartbeat use the device. `_current_version` takes a device. The fleet release skips a pinned release. If a pin is withdrawn the gate falls back to the fleet release. Types regenerated. Tests for each.
- **Rollback:** withdraw, then the gate re-downloads. Stated time: one heartbeat plus the download. `restore champion` keeps the registry clean. Each pilot and rollback uses a version number.
- **Release note says:** until edge 1.6.0 and the veto are done, a rear is kept out by detector silence only.
- **Gate supervisor line:** "rears marked not-a-front by a person today: N". It says "not counted by the gate yet" until the veto exists, because a rejected rear creates no event. One sentence explains what the gate does with a truck that shows only its rear (nothing is sent, so the truck is held for the operator). A target for wrongly held trucks sits next to the hand-over target.
- **Ultralytics AGPL:** the open sign-off in `overnight-status.md` must be answered before a new model ships.

## 11. Screens people need (in order)

Monday path (small): blind mode flag on the check form (hide the device read and the Gemini suggestion until after save, large plate and input), an Audit filter (random picks already chosen, "3 of 3 done today", running "N of 299, k wrong"), bulk kind, plate focus, Gates page last event and banner. About 12 hours.

After Monday: Hard cases and Exam queues (batches of about 60, progress bar, checked-twice sample), camera version card and go-back, the scorecard. The scorecard has four lines (right when accepted N of N with its bound, wrongly held, gates quiet, checks done today), this week against last, one verdict sentence and "claim possible by <date>". The old Overview terms "mAP" and "Confirmed" are relabelled. Until it exists, a hand-written weekly note, written on Mondays by the engineer.

## 12. People and hours

Engineering hours:

| Item | Hours | Monday path |
| --- | --- | --- |
| S0 random sort and precision script | 3 | yes |
| Category copy to images, settings version, types | 3 | yes |
| Exam field, `choose_exam`, toggle, 3 split exclusions | 5 | yes |
| `seed`, `negative_repeat` | 3 | yes |
| Scorer, `ModelRecord.front_exam` | 12 | yes |
| Retrain, 3 seeds | 4 | yes |
| Pin | 5 | yes |
| Pilot path and restore | 3 | yes |
| Gates page and banner | 3 | yes |
| Blind mode, Audit filter, bulk kind, focus | 12 | yes |
| Canary | 3 | yes |
| Raw-frame sampler | 6 | no |
| Edge 1.6.0 | 6 | no |
| `rear_side` | 16 | no |
| Camera card | 4 | no |
| Reader job from the script | 12 | no |
| **Monday path, sum of the "yes" rows** | **56** | |

The Monday path is 56 hours with the screens and 44 without them. The Fri to Sun room is about 36 hours, so the plan does not fit as stated. The cut order if time runs out: blind mode and Audit filter go after the pin (a read audit can start on the current form with a hand list), the Gates banner stays, bulk kind and focus go after Monday. The pilot waits if the scorer or the pin is not tested by Sunday 13:00.

Checking hours (people):

| Task | Count | Rate | Who |
| --- | --- | --- | --- |
| Precision sample | 200 passes | 100 a day | 2 people, 1 day |
| 100-plate backend check | 100 plates | 100 a day | 1 person, 1 day |
| Monday front exam | what exists, about 150 to 250 | 100 a day | 2 people, 1 day |
| Daily read audit | about 24 a day (S0.1 sets it) | | named person each day |
| Canary sends | 10 to 20 a day | | named person each day |
| Box drawing for `rear_side` | about 300 | about 60 a day | from Saturday, 1 person |
| Plate exam | 610 plates | 60 a day per person | 2 people, 5 working days, week 2 |

If checking is not done by Monday the gate runs on what is checked and says how many.

## 13. Schedule

| When | Work |
| --- | --- |
| Fri 11 | S0 sort and volumes. Category copy and exam field with split exclusions. Start the 200-pass sample and the 100-plate check on today's form. Typing starts tonight |
| Sat 12 | Read S0.1 and S0.2. `seed`, `negative_repeat`. Pin with tests. Scorer pure function with tests. If 50 checked negatives exist, 3 seeds in the evening. Box drawing starts |
| Sun 13 | Scorer command-line tool and `ModelRecord` field, pilot path, restore, Gates page. **Sun 13:00 decision point.** Retrain if Saturday waited. Score. Draft the pilot |
| Mon 14 | If the decision point passed: a person presses release to one gate, writes the clean test (events by noon, not-front share of checked sends), watches. Fleet-wide only if clean. If not: measurement day |
| Tue to Wed | Raw-frame sampler, edge 1.6.0 (plate after front, box logging), exam version 2 |
| Wed to Fri | `rear_side`, blind mode and queues if not done, camera card, reader job reproduction |
| Week 2 | Plate exam, scorecard, reader gate, edge reader work |

If a step is not finished it moves later. It is not claimed.

## 14. Risks

- The exam and the training negatives come from the same mining. Mitigation: reserved at selection, different images, a fresh week, an overlap test.
- A pilot judged on a thin exam. Mitigation: "not decidable" is a valid result, a person reviews every canary send.
- People tick through. Mitigation: blind typing, a checked-twice sample.
- Gemini errors become truth by habit. Mitigation: blind mode, and a Gemini-assisted label never enters an exam.
- A promoted detector rejects real fronts. Mitigation: the recall floor, one-gate canary, written rollback trigger, restore champion.
- The new code (pilot path, restore, `_champion` change) breaks promotion. Mitigation: tests first, and the champion path stays unchanged for non-pilot releases.
- Camera changes are credited to the model. Mitigation: settings version on every image, and no camera test on the canary gate.
- Spot GPU capacity (lesson L12). Mitigation: retry, and the schedule allows a Sunday retrain.
