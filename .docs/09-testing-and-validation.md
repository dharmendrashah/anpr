# 09. Testing and validation

## What we need to prove

1. The pipeline decides within **500 ms** on a real Orin Nano with a real camera, including in the heat.
2. The accepted-read accuracy meets the target (document 01) on a trusted test set.
3. Rear-facing vehicles are never sent to the pipeline, and front-facing ones are almost never dropped.
4. The gate stays safe under every failure listed in document 02.
5. A new model can be promoted and rolled back without a software release.

## Golden test set

- A set of real plate crops and full frames from the gates, labeled by humans, **never used for training**.
- Built first from the random baseline (document 06) so it reflects real traffic, not only easy cases.
- Sliced by gate, plate country, plate type (private, commercial, other), time of day, and weather and dust, so a regression in one slice cannot hide behind an average.
- Grows over time. Each item records who labeled it and when, and disagreements between labelers are resolved before the item is accepted.
- Initial target size: a few hundred plates across all gates, expanded as the system runs.

Because no labeled data exists yet, a first collection phase captures footage from the gates, and the first golden set is labeled by hand before any model claim is made.

## Benchmark spike (the first task of sub-project 1)

Before the design is locked in, measure on a **real Orin Nano, in an enclosure, with the real camera**:

| Measurement | Why |
|---|---|
| **Baseline accuracy of the existing models on the golden set**, with the letters (suffix) measured separately from the digits | The device databases suggest the letters are the weak part (document 12) |
| The **existing `anpr-detections` service** on a standard Orin Nano: latency per step (its capture log already records step timings), memory, temperature, swap | A real baseline before any change; its own notes say it was not yet verified on a Jetson |
| Camera stream delay with low-latency settings | The biggest unknown in the 500 ms budget |
| Single-pass detector latency at candidate sizes (nano and small, FP16 and INT8) | Chooses the model size |
| OCR latency for batches of crops | Confirms the chain budget |
| End-to-end latency at the 50th, 95th and 99th percentile | Proves the budget |
| Same measurements after a **hot soak** at the highest realistic enclosure temperature | Detects throttling |
| Plate legibility at the gate distance and lens | Confirms the camera can read plates |
| Camera settings (shutter, IR, WDR, stream mode) on the Hikvision camera, day and night | Finds the setup that keeps plates sharp and not overexposed |
| The **container on Jetson Linux R36.5.2**: the existing image base (`r36.4.0`) and PyTorch wheel against the host; CUDA, TensorRT, GStreamer hardware decode and PyTorch all working | NVIDIA publishes no `r36.5` base image (document 14) |
| **Both gate containers together** (edge runtime and hardware controller): combined memory, swap and temperature over a long run | They share one 8 GB device |
| Candidate permissively licensed detectors (YOLOX, RTMDet, PP-YOLOE+, a DETR-family model) fine-tuned on a footage sample | Picks the detector on accuracy and latency together |
| Python wiring overhead versus the native decode and inference path | Decides risk R3 (document 10) |

The spike outputs a short report. If the budget cannot be met, the report recommends the changes (smaller model, lower input size, native hot path, camera changes) before further work.

## Test layers

| Layer | What it checks | Tools |
|---|---|---|
| Unit | Plate rules, character correction by position, dual-script agreement, voting, scoring, access decision, retention logic, API handlers, React components | pytest, Vitest |
| Contract | Generated Python and TypeScript models match, old edge versions still talk to the API, and the mocks reproduce the real backend and hardware controller contracts (document 13) | Generation check in CI, versioned fixtures |
| Model evaluation | Plate detection quality, orientation precision and recall, exact-match accuracy per slice on the golden set | `anpr-eval` harness |
| Integration | The Compose stack with a simulated edge uploading events, the API, the database and the object store | pytest, Vitest, Compose |
| Replay | Recorded gate clips run through the pipeline to give repeatable results | Central worker and bench device |
| End-to-end UI | Review, labeling, training and promotion flows in a browser | Playwright |
| Hardware in the loop | A bench setup with a real Orin Nano, a camera feed, and a simulated barrier and light | Bench device, scripted scenarios |
| Failure injection | Network cut, camera dropped, process killed, disk full, bad model, central down | Scripted scenarios on the bench |
| Load | Upload of queued samples after a long offline period without disturbing live latency | Bench device |

## Acceptance criteria for the first release

| Area | Criterion |
|---|---|
| Latency | Edge plate result: 95th-percentile frame-to-result under 450 ms and no missed deadlines in a long soak, at hot-soak temperature |
| Accuracy | Accepted-read accuracy at or above the target on the golden set, for every gate and every main plate type |
| Rear filter | No rear-facing vehicle reaches OCR in the replay test set; the front-facing drop rate is below an agreed small threshold |
| Safety | Every failure in the failure-injection suite ends with barrier closed and light red |
| Offline | A gate runs a full day with no network: it keeps reading and recording, keeps the barrier closed and light red while the backend is unreachable, then uploads everything without loss or duplicates |
| Verification | Against the mock backend and mock controller: a strong match is handed over and the controller's 200 is recorded; weak matches, not found, duplicate (409), slow, error and unreachable responses are all **not** handed over; a controller that does not answer 200 never loses a plate |
| Model update | A model is promoted to one gate and rolled back in seconds, with no software redeploy |
| Types and quality | All CI gates pass, including strict type checks (document 03) |

## The 5-day trial: what to measure

These are **proposed** measures for the trial in document 05; the thresholds are for the client to agree.

| Measure | Why |
|---|---|
| Share of vehicles handed over, held for review, and not read, per gate and per day | Shows the operating load |
| Letter agreement: the letters read versus the letters the backend returns, per script | The weak part today; shows whether the letters rule can return |
| Digits-only openings later found to be a different vehicle (from review) | The safety cost of the relaxed rule |
| Verification and hand-over latency and failures | Backend and controller behaviour |
| Plate-result latency (edge only) and temperature | The 500 ms budget in real conditions |
| Corrections made per day and the share that changed the plate text | Whether the loop is learning |

An agreed stop rule is needed: for example, **stop and review at once** if a digits-only opening is confirmed to have let in the wrong vehicle.

## Ongoing quality control in production

- Weekly report of accuracy and coverage per gate, from the random baseline and review results.
- Drift alerts when confidence or review rate moves away from baseline.
- The human audit of the auto-labeled pool and of dropped rear records, with their measured error rates (document 06).
