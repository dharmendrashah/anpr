# 06. Continuous learning

> **Scope status (see document 00):** the learning idea stays (collect, label, retrain, test on a trusted set, swap the model file), run **by hand** for now. The automatic canary and rollout machinery and any UI are parked.

Diagrams: draw.io page 3 (self-improvement loop), page 5 (auto-train with no new release) and page 7 (offline and online data flywheel).

## Principle

**Software is frozen, models are data.** A software release changes code. The learning loop only changes data: model weights, per-gate thresholds, region templates and gate configuration. This is why the system can keep improving without redeploying code.

### What stays frozen until a deliberate software release

- Container images and pipeline code.
- The **model contract**: the class list, the input size and the output format. A model that fits the contract can be swapped in. A model that does not fit needs a software release.
- The barrier and traffic-light control logic.

### What updates automatically

- Model weights: an ONNX artifact plus a TensorRT engine built on the bench Orin Nano.
- Per-gate confidence thresholds, recalibrated from review results.
- Region templates and gate configuration.

## Continuous running and the trial

The client wants the model to **run continuously for many days and improve from what it sees**, starting with a **five-day trial** (decision D24, document 05). In terms of this loop:

- From the first day, every gate records every read, the backend answer, and the letters read in each script. That is the raw material for the next cycle.
- The review queue is worked **daily** during the trial, so the first corrections arrive within days, not weeks.
- The first training cycle can start as soon as enough corrections exist, and goes through the same four gates as any other model (below). The trial does not bypass them.
- The trial relaxes only the **letters condition for opening** on an all-digits match. It does not relax the golden-set, latency or rollback gates for models.
- At the end of day five the measured letter accuracy decides whether the letters rule (decision D19) returns or the trial is extended.

## What each gate contributes

Each gate keeps a few kinds of sample and uploads them when it is online:

| Bucket | What | How much |
|---|---|---|
| Hard | Low confidence, frames disagree, invalid format, dual-script letters disagree, orientation uncertain | All of them |
| High-confidence, edge-verified | Reads that passed every check | About 5%, best crop only |
| Uniform random baseline | Any pass, chosen at random | About 1% of all passes |
| Rear audit | A sample of `dropped_rear` vehicles | A small sample |

The random baseline is what makes accuracy figures honest. Without an unbiased sample, every measurement would only describe the easy cases.

## Why high-confidence data needs checking

High-confidence reads cannot be used for training as-is:

- The model is already right on most of them, so it learns little.
- Where it is confidently wrong, training on its own output locks the mistake in.

They are still useful: they stop the model forgetting easy cases and cover each gate's own conditions. So they enter the training pool only after **verification** on the central server:

1. A **larger teacher model** re-reads the crop.
2. Two or more frames agree.
3. The format is valid for its region and the Arabic and Latin letters agree.
4. The backend verified the vehicle with a **`FULL_VEHICLE_NUMBER` match** (weak digit-only matches never count), or the plate matches a repeat visit.

If every check agrees, the read joins the **auto-labeled pool**. If anything disagrees, it goes to a human. A backend "exists" answer is useful but never enough on its own: it shows the text is a real vehicle, not that this vehicle carries that plate (a misread can match a different vehicle). A human audits 1 to 2% of the auto-labeled pool; if the measured error rate passes a threshold, the pool is excluded from training until fixed.

## The improvement cycle

1. **Collect:** gates upload samples (store-and-forward when offline).
2. **Ingest and deduplicate:** idempotent by event id. A cap per plate text stops frequent vehicles dominating the data.
3. **Label:** humans correct hard samples in the review UI. The random baseline is labeled and grows the golden set.
4. **Verify:** auto-labeled candidates go through the teacher and checks above.
5. **Build a dataset version:** human-labeled data plus a capped share of auto-labeled data (planned at no more than about 70%) plus replay of older data, balanced across gates. The golden set is always held out.
6. **Train:** automatically when enough new corrections arrive or on a weekly schedule, or on demand from the dashboard. Training warm-starts from the current champion model with the same architecture and contract.
7. **Promote through four gates** (below).
8. **Monitor and roll back** if live metrics fall.

## The four gates before a model reaches a barrier

| Gate | Test | Where |
|---|---|---|
| A. Offline | Beats the champion on the golden set, with no regression for any gate, region or plate type, **and** meets the 95th-percentile latency budget on the bench Orin Nano | Central server and bench device |
| B. Shadow replay | On replayed recorded gate clips, agreement with the champion and the review rate are acceptable | Central server and bench device (never a live gate) |
| C. Canary | One low-traffic gate runs the challenger for 24 to 48 hours with healthy metrics | One live gate |
| D. Staged rollout | 3 gates, then all 11, one gate pointer at a time | Live gates |

A model that fails a gate is archived with its evidence and the champion stays.

## Model registry

Each candidate moves through a lifecycle:

| State | Meaning |
|---|---|
| candidate | Trained, not yet evaluated |
| shadow | Passed gate A, being replayed |
| canary | Live on one gate |
| active | The live version, tracked by a **per-gate pointer** |
| archived | Kept for rollback and audit |

Each gate has a manifest naming its model versions and thresholds. Changing a model for a gate means changing a pointer. **Rollback is flipping the pointer back to the previous active version**, which takes seconds and needs no deployment. The edge updater polls its manifest, verifies a checksum, and swaps atomically.

## Rollback triggers

- Review rate or human-correction rate rises beyond a threshold.
- Confidence drifts away from its baseline.
- 95th-percentile latency exceeds the budget.
- A per-gate accuracy sample drops.
- An operator presses the rollback button.

## Per-gate calibration

The shared model is not retrained per gate. Instead each gate has its own **thresholds**, calibrated from that gate's review results. This handles differences in lighting, camera angle and traffic without maintaining 11 separate models.

## What "near 100%" means in this loop

The goal is very high accuracy on the reads the system accepts automatically, not a guarantee on every plate. Uncertain reads are routed to review or manual override instead of being guessed. The loop raises accuracy and coverage together: each correction is a case the current model got wrong, so each cycle trains on exactly its weak spots (night, glare, dust, odd plates, a new camera angle). Progress is measured on the golden set per gate and per plate type.

## Safeguards

- The golden set is never used for training and is never auto-labeled.
- The auto-labeled share of any dataset is capped.
- Every dataset version records its sources, so any model can be traced back to the data that trained it.
- Every promotion records who or what triggered it and the evidence for each gate.
- Stored crops follow the retention rules in document 08.
