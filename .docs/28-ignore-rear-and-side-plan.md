# Ignore the back and the side of vehicles (plan, 12 Dec)

Owner: the gates must not capture the back or the side of a vehicle. People have already marked many. Nothing here is built yet.

## What the data says

Counts from the hub on 12 Dec (4,095 pictures, 259 recent gate captures).

- 250 pictures are marked "not a front". 149 of them say what it is: 93 rear, 56 side. 101 are other things.
- **No rear or side box has ever been drawn.** The front finder has a "rear or side" class and the gate has a veto that uses it (edge 1.7.0), but the finder never saw one labelled, so the veto never fires. Today these pictures only teach "nothing here" (empty label).
- Of 259 recent captures, 149 were checked by a person and 68 were not fronts (42 rear, 26 side). The gate saw a front in all 68. 9 went on to a plate read and 8 were sent to the backend ("not found"). By gate: `gate-wb1-right` 45, `gate-wb2-left` 13, `gate-wb2-right` 5, `gate-wb1-left` 5.
- Size: 52 of the 68 fill under 10% of the frame (median 7%), so the new 10% rule already stops them. 16 are left, mostly rears.
- Confidence: real fronts score 0.95 in the middle, not-fronts 0.68. With 10% area and a front confidence of at least 0.8, 3 of 68 not-fronts pass (16 now) and 8 more of 99 real fronts are lost. This was tuned on the same 68, so it is a hint, not a result.
- Shape: sides are wide (width/height 2.6 in the middle, fronts 0.55). A rear has the same shape as a front, so shape cannot catch rears.
- 68 of the 149 have their gate capture in the hub, with the gate's own front box (the box it drew on the back or side). The other 81 are older imports with no gate box.

## Plan

1. **Boxes.** Turn the 149 into rear/side boxes. The 68 use the gate's own front box. For the 81, run the chosen front finder on the picture and take its box; where it finds nothing, a person draws one. All 149 go to the existing review screen as proposals (origin AI) and a person confirms or fixes each box. Needs a check that the review screen opens a not-front picture with a proposed rear/side box (the rules keep them: `review_rules.py`). A tool in `tools/`, dry run first.
2. **Measure the gate's own boxes.** The person's check also tells how often the gate's box was right. If it is right about 95% of the time, step 6 can use it without a person.
3. **A fair test.** The front exam has 25 pictures, 24 of them not-fronts and almost no near fronts, so it cannot show real fronts being lost. Add about 30 of the 149 (whole pictures, random, day and night, one vehicle one split) and about 60 near fronts marked "close enough". They never train.
4. **Train the front finder** with the front and rear/side classes (the `truck_front` task already exports both). The test: fewer not-fronts accepted, and no more near fronts lost. A model that learns from 120 rear/side examples may also veto real fronts, so the exam must show that number.
5. **Release the model through the gates** (promote, then one gate first: `gate-wb1-right`, the one with most rear/side captures). No gate software change: edge 1.7.0 and later already carry the veto. Compare its share of not-fronts in people's checks over a few days.
6. **Keep feeding it.** When a person marks a capture "not a front" with a kind, keep the gate's front box as the rear/side label automatically. Only after step 2 shows the boxes are good.

Fallback if step 5 does not cut not-fronts enough: a front confidence floor of 0.8 on the gate (`vehicle_conf` in the gate config already exists), tried on one gate first.

## Cost and effort

One person check of 149 boxes, about the same as the 150-picture check. Training runs are spot T4 jobs at a few cents each. Code: one tool, one test set change, later one small rule (step 6).

## Not verified

Everything above is from labels and recent captures (small samples). The review screen with a proposed rear/side box, the finder's behaviour with the new class, and the effect on a gate are untested.
