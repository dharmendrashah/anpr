# The front finder: only the front of a close vehicle (plan, 12 Dec, updated with all 877 captures)

Owner: the vehicle front finder must find the front of a vehicle that is close to the gate, every time, and ignore the rear and the side. The plate finder, the digit reader and the backend all run on what it keeps, so a wrong "front" wastes all of them. Nothing in this plan is built. It is a plan only.

## Decisions for the owner

1. **The 10% size rule (edge 1.8.0, on no gate).** It would have ignored 53 of the 340 backend-confirmed captures (16%). By gate: `gate-wb1-right` 7 of 75 (9%), `gate-wb2-left` 6 of 59 (10%), `gate-wb2-right` 12 of 70 (17%), `gate-wb1-left` 28 of 136 (21%). At 8% the loss is 42 of 340 (12%) and 99 of 270 not-fronts stay (69 at 10%). My recommendation: trial 1.8.0 on `gate-wb1-right` only. It has the most not-fronts (160 of 282 checked) and loses least. Leave the other three on 1.7.0 (or pin `min_front_area: 0.03`) until the model has learned rear and side.
2. **Judge the front finder by the front exam** when it learns the rear/side class (see "The blocker").
3. **Build the step 1 tool** (boxes for the 250 pictures).

## What the gate keeps today

A vehicle is kept when the finder says "front" (confidence 0.5 or more), no rear/side box lies on it, and (edge 1.8.0, not yet on a gate) the front fills at least 10% of the frame. Only the vehicle nearest the camera counts.

## What the data says (all 877 gate captures in the hub, 9 to 12 Dec)

The first version of this plan used 259 captures (the page's default window) and gave wrong numbers. These are from every stored capture.

- **877 captures**: `gate-wb1-right` 325, `gate-wb1-left` 258, `gate-wb2-left` 159, `gate-wb2-right` 135. A person checked 682.
- **270 of the 682 checked captures (40%) are "not a front"**: 104 rear, 65 side, 101 with no kind (checked before the kind was asked). 250 of the 270 have a picture in the training set (all marked "not a front", none has a box); 20 do not.
- **By gate**, checked / not a front: `gate-wb1-right` 282 / 160 (57%; 73 rear, 28 side), `gate-wb2-left` 115 / 52 (45%), `gate-wb2-right` 94 / 22 (23%), `gate-wb1-left` 191 / 36 (19%). The rate is high on every software version (34% to 48%). People checked 78% of all captures, so this is close to the real share, not a hand-picked sample.
- **Every capture has a front box, by design**: the gate stores a capture only when its finder kept a "front". So all 270 not-fronts were kept as fronts. 31 went on to a plate read and 26 of those were sent to the backend ("not found"); 180 had no plate and 59 were held.
- **No box exists on any of the 250 pictures.** The gate's own front box is stored on each capture (that is the wrong box), but nobody drew a rear or side box. The finder has a "rear or side" class and the gates a veto for it, but it has never seen a labelled example, so the veto never fires. No capture has ever carried a rear/side detection.
- **The 10% size rule** keeps 69 of the 270 not-fronts (26%) and stops 201. Of the 69 kept, 23 of 104 rear, 17 of 65 side. On the checked captures that pass 10%, 24% are still not-fronts.
- **It also costs real captures.** Of 206 captures where a person typed the plate, 154 pass 10% (75%); of 340 the backend confirmed, 287 pass (84%): 53 confirmed captures would have been ignored. This is worse than the 9% I measured from the "close enough" labels. The 10% rule is tagged as edge 1.8.0 but is on no gate. **Decision for the owner before any gate takes it:** keep 10%, lower it (8% keeps 59% of real fronts but also more not-fronts), or let the model do more of the work first.
- Confidence: at 10% and a front confidence of 0.8 or more, 13 of 270 not-fronts pass (5%) and 189 of 412 real fronts (46%). At 0.5 and no size rule all 270 pass. Tuned on the same captures: a hint only.
- Real fronts here include 206 captures marked "plate unreadable"; only 29% of those pass 10%, so the rule mostly drops fronts that could not be read anyway.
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

**0. Measure (done above).** With the 10% rule the chosen finder keeps 69 of the 270 not-fronts. For the exam's 21 false fronts, about 85 of the 250 pictures must be held out. That leaves about 165 to train the rear/side class. Enough to try, not a lot.

**1. Boxes for the 250 pictures.** A tool in `tools/` (a later task). Every one has its capture, so every one has the gate's own front box: relabel it rear or side from the person's mark, as a proposal (origin AI). 149 carry a kind (rear or side) today; the other 101 were checked before the kind was asked and need a person to say rear, side or other. All go to "To review"; a person confirms or fixes each box. First check that the review screen opens a not-front picture with a proposed box. The check also tells how often the gate's box is right. 20 not-front captures have no picture in the training set; find out why.

**2. More examples.** Keep every new "not a front, rear or side" mark with the gate's box (after step 1 shows the boxes are good). People marked about 65 not-fronts a day (270 in 4 days) with no size rule; with the 10% rule on a gate it would be about a quarter of that. 250 more would take days on all gates, a couple of weeks if the rule stops most of them. Goal before training: all 250 and any new ones, about 85 of them held out for the exam.

**3. A fair exam.** Raise the exam to the rules above: about 160 near fronts marked "close enough" (the 160 we have; they stop training the finder, 5% of its fronts), about 85 rear/side pictures (random, day and night, both gates sides, one vehicle one split), 30 rejected ones. None ever train.

**4. Train two finders on the same data and compare.** (a) with the rear/side class; (b) rear/side pictures only as empty labels (more copies of each, already supported). Spot T4, a few cents each. (b) needs no change to the gate rule; (a) gives the veto something to fire on. Keep the one that fixes more false fronts without losing near fronts.

**5. Release through the gates.** A person promotes, then releases on one gate (`gate-wb1-right`, the one with the most rears; it can also be the gate that already trials the 10% rule, so use a different gate or compare each change separately). No gate software change for the model itself: the veto is already in 1.7.0 and later.

**6. Keep feeding it.** New marks feed the next run; auto-train already counts checked pictures for this finder.

## How we will know it works

| Measure | Now | Target |
|---|---|---|
| Not-fronts the gate keeps, among checked captures | 270 of 270 (all); 69 of 270 with the 10% rule alone | 14 of 270 or fewer (5%) |
| Backend-confirmed captures lost | 53 of 340 (16%) with the 10% rule | no more than 3% more because of the model |
| Backend-confirmed share, per gate and version | 78% at front 12%+, 15% below (259 captures) | rising; compared with a gate not on the new model |
| Backend calls that return "not found" for a not-front | 26 of 270 | near zero |

## Risks

- A model with a rear/side class may call a real front "rear/side" and drop a read. The exam's loss bound and one-gate rollout are the guard.
- About 170 rear/side examples with a known kind is small. The exam cannot decide with fewer than 21 false fronts; we wait for more pictures rather than lower the bar.
- The same vehicle's front and rear can look alike; one vehicle goes in one split (already the rule).
- A camera that moves breaks a closeness line (layer 3) and changes the numbers.

## Not verified

All numbers above are from labels and recent captures. Not tested: the review screen with a proposed rear/side box, how the finder behaves with the new class, any gate with the 10% rule, the closeness line.
