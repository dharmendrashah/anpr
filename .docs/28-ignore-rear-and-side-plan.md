# The front finder: only the front of a close vehicle (plan v3, 12 Dec)

Owner: the gate must keep only the front of a vehicle that is close, and ignore the rear and the side. The plate finder, the digit reader and the backend all run on what it keeps, so a wrong "front" wastes all of them. This plan was reviewed by five readers (zoom-out, readiness, design, inventive, code facts) and re-measured on all 877 stored captures. Nothing here is built.

## Goal and how we will know

| Measure (checked captures, 270 not-fronts, 340 backend-confirmed) | Today | Target |
|---|---|---|
| Not-fronts the gate keeps | 270 of 270 | 14 or fewer (5%) |
| Backend-confirmed captures lost | 0 | 5% or fewer |
| Backend calls on a not-front ("not found") | 26 | near zero |

Judge it on pictures the model never trained on, and on a live gate over days. Never tune against the golden set.

## What is true (hub, 9 to 12 Dec)

- 877 captures, 682 checked by a person. 270 of them (40%) are "not a front": 104 rear, 65 side, 101 with no kind. By gate: `gate-wb1-right` 160 of 282 (57%), `gate-wb2-left` 52 of 115, `gate-wb2-right` 22 of 94, `gate-wb1-left` 36 of 191.
- The gate stores a capture only when its finder kept a front, so every one of the 270 was kept. No picture has a rear/side box; no capture has ever carried a rear/side detection, so the veto in the gate never fires.
- 250 of the 270 have a picture in the training set, all marked "not a front", none with a box. Each has the gate's own front box on its capture. 20 have no picture (reason not found).

## New finding: how many frames the vehicle was seen in

Each pass stores `frames_seen`, the number of frames in which the vehicle was seen. A vehicle that stops or drives up is seen in many (confirmed captures: median 18 on every software version). A rear or a side passing by is seen in few (not-fronts: median 2).

| Rule | Not-fronts kept (of 270) | Confirmed kept (of 340) | Typed plate kept (of 206) |
|---|---|---|---|
| none (today) | 270 | 340 | 206 |
| front 10% of frame (edge 1.8.0) | 69 | 287 (84%) | 154 |
| seen in 5 frames or more | 40 | 326 (96%) | 197 |
| 5 frames and front 5% | 33 | 317 (93%) | 185 |
| 5 frames and front 8% | 18 | 291 (86%) | 157 |
| 5 frames and front 10% | 10 | 280 (82%) | 151 |
| 8 frames or more | 12 | 301 (89%) | 180 |

- It holds on both halves of the data. 9 to 10 Dec: 22 of 155 not-fronts and 157 of 162 confirmed kept at 5 frames. 11 to 12 Dec: 18 of 115 and 169 of 178.
- By gate at 5 frames, not-fronts kept / confirmed kept: `gate-wb1-left` 3 of 36 / 130 of 136, `gate-wb1-right` 28 of 160 / 73 of 75, `gate-wb2-left` 9 of 52 / 57 of 59, `gate-wb2-right` 0 of 22 / 66 of 70.
- The 5 was chosen after seeing the table, so these are in-sample. The two-halves check is the only test so far. Frame counts depend on the camera's frame rate and the gate's frame stride; each gate may need its own number.
- Of the 40 left at 5 frames: 24 rear, 2 side, 14 no kind. A rear that lingers is what the model must catch.
- No model, no new labels. This cuts about as many not-fronts as the 10% rule and loses a quarter as many real reads. It also does not decide "close": far fronts seen for many frames still pass; that is the size rule's job.

## Corrections to the earlier version of this plan

1. Training with empty labels only (option b) is not free of changes. The front task always carries the `rear_side` class (`tasks.py:35`), so any run is refused by the finder gate against the one-class chosen model. Option (b) is dropped; the comparison that matters is the new finder against the chosen one.
2. "One vehicle, one split" holds only through shared plate digits and the exam's same-gate-10-minute rule. Pictures with no plate text can leak between splits. Count it before training.
3. A pilot release needs only a passed front exam, no promotion. Promotion (and a release to all gates) cannot be judged by the exam today: `gate.decide` refuses a different class set and `registry` has no exam path.
4. The exam cannot grow: its id list is frozen on the first run. A bigger exam needs a new exam name.
5. The exam needs 160 near fronts the chosen model keeps under the rule it is scored with. Under 10% that is about 145 of our 160. Its "rejected" set is ordinary training pictures; they must be held out.
6. The exam picks "unseen since the last run" pictures, so the 250 already-checked pictures are not eligible through that route. Flagging single pictures works.
7. The exam's size rule is the 10% default, not what each gate runs. Pass the rule explicitly.
8. The review screen replaces a proposed box with the gate's own front box on any capture-backed picture, so the tool's rear/side box would not appear.
9. `prelabel.tidy` would mark the tool's proposals unusable; a proposal sets the picture to "proposed" and removes it from training until confirmed; a proposed picture with backend digits would train as a FRONT.
10. Once a model vetoes rears, or the frame rule ignores a pass, those passes are no longer captured, so the supply of not-front pictures dries up and recall becomes invisible.

## The plan, in order

**Step 1. Measure more, no code (1 to 2 days).**
- Size against loss per gate for 3, 5, 8 and 10%, and a front confidence floor of 0.6, 0.7, 0.8 (only confirmed against not-fronts).
- Plate size in pixels as the closeness signal (what the reader needs): confirmed 170 px or more 87%, under 100 px about 30%. Does it beat front area?
- Front area trend across a pass, and the front's bottom edge per gate (`gate-wb2-left` and `-right` separate cleanly, `gate-wb1-right` overlaps).
- Dry count of the exam: how many of the 270 does the chosen model keep under the live rule, and how many near fronts.
- Why 20 not-fronts have no picture. Whether Gemini could propose the kind for the 101 with none (a person confirms).

**Step 2. Gate rule: seen in enough frames (edge 1.9.0).**
- A pass seen in fewer than `min_frames` frames (default 5, per gate setting) is ignored: no plate read, no backend call. Change in `anpr_core` `front_rules`/pass logic, edge config, wiring, with tests. Check first that the backend call happens at the end of the pass, so the rule stops it.
- Keep a small sample (about 1 in 10) of ignored passes as stored captures marked "ignored", so people can check what the rule drops (recall) and we keep getting not-front pictures. Needs a new decision value; check the capture contract.
- Pick the size floor from step 1 together with the frame rule. My pick for the owner: 5 frames and a 5% front (33 not-fronts kept, 93% of confirmed kept), not 10%.
- Replace 1.8.0 as the version to roll out. Trial on `gate-wb1-right` (160 not-fronts, so the effect shows fastest); the others stay on 1.7.0 or pin `min_front_area: 0.03` and `min_frames: 1`.

**Step 3. The model learns the rear and the side (the remaining 33 to 40).**

*Built 12 Dec (owner said yes): `tools/propose_rear_boxes.py` (dry run, `--apply`), `anpr_core/rear_proposals.py`, guards in tidy, prelabel, the dataset export and auto-train, and the review screen keeps the proposal. Dry run on the hub: 159 pictures would get a box; 101 have no kind and 10 are golden, exam or already boxed. Not yet applied: the web change must be live first. While a picture waits for a person it does not train as an empty-label example.*
- Tool in `tools/` (dry run, `--apply`, safe to rerun): for each of the 250 pictures, copy the gate's own front box from its capture, relabel it rear or side from the person's mark, save as a proposal. The 101 with no kind need a person to say rear, side or other. First 30 boxes go to a person to measure how often the gate's box is right.
- Before it runs: stop `tidy` undoing proposals; make the review screen show the tool's box (not the gate's); make sure a proposed picture with backend digits cannot train as a front; set the kind and "not a front" when only a rear/side proposal exists. Each needs a test and a lessons entry if a bug appears.
- A person confirms the boxes on `/review?queue=proposed`.

**Step 4. A fair exam, built before training.**
- Champion = the chosen finder under the size rule only (the exam measures the finder, not the frame rule). False fronts: choose about 25 of the not-fronts the champion keeps (about 69 of the 250), so the exam can decide. Rejected set: 30 not-fronts it already rejects, held out of training. Near fronts: 160 the champion keeps, so label about 20 to 30 more pictures "close enough". All flagged exam, none ever train. One exam name for this set, thresholds frozen before it is opened.
- Training then has about 44 hard and 170 easy rear/side pictures, plus new ones (more with the sample of ignored passes). Small; if the exam cannot decide we wait for pictures, we do not lower the bar.
- Bar to pilot: the exam passes (fixes a third or more, near fronts lost bound 3%). Release to all gates is decided on live gate data, because the exam's fleet bar needs 60 false fronts we will not have.

**Step 5. Train and judge.**
- One finder with the rear/side class on all the confirmed boxes; the chosen finder is the comparison. The run must skip the golden measure of the one-class chosen model (it would score the wrong classes).
- Do not promote with the golden class check. Change promotion for this model to: shared classes must not get worse on the golden set, and the front exam must pass. Test first.
  *Built 12 Dec: `gate.decide_front`, used by `check_promotion` for `truck_front` (button and verdict). It needs the same golden set and 100 pictures or more, the front among the shared classes, no shared class worse by more than 0.02, and a passed front exam run against the model that is chosen now. A run no longer measures the one-class chosen model on the larger golden file; it keeps the old score. Not verified: how Ultralytics trains a two-class model from the one-class chosen weights, and whether the golden score of the front stays comparable (the new rear/side class has no golden pictures).*
- Compare two or three seeds; one seed varies by about 0.02.

**Step 6. Release through a person, one gate first.**
- Pilot release on the trial gate, pinned. Live: false-front share among checked captures and backend-confirmed count per day, compared with the same gate before and with the other gates (with confidence intervals), at least a few days. Roll back if confirmed reads fall.
- Then promote, then the other gates one by one. A person presses each.

**Step 7. Keep feeding it.** New "not a front" marks keep the gate's box as rear/side once the first 30 show it is good. The sample of ignored passes keeps recall visible. Auto-train for this finder already counts checked pictures.

## Fallback

If the finder cannot reach the target: a small second check on the gate's front crop (front, rear, side), trained from the same 682 marks. It needs no new boxes and keeps the finder at one class, but it is a new model on the gate (extra load and latency, not measured), a new job and a new release slot. Build it only if step 5 fails. A per-gate closeness line (front bottom edge) only for `gate-wb2-left` and `-right` if step 1 confirms it.

## Timing: can the detection pipeline stay within 0.5 s? (measured on all 877 captures)

The gate records the time of each stage for the best frame of a pass, without the backend call.

| Stage (ms) | median | 90th percentile | slowest |
|---|---|---|---|
| Vehicle finder | 90 | 117 | 167 |
| Plate finder | 65 | 91 | 260 |
| Digit reader | 80 | 126 | 1,185 |
| **All three, without the backend** | **213** | **327** | **1,554** |
| Backend call (405 captures) | 860 | 1,225 | 5,220 |

- **Per frame, yes.** 873 of 877 captures (99.5%) took 500 ms or less. Medians by gate: `gate-wb1-left` 204, `gate-wb1-right` 267, `gate-wb2-left` 267, `gate-wb2-right` 191. The same on every software version, so the 1.7.0 changes did not slow it.
- **Room left:** about 170 ms at the 90th percentile (about 70 ms on `gate-wb1-right`, where the 90th percentile is 371). A second small model fits only if it costs under about 50 ms; measure it on a gate before choosing it.
- **The gate looks at about 3 frames a second** (350 ms between frames, one in 5). A frame takes about 213 ms, so it keeps up, but with little spare time on `gate-wb1-right` and `gate-wb2-left`.
- **Slow cases:** 4 captures over 500 ms, mostly the digit reader (one 1,185 ms). Not explained yet.
- **From the vehicle arriving to the answer, no.** The gate waits until the vehicle has been gone for 2 seconds (`gap_seconds`), then judges. A pass lasts a median 2.8 s (a quarter run past 6 s). So the answer comes about 5 s after the vehicle appears, and the 0.5 s covers only the work on each frame. The backend call then adds about 0.9 s.
- **The frame rule adds no delay.** Five frames is about 1.7 s of presence, less than the wait that already happens. If the owner wants an answer sooner (decide as soon as a confident read exists, and shorten the wait), then the frame rule and the voting need a new design. That is a different change; I would not do it now.
- **Not measured:** time to grab and decode the camera frame, to save the picture and to upload. The recorded numbers cover the three models only. Measure the whole loop on a gate before promising 0.5 s end to end.

## Decisions for the owner

1. Replace the 10% size rule (edge 1.8.0, on no gate) with "seen in 5 frames and front 5%" in a new 1.9.0, trial on `gate-wb1-right`.
2. Judge the new finder by the front exam plus a golden "not worse" check on shared classes (a later code change).
3. Build the step 3 tool and its fixes.

## Not verified

All numbers are from stored captures and people's marks; the frame rule was chosen after seeing them. Not tested: any gate with either rule, the backend call timing at the end of a pass, the capture contract for an "ignored" decision, the review screen with a rear/side proposal, how a two-class finder trains from the one-class chosen model, leaks between splits for background pictures, whether Gemini may see the pictures.
