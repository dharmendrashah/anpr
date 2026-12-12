# The front finder: only the front of a close vehicle (plan, 12 Dec)

Owner: the vehicle front finder must find the front of a vehicle that is close to the gate, every time, and ignore the rear and the side. The plate finder, the digit reader and the backend all run on what it keeps, so a wrong "front" wastes all of them. Nothing in this plan is built. It is a plan only.

## What the gate keeps today

A vehicle is kept when the finder says "front" (confidence 0.5 or more), no rear/side box lies on it, and (edge 1.8.0, not yet on a gate) the front fills at least 10% of the frame. Only the vehicle nearest the camera counts.

## What the data says (hub, 12 Dec; small samples)

- 250 pictures are marked "not a front". 149 say what it is: 93 rear, 56 side. 101 are other things.
- **No rear or side box has ever been drawn.** The finder has a "rear or side" class and the gate has a veto that uses it, but the finder never saw one labelled, so the veto never fires. The 250 only teach "nothing here" (empty label).
- Of 259 recent captures, 149 were checked by a person and 68 were not fronts (42 rear, 26 side). The gate saw a front in all 68. By gate: `gate-wb1-right` 45, `gate-wb2-left` 13, `gate-wb2-right` 5, `gate-wb1-left` 5. The 149 are not a random sample, so 46% is not the true rate.
- The 10% size rule alone stops 52 of the 68. 16 remain, mostly rears (a rear has the shape of a front, so size and shape cannot catch it).
- Confidence: real fronts score 0.95 in the middle, not-fronts 0.68. A floor of 0.8 plus 10% leaves 3 of 68 not-fronts and costs 8 of 99 good fronts. Tuned on the same 68, so a hint only.
- How low the front sits in the picture (bottom edge of the front box): `gate-wb2-left` not-fronts 0.32 in the middle, good fronts 0.50, nearly no overlap; `gate-wb2-right` 0.14 against 0.44. `gate-wb1-right` overlaps (0.39 against 0.51). 5 to 25 pictures per gate, so only a hint.
- The finder is also taught that far fronts are fronts (92 pictures people marked "too far"). That is deliberate: "close" is a fixed size rule, not something the model learns.

## Three layers, each tested alone

1. **Size rule** (built, edge 1.8.0): ignore a front under 10% of the frame. Stops far vehicles.
2. **The finder learns front against rear and side.** The main work. Needs boxes on rear and side pictures.
3. **A closeness line per gate (optional):** ignore a front whose bottom edge is above a line set for that camera. Only if layer 2 leaves too many. Per camera, so it breaks if the camera moves.

People stay the truth: a person's check, and a backend-confirmed plate, decide what was a good front.

## The blocker to settle first

The finder gate compares the new model's classes with the chosen model's. The chosen finder has one class (`truck_front`). A finder that also learns "rear or side" is refused for "the two models do not learn the same kinds of object" (that is why run `b089583e79e0` was refused, along with a gain of -0.0088). The golden score (mAP) also cannot see the real job: it has no rear pictures. The front exam can: it counts false fronts fixed and near fronts lost. So:

- **Decision for the owner:** judge the front finder by the front exam (and not by the golden class check) when it learns the rear/side class. That needs a code change later; not made now.
- The front exam needs: at least 21 false fronts the chosen model keeps, 160 near fronts, 30 already-rejected non-fronts, and a loss bound of 3% or less. Today the exam has 25 pictures.

## Steps

**0. Measure (no new code; existing scorer and queries).** Count how many of the 149 the chosen finder keeps with the 10% rule. That is the number of false fronts we can test on. Estimate: about a quarter, so about 35 of 149. The 21 needed means roughly 90 of the 149 must go in the exam, which leaves about 60 to train the rear/side class. Too few. So we also need more rear/side pictures (step 2).

**1. Boxes for the 149.** A tool in `tools/` (a later task). 68 use the gate's own front box relabelled rear or side. 81 older ones: run the chosen finder, take its vehicle box; where none, a person draws one. All go to "To review" as proposals; a person confirms or fixes each. First check that the review screen opens a not-front picture with a proposed rear/side box. The check also tells how often the gate's box is right.

**2. More examples.** Keep every new "not a front, rear or side" mark with the gate's box (after step 1 shows the boxes are good). At about 17 not-fronts a day before the 10% rule, fewer after, this takes weeks, not days. Goal before training: about 250 rear/side pictures, 90 of them held out.

**3. A fair exam.** Raise the exam to the rules above: about 160 near fronts marked "close enough" (the 160 we have; they stop training the finder, 5% of its fronts), about 90 rear/side pictures (random, day and night, both gates sides, one vehicle one split), 30 rejected ones. None ever train.

**4. Train two finders on the same data and compare.** (a) with the rear/side class; (b) rear/side pictures only as empty labels (more copies of each, already supported). Spot T4, a few cents each. (b) needs no change to the gate rule; (a) gives the veto something to fire on. Keep the one that fixes more false fronts without losing near fronts.

**5. Release through the gates.** A person promotes, then releases on one gate (`gate-wb1-right`, the one with the most rears). No gate software change for the model itself: the veto is already in 1.7.0 and later.

**6. Keep feeding it.** New marks feed the next run; auto-train already counts checked pictures for this finder.

## How we will know it works

| Measure | Now | Target |
|---|---|---|
| Not-fronts the gate keeps, among checked captures | 68 of 68 (old rule); 16 of 68 with the 10% rule alone | 3 of 68 or fewer (about 5%) |
| Close fronts lost | 9% with the 10% rule (15 of 160) | no more than 3% more because of the model (the exam's bound) |
| Backend-confirmed share, per gate and version | 78% at front 12%+, 15% below | rising; compared with a gate not on the new model |
| Backend calls that return "not found" for a not-front | 8 of 68 | near zero |

## Risks

- A model with a rear/side class may call a real front "rear/side" and drop a read. The exam's loss bound and one-gate rollout are the guard.
- 149 rear/side examples is small. The exam cannot decide with fewer than 21 false fronts; we wait for more pictures rather than lower the bar.
- The same vehicle's front and rear can look alike; one vehicle goes in one split (already the rule).
- A camera that moves breaks a closeness line (layer 3) and changes the numbers.

## Not verified

All numbers above are from labels and recent captures. Not tested: the review screen with a proposed rear/side box, how the finder behaves with the new class, any gate with the 10% rule, the closeness line.
