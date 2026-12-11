# 21. Accept policy: learning when to trust a read (plan, revision 1)

Status: the owner wants it working by Monday 14 Dec. Built on 10 Dec: phase 2 (per-frame log, edge 1.4.0) and phase 1 (Gemini 3 Flash suggestion on each capture; the person types, only typed text is a label). Phase 3 (replay tool) is built: `tools/replay_accept.py` over `anpr_core.accept_replay`. The gate and the tool share one rule, `anpr_core.accept_policy`; the gate reads its knobs from config (defaults are today's rule). On 11 Dec the log had only 13 passes with frames and a typed plate, so no rule can be shown better yet (every upper bound is 35% or more). Phase 4 (shadow rule, then one gate) waits for more typed passes. Phase 5 is not built.

Needs one action from the owner: the hub account must be allowed to call Vertex AI. Run once:
`gcloud projects add-iam-policy-binding lh-jss --member=serviceAccount:anpr-hub-api@lh-jss.iam.gserviceaccount.com --role=roles/aiplatform.user --condition=None`
Until then the popup shows "the vision model answered 403" and typing works as before.

## The goal, said in numbers

"99 to 100% accurate" cannot mean every plate. About 11% of plates are smeared beyond reading (doc 16). It means:

- **Accepted reads are right at least 99% of the time**, and the wrong-vehicle hand-over rate is at most 0.1% (doc 00).
- Everything else is held and goes to the kiosk or a person.
- Two numbers are always reported together: **accuracy of accepted reads** and **share accepted (coverage)**. A policy that reaches 99.9% by accepting 5% of vehicles is not a win.

## What the gate does today

`apps/edge/src/anpr_edge/passes.py`: every frame of a vehicle pass is read, the frames vote with their confidence, the winner's mean confidence must be at least 0.85 (`read_confidence`), and a pass where a rival reading carries half the winner's weight is capped at 0.5 and held. The reader reads digits only; letters come from the best frame.

So the accept decision is already a small rule with three knobs: the threshold, the contested share, and (not used yet) a minimum count of agreeing frames. Today's numbers: 158 reads, 114 held, 115 no plate in 387 captures.

## Where reinforcement learning fits, and where it does not

- **Not the reader.** Training the plate reader with rewards instead of labelled plates is slower and worse. The reader improves from typed plates (doc 16) and from Gemini proposals that people confirm.
- **The accept decision, yes.** After each frame the gate chooses: accept now, wait for another frame, or hold. That is a sequence of decisions with a clear reward, which is what RL is for.

| Part | Definition |
| --- | --- |
| State | reads so far (digits, confidence, sharpness per frame), votes for the winner and the rival, frames seen, seconds since the vehicle appeared, vehicle size |
| Actions | accept the current winner, wait for one more frame, hold |
| Reward | +1 accept and right, large penalty (about -100) accept and wrong, small penalty per frame waited, small penalty for a hold |
| Truth | the plate a person typed or confirmed. Never the backend. Never a Gemini read alone. |

The wrong-accept penalty sets the trade-off. It is chosen so that the learned policy meets the 99% target, and it is checked on plates the policy never saw.

## Why this is staged, and RL comes last

A few hundred passes cannot train a policy that is reliable. A rule with three knobs, tuned on the same data, can be checked by eye. So:

1. Get the data (truth and per-frame reads).
2. **Replay** the logged passes offline through many rules and measure accuracy and coverage. This often finds most of the gain.
3. Only if the best rule is clearly short of the target, and the loss is in the "wait or accept" timing, train an RL policy on the same replay.

Each step is judged on passes held out from the earlier ones, split by plate number (a repeat truck must not be on both sides, lesson from doc 16).

## Today's gaps, with numbers

- **Truth:** 64 of 387 live captures have been reviewed, and none has the plate typed on the capture (the review keeps `outcome` and `plate`). The golden set is 150 typed plates, from the old image flow, not live passes.
- **Per-frame reads:** the device sends only the winner and `frames_seen` and `agreeing_frames`. Replay and RL need each frame's read and confidence.
- **Volume:** about 30 to 60 vehicles a day across the gates. 300 passes with truth takes weeks by typing alone. This is why Gemini proposals matter.

## Phases

Each phase ends with tests, the check gate, and review by the persona checklist before the next.

1. **Truth faster.** A vision model proposes the plate on each capture (Gemini 3 Flash; a hub job, not the gate). The review screen shows the proposal after the person has typed, or when they ask; a person confirms or corrects, and only that text is stored as truth on the capture. Records which model proposed and whether the person changed it. Measured: how often people change the proposal.
2. **Per-frame log.** The edge sends a `frames` list on each event: per frame, digits, confidence, sharpness, and seconds since the first frame. Capped at 30 frames. New edge release (`edge-v1.4.0`). Old events without it still load.
3. **Replay tool.** `tools/` script and a hub read endpoint that run any rule over the logged passes that have truth and report accuracy of accepted reads and coverage, split by blur. Rules compared: today's, a higher threshold, a minimum of agreeing frames, a stricter contested share, a rule per blur level.
4. **Rule change, if it wins.** A better rule ships in the edge as a setting per gate (same path as camera settings), starting on one gate beside today's rule in shadow: both decide, only today's acts, and the hub compares them.
5. **RL policy, only if needed.** An offline policy trained on the replay, compared with the best rule on held-out passes. If it does not beat the rule with enough data to be sure, it is not shipped. Shadow mode first, then one gate, with a hard fallback to the rule.

## What this plan does not do

- No agent changes anything on a gate by itself. Rules and models go to a gate only by a person's decision.
- No backend plate is used as truth. The backend answer stays a weak hint.
- No retraining of the plate reader here. That continues under doc 16, using the same confirmed labels.

## Risks

- **People accept what is prefilled.** Then the model's mistakes enter the truth. Mitigation: show the proposal after the person types, and for a random sample hide it and compare.
- **Too little data for RL.** Mitigation: stage 3 gives the answer before stage 5 is started.
- **The weighbridge traffic changes** (different trucks at night). Mitigation: measure by gate and by Day or Night version on the analytics page.
- **A policy tuned to one camera.** Mitigation: replay is reported per gate.

## Decisions needed from the owner

1. Approve phases 1 and 2 (they feed everything else), and tell me if phase 5 stays in the plan.
2. The target: is "99% of accepted reads right, 0.1% wrong-vehicle hand-over" the number, and what share held is acceptable (for example, up to 40%)?
3. May a vision model see the plate crops of live captures, from the hub in Google Cloud (Vertex AI, already enabled)?
