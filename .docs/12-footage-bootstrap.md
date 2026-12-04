# 12. Footage bootstrap

Decision D16: the existing footage is the bootstrap dataset. It gives real Sohar data (real plates, real light, real dust and heat) before any new gate runs the system.

## What the bucket holds (inspected)

Read-only inspection with the supplied credentials. Nothing was downloaded except the file headers needed to read the video format.

| Property | Finding |
|---|---|
| Bucket and folder | Google Cloud Storage bucket `tmsvideo`, folder `recordings/sohar` (project `lh-jss`) |
| Layout | `recordings/sohar/<weighbridge>/<camera address>/<date>/<camera address>-<epoch seconds>-<sequence>.mp4` |
| Weighbridges and cameras | `wb01`: cameras 172.19.22.2 and 172.19.22.5. `wb02`: cameras 172.19.22.16 and 172.19.22.17. **These are the four cameras.** |
| Files | About 17,800 MP4 files |
| Size | About 2.6 TB in total, about 660 GB per camera |
| Dates | 19 November to 4 December 2026 (about 16 days) |
| Typical file | 60 to 140 MB, about 2 to 4.5 minutes in the samples checked (not a fixed length) |
| Video format | 2688 by 1520 pixels (4 MP), about 25 frames per second, about 4 Mbit/s. H.265 (HEVC) on three cameras and H.264 on one. |
| Access | Listing and reading worked with the service account in `.creds/`. The client asked for it to be used **for read-only purposes**, and the tools only list and read. |

The file name carries a Unix timestamp, so a file can be matched to events recorded by the existing systems at the same time.

## Important differences from the target gates

1. **Resolution:** the footage is 4 MP; the new gate camera (Hikvision DS-2CD2626G2T-IZS) is 2 MP (1920 by 1080). A plate has about 2.5 times fewer pixels at the gate. Training and the golden set must include **frames downscaled to 1080p** so the measured accuracy matches what the gates will see.
2. **Place:** the footage is from two weighbridges where trucks stop on a pad, not from the 11 gates where traffic moves slowly through. Plate positions, distance and angle will differ.
3. **Vehicle mix:** a weighbridge sees mostly trucks. The gates may see cars and pickups as well.
4. **Period:** 16 days in November and December; the hot season and dust storms are not covered.

## What other label sources exist

| Source | What it gives | Status |
|---|---|---|
| The production hardware controller databases (`anpr_detections.db`) from the four weighbridge devices | For each plate the production system accepted: the OCR text, the **backend plate**, a kiosk number, the time, the camera, and paths to saved images | **Received and inspected** in `.data/` (below) |
| The `anpr-detections` audit database | Sightings, outcomes and human labels | Not in `.data/`; ask whether it ran on those devices |
| Existing models | A plate detector, a truck-front detector, a digit reader and a suffix reader, usable as **teachers** to pre-label footage | In the repository; see the licence note in document 13 |

## What the device databases contain (inspected)

Read-only inspection of the four databases in `.data/` (`wb1-left`, `wb1-right`, `wb2-left`, `wb2-right`). No plate text is written in this document.

| Property | Finding |
|---|---|
| Automatic detections | **2,700** (wb1-right 2,107, wb2-right 542, wb1-left 44, wb2-left 7). A further 18 are manual entries. |
| Dates | 22 September to 4 December 2026. **495 detections fall inside the footage window** (19 November to 4 December): 329 at WB01 and 166 at WB02. |
| Fields | OCR plate text, the **backend plate**, a kiosk number, detector and OCR confidence, a bounding box, per-part OCR details (digits, Arabic and Latin suffix, confidences), cycle events (about 74,000 rows), and paths to saved photos |
| Backend answer | 1,676 detections (62%) have a backend plate. 1,024 have none, and 992 of those carry a kiosk number (the driver used the kiosk instead). |
| Images | **Not included.** The rows point to image files on the devices (about 15,000 photo references). The files themselves are still on the devices. |

### What they say about the existing OCR

These figures compare the OCR text with the backend plate. The backend plate is **not perfect truth**: the backend also matches on a few digits, so it may name a different vehicle. Treat them as a strong hint.

| Month | Backend-matched | OCR digits equal the backend's digits | OCR full plate equal the backend's |
|---|---|---|---|
| September | 171 | 1% | 0% |
| October | 862 | 51% | 9% |
| November | 548 | 84% | 15% |
| December (to the 4th) | 95 | 91% | 8% |

- The **digit reader has improved a lot** and now agrees with the backend about 85 to 90% of the time.
- The **letters (suffix) are the weak part.** In November and December, among reads whose digits match the backend, the OCR produced letters in about half (53%; the suffix is dropped when its confidence is low), and those letters matched the backend's letters only 32% of the time. In the 183 records that kept the raw suffix details, the Latin reading matched the backend's letters in about 11% and the Arabic reading in about 18%, and the two often disagree with each other. This is a small sample and the backend letters are not perfect truth, but the direction is clear.
- The weighbridge copes because the backend accepts digit-only matches. **A gate that opens only on a full-number match, or on all digits with agreeing letters (decision D19), will hold many vehicles until the letter reading improves.** The letters are therefore the first thing to measure and improve. This is the strongest reason for the dual-script cross-check in document 04.
- Backend plates are mostly 4 digits (about 87%) followed by two letters, and some have 3 or 5 digits or no letters.

### Is the letter problem caused by small plates? No.

Checked on the 875 recent rows where the OCR digits equal the backend's digits:

- The median plate box is about **210 pixels wide** (the 10th percentile is 156), already large.
- Letter accuracy barely changes with width: about 39% at 120 to 150 pixels, 31% at 150 to 200, and 34% above 200.
- It does not depend on the device either (29 to 35% across the four cameras).
- It rises with the suffix confidence, but slowly: **only 52% correct even at 0.8 and above**, and 24 to 26% between 0.4 and 0.8.

So the cause is the letter model and its training data, not resolution or distance. One caution: the backend's letters could differ from the letters on the plate, which is why the first task is a human check of about 300 passes (document 00).

### Volumes and the bucket

- Only about **30 to 60 vehicles pass per day** across the four devices in recent weeks, so the number of labeled plates grows slowly. Each pass has many frames, so labels can be spread across the frames of a pass, and synthetic plates must fill the gap for the letters.
- The footage bucket is a **regional bucket in `asia-south1` (Mumbai)**, standard storage, no versioning. Download only what is needed (document 00, answer 4).

### How much usable label data this gives

| Set | Rows | Inside the footage window |
|---|---|---|
| Backend plate present | 1,676 | 287 |
| OCR digits agree with the backend digits ("silver" labels) | 988 | 250 |
| Silver labels where the kiosk number also equals the backend plate | 986 | 250 |

The silver labels (digits confirmed by two sources, letters from the backend) are the best starting set. They still need a person to check the letters on a sample, because the letters come only from the backend. The 250 inside the footage window can be located in the video from their time stamps, which also solves the missing-images problem for those rows. The other rows need their image files copied from the devices.

## Still needed from the devices

The databases are in hand. To use them as labels we still need:

- The **saved images** they point to (plate crops and vehicle frames), at least for the silver labels, and the date range they cover. The client has confirmed they will reach the central server **through the cloud bucket and through the central server API**: bulk historic images by upload to the bucket, and new images by the edge's normal upload to the central API (document 02). The bucket folder and the file naming still have to be agreed. The original file names (they carry a timestamp) must be kept so each database row can be matched to its file.
- The `anpr-detections` audit database, if it ran on those devices.
- The device **clock offset and time zone**, to check that database times line up with the video file times.

They are copied to the central server only, over a secure channel, and handled as personal data (document 08). The `.data/` folder is excluded from version control.

### Uploading the device images

The script `tools/upload_device_images.py` is run **on each weighbridge device**. It reads the device's detections database read-only and uploads the plate crops and vehicle frames to `gs://tmsvideo/images/sohar/<device>/<date>/<original file name>`. It is safe to repeat (existing files are skipped, never overwritten) and never deletes or changes anything on the device. It reuses the credentials file the device already uses to upload recordings. The device labels are `wb1-left`, `wb1-right`, `wb2-left` and `wb2-right`, as in `.data/`. The images are small (the databases reference about 2,700 plate crops and 2,700 vehicle frames); the much larger entry, exit and top photos are only uploaded with `--include-photos`.

## Goals

1. Find out what the footage contains: gates, hours, vehicles, countries, front and rear views.
2. Build the first labeled dataset for the detector, orientation classes, plate-type classifier and OCR.
3. Build the first **golden set** (document 09) and a first baseline accuracy number, for the existing models and for the new ones.
4. Build a **replay set** of clips for shadow testing and regression tests.
5. Learn what the cameras deliver (sharpness, glare, night quality) to refine the camera settings in document 05.

## Step 1: Access, cost and privacy

- Use the existing service account key **for read-only access only**, as instructed by the client. A dedicated read-only account limited to this bucket remains a recommended later improvement (document 13); the tools never write, delete or change anything in the cloud project.
- **Do not copy all 2.6 TB.** Egress from cloud storage is charged per gigabyte and the total could reach several hundred US dollars; check the current rate. Instead:
  - First **list and measure** (done: counts, sizes and dates above).
  - Then **sample**: a few hours per camera per day, chosen to cover day, night and every weekday, and the hours when the existing systems recorded events. A first target of 100 to 200 GB is enough for the bootstrap.
  - If more is needed, run the mining on a **virtual machine in the same cloud region** as the bucket so the video does not leave it, and copy out only the crops and labels.
- Copy the sampled files to the **central server's object store** with the `footage-sync` job (document 14). Processing happens on the central server, never on personal machines.
- Record where each file came from so a label can always be traced back to its video and time.
- Confirm the retention and privacy rules for this footage before copying (document 08). It shows plates and possibly people.

## Step 2: Inventory

Produce a report, without any model, covering:

- Files and durations per camera, per day and per hour, so gaps are visible.
- A sample of frames from each camera, day and night, checking angle, zoom, glare and sharpness.
- Corrupt or empty files, and any change of camera position or zoom during the 16 days.
- The mix of H.265 and H.264, and the decode speed on the central server.
- The times when the existing systems recorded events, to choose which footage to sample first.

## Step 3: Mine candidate passes

1. Decode at a reduced rate (for example 5 frames per second) to keep compute small.
2. Run the existing truck-front model and a permissively licensed general vehicle detector to find vehicles, and track them into **vehicle passes**.
3. Keep a bounded number of frames per pass, choosing sharp, large, near-frontal frames.
4. Record the time, camera, track and a thumbnail for each pass.
5. Count passes per camera and hour. This is also the first measure of traffic and of the **country mix** (document 11).

## Step 4: Model-assisted labeling

1. The existing models and a **zero-shot, open-vocabulary detector** with an Apache-2.0 licence (for example Grounding DINO; the licence of the exact weights must be checked) propose vehicle and plate boxes.
2. A zero-shot model proposes front or rear for each vehicle. The existing truck-front model pre-labels front-facing trucks.
3. A person confirms or corrects each proposal. Until the review and labeling UI (sub-project 4) exists, use a permissively licensed open-source tool such as CVAT or Label Studio on the central server.
4. For plates, a person types the plate text and marks country, layout and colour class. Where the backend returned a **full-number match**, the text is pre-filled and only checked.
5. As soon as a first new detector is trained from these labels, it replaces the proposals and each round gets faster.

A labeling guide is written first, covering what counts as a plate, front versus rear, unreadable plates, and how to record the country.

## Step 5: Build the golden set and the training split

Splits are made to **prevent leakage**, because the same vehicle passes many times and frames of one pass look almost identical.

- Split by **time**: hold out whole days or hours for the golden set, never random frames.
- Split by **vehicle pass** and by **plate text**: all frames of one pass, and all passes of one plate, go to the same side.
- Make the golden set **stratified**: spread across cameras, hours (including night), weather and dust, and countries, with a deliberate over-sample of hard cases.
- Include **frames downscaled to 1080p** (and a smaller share at full 4 MP) so the measured accuracy reflects the real gate camera.
- Label each golden item **twice** by different people and resolve disagreements.
- Never train on the golden set, and never add auto-labeled items to it.

## Step 6: Outputs

| Output | Used for |
|---|---|
| Inventory report | Planning, sampling, camera settings, data gaps |
| Country and traffic mix report | The rollout order in document 11 |
| Dataset v0 | First detector, orientation and OCR training |
| Golden set v0 | First accuracy baseline, including the existing models |
| Replay set | Shadow testing and regression tests |
| Labeling guide | Consistent labels from every labeler |
| Findings about image quality | The camera setup recommendations in document 05 |
| Baseline report | How the existing models perform on the golden set at 4 MP and at 1080p |

## Risks and limits

- 16 days from one period may miss seasonal effects such as summer heat haze, dust storms and rain. The golden set and the continuous learning loop (document 06) must keep growing after go-live.
- Weighbridge footage is mostly trucks that stop; the gates will have moving cars and trucks, so the first gate data needs fast attention.
- The share of rear-facing vehicles depends on the camera angle. If these cameras rarely see rear views, the `vehicle_rear` class will be thin and needs samples from other gates.
- Rare countries and rare plate types will have few examples. They are handled by the unknown-format route and collected over time.
- Cloud egress cost and time (see step 1).
- Footage with people or private areas must be handled under the retention and privacy rules in document 08.
