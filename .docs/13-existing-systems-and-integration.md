# 13. Existing systems and integration

> **Scope status (see document 00):** the backend contract, the hand-over to the hardware controller and the existing detection code are in scope. The controller's own changes and the hardware are parked.

This document records what already exists at JSS Sohar, what I found by reading it, and how the new design connects to it. Everything here comes from reading the existing repositories, the `.creds/` folder and the footage bucket. **I did not run any existing code, and I did not change any existing repository.** No secret value is written in these documents.

## What exists

| Item | Location | What it is |
|---|---|---|
| `anpr-detections` | `jss/anpr-detections` | A detect-only service for the Jetson Orin Nano. Reads RTSP, finds the best plate of each vehicle, reads it, and posts the candidate to the hardware controller. Already has a Docker image, a CI pipeline, an audit database and a command-line tool. |
| `anpr` (the **cycle box** or **hardware controller**) | `jss/anpr` | A FastAPI service on a Jetson at the weighbridge. Receives plate candidates, runs the weighbridge cycle state machine, calls the backend, and drives barriers, LED signs and audio. Runs under systemd, not Docker. |
| `backend` | `jss/backend` | The Node.js and TypeScript TMS backend (Express, Prisma, Zod). Exposes the `vehicle-details` camera endpoint used for verification. |
| Footage bucket | Google Cloud Storage bucket `tmsvideo`, project `lh-jss` | Recorded video from the weighbridge cameras. |
| Models | `anpr-detections/models` | Trained Oman plate and truck-front models, plus digit and suffix OCR models. |
| `.creds/` | this project | Credentials for the backend, the hardware controller, the bucket and the Google service account. Secret values are never copied into documents or code. |

## The site today: two weighbridges, not yet the 11 gates

The existing system runs at **two weighbridges** (WB01 and WB02), each with two cameras. These are the **four cameras** in the footage bucket. The 11-gate system in these documents is the next stage and has to fit around what is already running.

| Device | Address (site network) | Role |
|---|---|---|
| WB01 camera | 172.19.22.2 | Detect camera, inbound, pad side left |
| WB01 camera | 172.19.22.5 | Detect camera, outbound, pad side right |
| WB02 cameras | 172.19.22.16 and 172.19.22.17 | The other two recorded cameras |
| Other observer cameras | 172.19.22.3, .4, .6, .8 | Observers; not used for detection |
| ADAM Modbus I/O module | 172.19.22.7, port 502 | Relays for the boom barriers and inputs for pad position sensors |
| LED signs | 172.19.22.9 and 172.19.22.10 | Operator messages |
| Hardware controller (cycle box) | 172.19.22.11, port 8000 | Receives plate candidates and drives the hardware |
| Backend | Production: `tmsbackend.jindalsteel.om` (now in `.creds/backend.json`). The weighbridge configuration examples used `backend-staging.jindalsteel.om`. | Vehicle verification and trip data |

The cycle box also runs its own copy of the detection pipeline in its "cycle" role, and the standalone `anpr-detections` service is the planned replacement for detection (a "detect-only" role). The two are meant to run side by side during a shadow period.

## `anpr-detections`: what it already does

### Pipeline

1. RTSP capture on the Jetson hardware decoder (GStreamer) with an FFmpeg fallback.
2. **Vehicle detection and tracking** with a YOLO model that detects `truck_front`, tracked with ByteTrack. Only the **front of a truck** is detected, so rear-facing trucks are never selected. This already enforces the front-only rule for trucks.
3. **Plate detection** inside eligible vehicle crops, then a **best-plate trigger** that picks one crop per passage using plate size, sharpness and confidence.
4. A region of interest and size filters (minimum plate width and height, aspect ratio, region coverage).
5. **Two OCR models:** a CTC digit reader for the number and a separate suffix reader for the letters (pattern A, B, D, H, K, L, M, R, S, T, W, Y, one or two letters). The suffix is only added above a confidence threshold.
6. An **Oman plate policy** that normalises text and Arabic-Indic digits.
7. A candidate is built and posted to the hardware controller, with retries (three attempts) and then dropped.

### Operations

- One process, one CUDA context, one capture thread per camera, a serial inference worker with a newest-wins queue of size one. Failed deliveries are dropped, not replayed, so stale data is never sent.
- A local **audit database** (SQLite) records every sighting with an outcome reason, the delivery result, saved crops, labels and per-step timings. A command-line tool `detectctl` offers health checks, listing, statistics, labeling, accuracy reports, parity checks against production, export and pruning.
- An installer and a systemd service, plus a **Docker image** and compose file for the Jetson (NVIDIA runtime, L4T JetPack base image, log rotation).
- A Bitbucket pipeline that builds the **arm64 image** with QEMU on an x86 runner and pushes it to the Bitbucket container registry.
- About 295 tests passed when last recorded in its plan notes. Its own notes say the installer and the 24-hour soak test were **not yet verified on a Jetson**.

### Models in the repository

| File | Role |
|---|---|
| `truck_front_yolo26n_v1.pt` | Vehicle detector, class `truck_front` (nano-size model, about 5 MB) |
| `oman-lp.pt` (and earlier versions) | Plate detector |
| `oman-lp-ocr-digit.pt` | Digit OCR (about 11 MB) |
| `oman-lp-ocr-suffix.pt` | Suffix OCR (about 3 MB) |

### Gaps against the target design

| Target | Existing |
|---|---|
| Cars and other vehicles, not only trucks | Only `truck_front` |
| All Gulf countries | Oman only |
| Edge plate result in under 500 ms | Not measured in the notes; TensorRT engine export is planned but not confirmed |
| Backend verification by the edge | Done by the cycle box after hand-over |
| Central server, dashboard, review, training, model registry | None |
| Continuous learning and model rollout | None; models are baked into the image |
| Permissively licensed detector | Uses Ultralytics (see the licence note below) |
| Strict typing everywhere | Typed in places; no strict checker is configured |

## `anpr` (the hardware controller)

### Plate hand-over endpoint

`POST /api/auto-plate-detection`, authenticated with a token header. It **always answers HTTP 200**, even when it declines a plate, so that an automated sender never treats a normal refusal as a failure. The body says whether the plate was used.

| Request field | Notes |
|---|---|
| plate, camera id, camera bound (inbound or outbound), camera pad side (left or right) | Required |
| detector and OCR confidence, bounding box, OCR components, detection time | Optional |
| Plate crop and vehicle frame as base64 JPEG | Optional, best effort |

| Reply | Meaning |
|---|---|
| `ignored: false`, with detection id, plate, pad side, trip validity and kiosk number | Accepted, the entry flow has started |
| `ignored: true` with a reason | Declined: policy reject, pad occupied, busy, cooldown or duplicate, backend rejected, superseded, or manual mode (observe only) |
| HTTP 400 | Invalid JSON, a missing plate, or a pad side that does not start with left or right |

This matches your answer that the downstream server should receive **HTTP 200**.

### Hardware it drives

- **ADAM Modbus TCP module:** it pulses a relay for about two seconds to open a boom barrier. It is **fire and forget: there is no feedback on where the arm is.** Position inputs on the module belong to the weighbridge pad (is a truck on the pad), not to the barrier arm.
- **LED signs** over HTTP and an **audio** announcement system.
- A **state machine** (detecting, weighing, awaiting exit and so on), with timeouts, a cooldown after each cycle and a rule that blocks new detections while the pad is occupied.
- It **also calls the backend itself** (`vehicle-details`) with its own request id for every accepted plate, then decides "trip found" or "trip not found".

### Containerisation

Today the hardware controller runs under systemd on the weighbridge Jetson. For the gates it becomes its own container next to the edge runtime (decision D22). It needs the sound device, network access to the ADAM module and the LED signs, and no GPU once its detection is switched off (document 14).

## Backend vehicle verification (`vehicle-details`)

Read from the backend source.

### Request

`POST /api/tms/camera/vehicle-details`, JSON body, validated with Zod:

| Field | Rule |
|---|---|
| `id` | A UUID, unique for each request |
| `wb` | Weighbridge identifier, text |
| `vehicle` | Plate text |
| `confidence` | A number (the existing client sends 0 to 100) |
| `camera` | Camera identifier, text |
| `bound` | `inbound` or `outbound` |
| `timestamp` | An ISO date and time with an offset |

Authentication is a **bearer token** (the header `X-SAP-Token` is also accepted). The token is a secret kept in `.creds/` and is supplied to services through environment configuration.

### Behaviour

1. If a camera log with the same `id` already exists, the backend answers **409**.
2. It extracts the digits of the plate and searches **gate entries created in the last 24 hours that have not exited**, trying these matches in order: the full plate text, all the digits, the first four digits, the first three, the last four, the last three. The first hit wins. All matches use a "contains" comparison.
3. Not found gives **404** with the values it searched for. No digits gives **400**. Authentication problems give **401** or **403**. A server error gives **500**.
4. On a match it writes a camera log and answers **200** with `matchType`, `matchedValue`, `nextAction` (for example tare weight or gross weight, depending on the gate entry's process and weights) and `data` (the whole gate entry).

### What it does not return

It does **not** return a registered plate colour, category or country as separate fields. Whether the gate entry in `data` holds anything like that has not been checked.

### What this means for safety

The backend was built to **help a weighbridge operator**, so it is deliberately forgiving: a match on **only three digits** counts. That is fine when a person is watching, but it is **not strict enough to open a barrier unattended**. A misread, or a different vehicle that shares three digits with a vehicle inside the plant, would be accepted. So the gate must use `matchType`:

| `matchType` | Handling (confirmed, decision D19) |
|---|---|
| `FULL_VEHICLE_NUMBER` | Strong match; may open |
| `ALL_DIGITS` | Open only if the read confidence is high and the letters agree; otherwise hold for review |
| `FIRST_4_DIGITS`, `LAST_4_DIGITS`, `FIRST_3_DIGITS`, `LAST_3_DIGITS` | Never open on their own; hold for review |

The `id` uniqueness used to create a second issue: if the reply was lost after the backend had recorded the request, a retry with the same `id` got **409** and no verdict. **The client has confirmed that the backend now returns the first answer for a repeated `id`**, so retries with the same `id` are safe. The mock backend must reproduce this.

The credentials folder now holds the **production** address (`tmsbackend.jindalsteel.om`) and its token. The earlier weighbridge examples pointed at a staging server. Only the dedicated test environment may use staging, and the two never share a token.

## How the new design connects

The agreed flow, for each gate:

1. The edge runtime reads the plate (documents 04 and 05).
2. It asks the **backend** (`vehicle-details`), using the `wb` value saved on the device, and applies the match-type rules (full number opens; all digits opens only with a high-confidence read and agreeing letters, relaxed during the 5-day trial; 3 or 4 digits go to review).
3. Only when the backend verifies the vehicle does the edge hand the plate to the **hardware controller** running next to it as a separate container, which must answer **HTTP 200**. (Pre-verified in the target state; with the existing endpoint for now.)
4. The controller opens the barrier and runs its hardware actions.
5. If the backend is down, slow, or does not verify, **nothing is handed over** and the barrier stays closed (decision D18: no cache).

Decisions confirmed by the client:

- **Only the edge verifies** (D21). This is the target state; it needs the deferred controller change (D25).
- **The controller is the actuator at all 11 gates**, as a separate container and process (D22).
- **The `wb` value is entered by hand and saved on each edge device.** It is **informational**, used to label the device in records and documentation, and is not used to decide a match.
- The **production** backend address and token are now in `.creds/backend.json`. They are supplied to the services as per-environment secrets, never committed.

### Changes needed in the hardware controller (deferred)

**The client has asked to leave these changes for now (decision D25).** Until they are made, the edge hands plates to the existing endpoint unchanged, the controller repeats the backend check and writes its own camera log, and its weighbridge logic may decline some plates at a gate. This is a temporary state, recorded and accepted. When the work is taken up, the existing controller needs these changes, made in its own repository:

| Change | Why |
|---|---|
| Accept a **pre-verified** hand-over and skip its own backend call and camera log | Avoids two camera logs per vehicle and a second backend delay (D21) |
| A **gate mode** that switches off weighbridge-only logic: pad position sensors, the weighing wait, exit timing, the "pad occupied" block | A plain gate has no weighbridge pad |
| Run with **detection switched off** and no models loaded | The edge runtime does the detection; the controller must not use GPU memory |
| A **container image** with access to the audio device and the network paths to the ADAM module and LED signs | It is deployed as its own container (document 14) |
| Per-gate configuration: ADAM address and relay channels, LED sign addresses, audio presets, token | Each gate has its own hardware addresses |

## Reuse plan

| Existing piece | Plan |
|---|---|
| `anpr-detections` code | **The starting point of `apps/edge-runtime`.** Its capture, tracking, trigger, OCR, policy, audit and CLI modules are reused. It gains strict typing, the front/rear rule for all vehicles, the plate-type classifier, the verification client and the model updater. |
| Existing models | Used as the **baseline to beat** and as a **teacher** to pre-label footage (see the licence note). The production detector is trained on a permissively licensed architecture. |
| Oman plate policy and suffix rules | Reused as the first rule set (document 11). |
| Audit database and `detectctl` | Kept as the local record on the edge; its events feed the central tier. |
| Docker image and Bitbucket pipeline | Reused as the starting point for the edge image and arm64 builds (document 14). |
| Hardware controller `anpr` | Stays a **separate project**, becomes a container at each gate, and remains the actuator for the barrier, LED and audio. We integrate through its HTTP endpoint and request the changes listed above. |
| `backend` | Stays a separate system. We integrate through `vehicle-details` with the per-device `wb` value, and relies on it returning the first answer for a repeated `id` (confirmed). |

## Licence note on the existing code

The existing service and its models use **Ultralytics** (the `ultralytics` package, and YOLO26-family weights). Ultralytics code and weights are licensed AGPL-3.0 unless a commercial licence is bought. This does not stop the current in-house use, but it matters for the new product (decision D12). The plan is:

- Do **not** carry Ultralytics code or weights into the new production detector.
- Using the existing models **only to produce labels** for training a new model is a different question from shipping them. It still needs a quick review with legal advisers.
- Weights trained from the company's own labeled data on a permissive architecture are not subject to the Ultralytics licence.

## The credentials folder

`.creds/` holds four files. Their contents are not repeated here.

| File | Holds |
|---|---|
| `backend.json` | The backend verification address, its bearer token, and a sample request |
| `hardwarecontroller.json` | The hardware controller address, the name of the environment variable that carries its token, timeout and retry settings |
| `videoBucket.json` | The bucket name and folder prefix |
| `gcp.json` | A Google service account key for project `lh-jss` |

Findings and rules:

- **`.creds/` must be excluded from version control** (an ignore rule, and a check in CI that no file in it is tracked) and never copied into a container image.
- The service account in `gcp.json` is the project's **default Compute Engine account**. These accounts often have broad rights. The client asked for it to be used **for read-only purposes**, so the tools only list and read. A **dedicated read-only account** limited to this bucket is still the safer long-term choice.
- The backend file now holds the **production** address and token. Development and tests use the mock backend and never the production one. If a staging environment is used, it has its own token.
- Credentials reach containers through environment variables or Docker secrets mounted at run time.
- Any key pasted into a chat or a ticket is treated as exposed and rotated.

## Defects spotted in the existing code (for later)

- The Dockerfile sets `PYTHONUNBUFFERE=1`, which is a typo of `PYTHONUNBUFFERED`, so the setting has no effect.
- Model files are copied into the image, which conflicts with "models are data" (document 06). The new image takes models from a volume.
- The installer, the Jetson Docker build and the 24-hour soak test are noted as unverified on real hardware.
- The plan notes a JetPack mismatch: the README says 6.2 and the install scripts pin 6.1 wheels. The device report now shows Jetson Linux R36.5.2 (document 14 explains what that means for the image).
