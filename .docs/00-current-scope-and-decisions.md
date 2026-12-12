# 00. Current scope and decisions

This document **takes priority over every other document** where they differ. It narrows the project to one job and records my answers to the open questions, with the checks I made. Change any answer you disagree with.

## The job

1. Read the number plate of the **front-facing vehicle** from the camera stream, with **high accuracy**. Rear-facing vehicles are ignored.
2. **Confirm** the vehicle with the backend (`vehicle-details`).
3. **Hand over** to the hardware controller system, which must answer HTTP 200.

That is all. If the backend does not confirm the vehicle, nothing is handed over.

## What is in scope now

| Area | Notes |
|---|---|
| The detection service | Evolved from the existing `anpr-detections` (document 13): front-vehicle detection, plate reading, voting, backend client, hand-over client |
| High accuracy | The accuracy programme below: ground truth, a better letter reader, voting, calibration, evaluation on a trusted test set |
| Data for accuracy | Footage, the device databases and their images, labeling, retraining |
| Kept requirements | Front-facing only; no hand-over when the backend is down (no cache); plate result in under 500 ms on the Orin Nano; strict typing; monorepo; Docker for every app that exists |
| Tests | Mock backend and mock hardware controller, an evaluation tool, a 5-day trial |

## What is parked

Nothing here is deleted. It is not worried about now, and the documents that describe it are marked.

| Parked | Documents |
|---|---|
| The 11 gates, camera onboarding, rollout across gates | 01, 02, 05, 07 |
| Barrier, traffic light, safety interlock, the controller's own changes, enclosure and heat | 05, 13 |
| Users, languages, a public dashboard (the training hub web app, including the Review page, is built and in use) | 07, 24 |
| Automatic training from a UI, canary and shadow rollout | 06 |
| Countries other than Oman | 11 |
| Central server design beyond what training needs | 02, 08 |

## What "high accuracy" means for this job

Two things are measured, because the backend narrows the possible vehicles:

1. **Read accuracy:** the full plate (digits and letters) is exactly right.
2. **Identification:** the vehicle the backend confirms is the vehicle in front of the camera. The number that matters most is the **wrong-vehicle hand-over rate**.

### Where we are (measured on the device databases, document 12)

| Part | Today |
|---|---|
| Digits agree with the backend | 84% (November), 91% (December) |
| Letters emitted and correct | Half the reads carry no letters; of those that do, about a third match |
| Full plate exactly equal to the backend's | 8 to 15% |

### Proposed targets (for you to sign off)

| Stage | When | Targets |
|---|---|---|
| 0. Baseline | Now | The figures above, measured properly on a human-checked set |
| 1. First retrain | After the letter reader is rebuilt on the bootstrap data | Digits 97% or better; letters 80% or better on accepted reads; wrong-vehicle hand-overs at most 0.5% |
| 2. Tuned | After voting and calibration | Full plate 95% or better on accepted reads; coverage 85% or better; wrong-vehicle at most 0.2% |
| 3. Goal | After the first weeks of live data | Full plate **99.5%** or better on accepted reads; coverage 90% or better; wrong-vehicle at most **0.1%** |

Stage 3 is a goal, not a promise: it depends on how much good data we collect. Also, a test set of 500 plates with **zero** errors only proves about 99.4% (the 95% upper bound on the error rate is roughly 3 divided by the number of plates), so proving 99.5% or better needs a test set of about 1,000 plates or more.

## The accuracy programme

Ordered by what the evidence says matters most.

1. **Find out the true letter accuracy first.** A person checks about 300 passes by looking at the plate image (the 250 database rows inside the footage window can be located in the video by timestamp, the rest from the device images). This answers a question the data cannot: **are the backend's letters the same as the letters on the plate?** If they are, the backend gives us free labels; if not, we label by eye. Until this is done, every letter figure is a hint, not a fact.
2. **Rebuild the letter reader.** The existing reader reads the letters weakly (about 11% Latin and 18% Arabic agreement on the records that kept the detail). Plate **width is not the cause**: the median plate is about 210 pixels wide and the accuracy is the same (31 to 39%) at 120 to 200+ pixels. So the fix is the model and its data, not a better camera. Read the one or two letters as a short sequence in **both scripts** from a straightened crop, train on **synthetic plates** (Oman fonts and layouts, with blur, glare and dirt) plus real labeled crops, and accept a letter only when the two scripts agree.
3. **Vote across frames.** A vehicle is in view for seconds, so there are many frames. The existing service picks one best crop; voting over several crops, weighted by confidence, removes most single-frame errors.
4. **Use the backend as a check, carefully.** The backend can only tell us a match type (document 13). I propose asking for one small addition: the backend also returns **how many vehicles matched** (`candidateCount`). If more than one matched, hold the vehicle; this removes the "same digits, different vehicle" risk without any model improvement.
5. **Calibrate and abstain.** Make the confidence mean what it says (check on the test set), and hold uncertain reads. A held vehicle is not an error: today 38% of detections had no backend plate and the driver used the kiosk, so a fallback already exists.
6. **Close the loop.** Every day's reads, backend answers and corrections become labeled data for the next retrain, gated by the same trusted test set (document 06, without the automation).

### What we hand over

We hand over the **backend-confirmed plate** (the registered vehicle number the backend returns), not the raw OCR text, and keep the raw read in the record. This is what the existing weighbridge already stores as the vehicle's plate, and it means the controller works with a real registered number.

## My answers to the open questions

Each answer was checked against the data or the code. "Changes if" says what would make me revise it.

| # | Question | My answer | Check made | Changes if |
|---|---|---|---|---|
| 1 | Trial rule, which device, stop rule | **5-day live trial on one device first: the WB01 inbound camera**, then the others. During the trial an **all-digits** match is accepted without agreeing letters, **matching what production does today**, so the trial adds no risk compared with now. 3 or 4 digit matches still hold. **Review every hand-over every day.** **Stop at once** (revert to the old pipeline) on any confirmed wrong-vehicle hand-over, a backend or hand-over failure rate above 5% for an hour, plate-result 95th percentile above 450 ms for an hour, or more than three restarts a day. Start the trial only after the service passes the bench tests against the mocks. | Only about **30 to 60 vehicles pass per day** across all four devices in recent weeks (5 to 61 over 19 November to 4 December, from the database counts), so reviewing **every** hand-over is a small daily job. Production already accepts digit-only matches. | You want observe-only instead; or the first day shows wrong-vehicle hand-overs |
| 2 | Images bucket and file naming | Devices upload to the **same bucket** (`tmsvideo`) under a **new folder `images/sohar/<device>/<date>/`**, **keeping the original file names** (they hold a timestamp, e.g. `20260927_095008_709471_3652_plate.jpg`). Our tools only read. For the 250 rows inside the footage window, cut the image from the video by timestamp, so they do not have to wait for the upload. The audit database is a bonus, not a requirement. | The database rows hold the original paths and names; the devices already upload recordings to this bucket. | The devices cannot write to the bucket |
| 3 | Threshold and sign-off | **You sign off**, from a table on the trusted test set that shows, for each threshold, the accepted accuracy, the coverage and the wrong-vehicle rate. Start from today's production values (digit confidence 0.85, suffix 0.90) and tune. The rule I propose: the lowest threshold where the accepted letter accuracy is at least 99% and the wrong-vehicle rate is at most 0.1%. | In the data, **even confidence of 0.8 and above gives only 52% correct letters**, so thresholds alone cannot fix the letters; the model has to improve. | The test set is too small to separate thresholds |
| 4 | Footage region and plan | The bucket is a **regional bucket in `asia-south1` (Mumbai), standard storage.** **Do not mine in the cloud.** Download only the files that overlap database detections first (about 250 passes, tens of GB), then a sample up to about 150 GB. At typical internet egress rates that is **tens of US dollars** (check the current price). | I read the bucket's location with a read-only call. | You want all 2.6 TB |
| 5 | Network | Parked. Assume the device can reach the backend and the controller, and design for uploads that retry later. | Not needed for the job | Devices cannot reach the backend reliably |
| 6 | Central server | Parked as a design. Needed only for training and storage: one NVIDIA machine, reached as today. Specs are not blocking. | Only training needs a GPU | The server is also to host services |
| 7 | Retention | Follow what production already does: **records 90 days**; crops 30 days unless chosen for training; training crops live with their dataset. Confirm with legal before go-live. | The existing production setting is 90 days | Legal advice differs |
| 8 | Users | Parked. No dashboard now; a labeler uses an open-source labeling tool and a reviewer uses a daily report. | Not needed for the job | A web app is wanted soon |
| 9 | Languages | Parked. English only. | Not needed for the job | A web app is wanted soon |
| 10 | Targets | The staged targets above. | A 500-plate test set can prove about 99.4% at best | You want other numbers |
| 11 | Camera access | Parked. Use the cameras as they are and the existing 4 MP footage. | The plates are already about 210 pixels wide | The camera changes |
| 12 | Dockerfiles now or later | **First step after approval** (phase 0), for every app that exists now. | You asked for Docker; the code is still approved first | You want them sooner |

## What I still need from you

1. **Approve or change the answers above**, especially the trial rule (1), the targets (10) and the images folder (2).
2. **The images:** please run `tools/upload_device_images.py` on each weighbridge device (steps in document 12). It uploads to the folder in answer 2.
3. **Optional but valuable:** can the backend add `candidateCount` to its reply (accuracy programme, step 4)?

## Changes to the other documents

- Documents 02, 05, 06, 07, 08, 11, 13 and 14 carry a scope note at the top saying which parts are parked.
- Document 10 has the focused roadmap.
- Document 12 has the new evidence (plate width, confidence calibration, daily volumes, bucket region).
- Documents 04 and 05 state what is handed over.
- Automatic promotion (document 26): off by default. When the hub switch `ANPR_AUTO_PROMOTE` is on, a plate finder run that beats the chosen model by twice the usual gain on at least 150 golden pictures becomes the chosen model. Releases stay a person's decision.
