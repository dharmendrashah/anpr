# 05. Edge gate runtime

> **Scope status (see document 00):** the **access decision, the backend check and the hand-over** are in scope. Hardware (barrier, traffic light, interlock, enclosure and heat), camera onboarding and the 11-gate operation are **parked**. What is handed over is the backend-confirmed plate.

Diagrams: draw.io page 4 (per-gate setup) and page 6 (500 ms budget).

## Hardware per gate

| Item | Role |
|---|---|
| Hikvision DS-2CD2626G2T-IZS camera | RTSP video, faces incoming traffic (details below) |
| NVIDIA Jetson Orin Nano, 8 GB (standard module) | Runs the whole pipeline, calls the backend, hands verified plates over, buffers data |
| Hardware controller | The existing "cycle box" service (document 13), running at **every gate as its own container and process** on the same Jetson (decision D22). It receives pre-verified plates and drives the barrier through an ADAM Modbus relay, plus LED signs and audio. |
| Boom barrier | Opens when the controller pulses its relay for about two seconds. **There is no feedback on the arm position.** |
| Traffic light and safety interlock | **Out of scope for the first release.** A different, separate system already running at the gates handles them and will be integrated later (decision D23). Nothing in the edge runtime or the hand-over depends on them. |

The Orin Nano has 8 GB of memory shared between CPU and GPU. The runtime budget for memory must leave room for the decoder, the detector and OCR engines, and the local buffer. Two model sets are held in memory only briefly during a model swap.

## Camera: Hikvision DS-2CD2626G2T-IZS

What the manufacturer's datasheet says, and what it means for ANPR:

| Property | Value | Consequence |
|---|---|---|
| Sensor and resolution | 1/2.8 inch CMOS, 2 MP, 1920 x 1080 | Plate pixel width limits the reading distance (below) |
| Streams | Main 25 or 30 fps at 1080p, sub-stream 640 x 360 or 640 x 480, optional third stream at 10 fps | Use the main stream for reading, and consider the third stream for lower load |
| Compression | H.264, H.265, with + variants | Prefer plain H.264 or H.265 (no "+" smart modes) and no B-frames to keep decode delay low |
| Lens | Motorised varifocal 2.8 to 12 mm, horizontal field of view 113 to 31 degrees | Zoom is adjustable remotely, so reading distance can be tuned per gate |
| Shutter | 1/3 s to 1/100,000 s | A fast shutter removes motion blur; vehicles are slow, so the main need is avoiding blur from vibration and low light |
| Dynamic range | 120 dB WDR, HLC and BLC | Helps with headlight glare and strong back light |
| Night | 850 nm infrared up to 60 m, low-light "DarkFighter" sensor | Reflective plates can overexpose under IR; exposure must be tuned |
| Interfaces | ONVIF (Profiles S, G, T), ISAPI, RTSP, one alarm input and one alarm output | ONVIF discovery and ISAPI configuration are available for onboarding (below) |
| Built-in analytics | Human and vehicle classification (AcuSense) | It does not read plates, so it is not a substitute for ANPR |

This is a general-purpose surveillance camera, not a dedicated ANPR camera. It can work well at a slow gate, but it needs careful setup.

### Reading distance rule of thumb

OCR needs a plate roughly **120 to 150 pixels wide**. A standard 520 mm plate on a 1080p frame is about 1780 divided by the distance in metres, in pixels, at the narrowest field of view (12 mm). That gives about 150 pixels at 12 m and 120 pixels at 15 m. At wider zoom the distance is shorter. The trigger zone and zoom are set per gate so the plate reaches that size in the zone where the vehicle is slowest.

### Settings to validate in the benchmark spike

- Exposure: fast shutter (the exact value is tuned on site), moderate gain, WDR on, and HLC or BLC tuned for headlights.
- Day and night: avoid frequent switching during a vehicle pass.
- IR: reduce or shape the IR output if plates overexpose; consider white-light supplement at night.
- Stream: main stream, H.264, no B-frames, short key-frame interval, constant frame rate, and the lowest buffering the camera allows.
- Sharpness and noise reduction: keep modest, since heavy noise reduction smears characters.

## What runs on the edge controller

| Component | Job |
|---|---|
| Pipeline worker | Decode, detect, track, orientation gate, plate-type classification, OCR, vote (document 04) |
| Verification client | Calls the backend `vehicle-details` API for each accepted read, with a timeout, and interprets the match type |
| Hand-over client | Posts a verified plate to the hardware controller and checks for HTTP 200 |
| Access policy | Decides, from the read and the backend answer, whether to hand over, hold or send to review |
| Local buffer | Stores events, crops, the audit database and the queue of data to upload, so nothing is lost when the link drops |
| Updater | Pulls verified models and config, swaps atomically, rolls back |
| Health reporter | Sends latency, temperature, disk, stream and service status to the central tier |

The edge does **not** talk to the barrier directly. Opening is the hardware controller's job.

## Access decision (decisions D13, D18 and D19)

### Flow for a front-facing vehicle

1. The pipeline produces an **accepted read**: confident, valid for its country and layout, letters in both scripts agree where shown, orientation front.
2. The verification client sends it to the **backend**. The request has a UUID (**kept the same for every retry of the same vehicle pass**), the **`wb` value saved on this device**, the camera, the direction (inbound or outbound), the plate text, the read confidence and the time (field list in document 13). The `wb` value is entered by hand and stored in the device's own configuration; it is **informational** (it labels the device in records) and does not decide the match.
3. The access policy checks the **match type** the backend returns:
   - `FULL_VEHICLE_NUMBER`: strong, may proceed.
   - `ALL_DIGITS`: proceeds only if the read confidence is above a high threshold and the letters agree; otherwise hold for review. The threshold is set per gate, starting from the value found in the benchmark spike.
   - `FIRST_4_DIGITS`, `LAST_4_DIGITS`, `FIRST_3_DIGITS`, `LAST_3_DIGITS`: never proceeds on its own; hold for review.
   These rules are **confirmed** (decision D19). During the **5-day trial** (decision D24, below) the letters condition on `ALL_DIGITS` is relaxed.
4. For a proceed result, the hand-over client posts the **backend-confirmed plate** (the registered vehicle number the backend returned; the raw read stays in the record) to the **hardware controller** on the same device. The controller replies HTTP 200 with a body that says whether it used the plate. **Until the controller is changed (decision D25), this uses the existing endpoint unchanged.**
5. The controller runs its cycle and pulses the barrier relay.
6. Anything else (no match, error, timeout, weak match, controller did not answer 200) leaves the barrier closed and the vehicle goes to review or manual handling.

### Outcomes

| Situation | Hand-over | Barrier | Other |
|---|---|---|---|
| Accepted read, strong backend match | Yes, controller answers 200 | Controller opens it | Event stored, with the backend reply |
| Accepted read, weak backend match | No | Stays closed | Sent to review or manual handling |
| Accepted read, backend says not found (404) | No | Stays closed | Sent to review or manual handling |
| Backend times out, errors or is unreachable | No | Stays closed | Queued for review; the gate is flagged if it repeats. **No cache (D18).** |
| Read not accepted (low confidence, invalid format, uncertain orientation) | No | Stays closed | Sent to review or manual handling |
| Rear-facing vehicle | No | No action | Audit record only |
| Hardware controller does not answer 200 after the retries | The plate is not lost; it goes to review | Not opened by us | Alert raised |
| Camera stream lost or runtime fault | No | Stays closed | Gate marked unhealthy, alert raised |

The controller itself may answer 200 and still decline the plate (for example the pad is busy or it is a duplicate). That is an **ignored** outcome, recorded with its reason, not an error.

### What the backend actually does (document 13)

- It looks for vehicles registered in the **last 24 hours** that have not exited, and matches on the full plate or on **as few as three digits** (the first or last three or four digits). That is helpful for a human at a weighbridge, but too loose to open a barrier on its own. This is why the match type rules above exist.
- **A repeated request `id` returns the first answer** (confirmed by the client). Retries after a lost reply are therefore safe: the edge reuses the same `id` for every retry of one vehicle pass, and uses a new `id` only for a new pass. (The earlier backend behaviour was a 409 with no answer; the mock backend must reproduce the new behaviour, and the client treats an unexpected 409 as "unknown".)
- The backend does not return a registered plate colour, category or country, so that cross-check is only possible if the gate entry data in the reply holds it.

### Pre-verified hand-over (target state, decisions D21 and D25)

**Status: deferred by the client.** The controller changes are not part of the current plan. Until they are made, the edge hands plates to the **existing endpoint unchanged**, and the controller **repeats the backend check and writes its own camera log**, so each vehicle gets two backend requests and two camera logs. This is accepted as a temporary state. The existing controller's weighbridge logic (pad occupied, busy, cooldown) may also decline a plate at a gate; the reply then says it was ignored, with the reason, and the edge records it.

The target state is that only the edge verifies. For that, the existing hardware controller needs a **small change for the gates**: accept a hand-over marked as already verified, **skip its own backend call and camera log**, and carry on with its hardware actions. The hand-over carries:

- The plate, the camera, the direction and the pad side, as today.
- A marker that the plate is **pre-verified**.
- The backend request `id`, the match type, the matched value and the backend's vehicle reference, so the controller can record them with its own cycle.
- The `wb` value, so the controller's records match the backend's.

At the weighbridges the controller keeps its current behaviour. The weighbridge-specific parts of the controller (pad occupied checks, weighing, exit timing) are not needed at a plain gate and must be switchable off (document 13).

### The 5-day trial (decision D24)

The letters are the weakest part of the current reading (document 12). So that the model can improve on real traffic, the client has agreed a **five-day trial period**, with the model running continuously and being improved from what it sees.

My reading of the agreement, to be confirmed:

- **During the trial:** a full-number match opens. An **all-digits match opens without requiring the letters to agree**, which is how the weighbridges behave today. Matches on only 3 or 4 digits still go to review.
- **Everything is recorded:** every read, every backend answer and every hand-over, including the letters read in each script, so the letters can be measured against what the backend returned.
- **Daily review:** each day the review queue is worked and the results are checked, including how often a digits-only opening later turned out to be a different vehicle.
- **After day five:** the letters condition (decision D19) comes back, or the trial is extended, depending on the measured letter accuracy. The decision and its evidence are recorded.
- **The model keeps running and learning** after the trial through the continuous-learning loop (document 06).

If the client meant observe-only instead (read and record, but hand nothing over), the same data is collected without opening anything on the system's say-so. This is open question 1 in document 10.

### The main safety risks

1. **A misread that matches another vehicle.** The backend accepts weak matches, so a wrong read can still verify. Mitigations: a high confidence threshold, the match-type rules, both scripts agreeing, holding for review when the second-best reading is also plausible, one verification per vehicle pass, and tracking the rate of verified-then-corrected reads in review (document 06).
2. **No barrier feedback from our side.** The relay pulse is fire and forget. The client has decided that traffic lights and the safety interlock are handled by a separate system, to be integrated later (D23), so this is an **accepted risk for the first release**. Software cannot remove it, and the release notes should say so.

## The 500 ms budget (decision D14)

**Definition:** the time from the **frame capture timestamp** to the **plate result being ready** on the edge. This covers detection, orientation, OCR and voting. The backend call that follows has its **own timeout** (planned default 1.5 seconds, configurable), because its speed depends on the other server and the network, not on the Orin Nano.

### Planning budget (edge only)

| Part | Estimate |
|---|---|
| Camera to decoded frame | about 100 ms |
| Waiting for 2 more frames at 15 fps (early exit once confident) | about 134 ms |
| Inference chain for one frame (preprocess, detect, track, orientation gate, plate type, OCR, vote) | about 55 ms |
| Result hand-off | about 5 ms |
| **Total** | **about 295 ms** |
| Safety margin | about 205 ms |

A hard deadline at **450 ms** produces the fail-safe result (no accepted read, so closed and red, to review).

### Where the estimates come from

Published benchmarks for the Orin Nano Super show a nano-sized detector at about 4.5 ms and a small one at about 6.9 ms per image at 640 pixels, model only, with TensorRT FP16. The standard Orin Nano is slower, so the plan assumes about 1.5 times those figures. The detector will be one of the permissively licensed models in document 04, not the one in those published figures, so the spike must measure the chosen model. A full pipeline written as a per-frame Python loop is much slower than the model alone (one measured case was about 36 ms per frame for a single model). These are estimates, not measurements on your hardware.

### How the design keeps to the budget

- **Never queue:** every stage has a queue of size one and always takes the latest frame. A slow moment loses frames instead of adding delay.
- **Low-latency stream:** hardware decode, no B-frames, a short key-frame interval and a one-frame buffer. Stream delay is the largest unknown.
- **Work only where it matters:** plate detection and OCR run on vehicles in a defined trigger zone, where the plate is large enough to read.
- **Single detector:** one inference per frame for vehicles and plates (decision D5).
- **TensorRT engines built ahead of time** on the bench Orin Nano and shipped to the gates. Nothing is built, trained or shadow-tested on a live gate.
- **Fixed power mode and clocks**, with temperature monitored.
- **Early-exit voting:** decide as soon as confidence passes the threshold, with a time box of about 3 frames or 250 ms.
- **Deadline timer** at 450 ms with a fail-safe result.
- **Auto-degrade:** if the 95th-percentile latency climbs, lower the analysis rate or input size before the budget is breached.
- **Backend call off the hot path:** verification runs on its own thread with its own timeout and never delays the next vehicle's detection.

### What very slow traffic changes

The vehicle stays in view for a long time, so far more than 3 frames are available. Voting is stronger and the early exit usually triggers quickly. Because the vehicle is slow, the time spent waiting for the backend reply is also less costly. The budget is not the main risk; stream decode delay, heat and the backend's response time are.

## Heat and enclosure (Sohar)

Summer ambient temperatures in Sohar are high, and a Jetson in a roadside cabinet in direct sun can throttle, which would raise latency. Requirements:

- A ventilated or actively cooled, sealed enclosure with a sun shield, rated for dust and spray.
- Temperature and throttling state reported to the dashboard, with an alert before throttling begins.
- The latency measurements in document 09 must include a **hot-soak test** at the highest realistic enclosure temperature.

## Offline behaviour

- Plate reading, orientation filtering and event recording continue with no network.
- **Opening needs the backend.** With no path to the backend API, nothing is handed over, so the barrier stays closed and vehicles are handled manually. There is **no cache** of earlier verifications (decision D18), because a cache could open for a vehicle that has since been revoked.
- Events and samples go into a **store-and-forward queue**: crops and metadata only (not video), priority ordered, with a disk cap. When the disk fills, high-confidence samples are evicted first and hard samples last.
- When the link returns, uploads resume in order, throttled so they do not disturb the live pipeline, and are idempotent so a retry never creates duplicates.
- The edge keeps its **last known-good model** and only swaps after a download passes its checksum.

## Health and monitoring

Each gate reports, at a regular interval:

- Per-stage latency (50th, 95th and 99th percentile) and the count of deadline misses.
- Verification call latency, timeouts, error rate and the mix of match types.
- Frame rate in, frames dropped, stream status.
- Device temperature, throttling, power mode, disk and memory use.
- Hand-over results (answered 200, ignored with a reason, or failed) and the hardware controller's reachability.
- Model version and config version.

The central tier raises alerts for missed heartbeats, latency creeping up, heat, a failing backend, an unreachable hardware controller, and a full disk.

## Camera onboarding (software discovery)

Cameras are already physically installed. The system helps connect them to gates:

1. Scan the network for IP cameras (ONVIF and RTSP discovery). The Hikvision cameras answer ONVIF discovery.
2. The operator picks a camera in the dashboard and assigns it to a gate.
3. The system verifies the stream, pulls a preview frame, and reports resolution, frame rate and measured stream delay.
4. The operator draws the **trigger zone** on the preview, and the system saves it with the gate configuration.
5. The system checks the camera settings listed above through ONVIF or ISAPI and flags values that hurt plate reading.
6. Ongoing health checks watch the stream, image quality and delay.

This belongs to sub-project 3 (document 10).
