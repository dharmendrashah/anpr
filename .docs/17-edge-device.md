# 17. The gate device (edge)

A small service in a container on the gate device. It watches the camera, finds the vehicle
nearest the camera, finds the plate on it, reads the plate, decides, and reports the decision and
the vehicle picture to the ANPR hub. The hub then shows how every gate performs, and the pictures
feed the labeling and training loop.

```
camera ─► truck-front detector ─► nearest vehicle only ─► plate detector (plate on that truck)
      ─► crop ─► digit reader ─► vote over the frames of one pass ─► decision
      ─► disk queue ─► hub: report, upload picture, confirm
```

## What one report contains

One report per **vehicle pass**, not per frame. A vehicle is in view for seconds, so frames are
gathered until it leaves (2 s with no vehicle), the reads are voted on, and the sharpest frame of
the winning read is the picture.

| Field | Meaning |
|---|---|
| `decision` | `read` (sure enough to use), `held` (a plate was seen but the read is unsure or contested, so a person should look), `no_plate` (a vehicle front but no plate found) |
| `digits`, `letters` | what was read. **Letters are empty for now**: the letter reader is not on the device yet |
| `ocr_confidence` | the reader's own sureness of the winning read. A split vote is capped at 0.5 so it is held |
| `frames_seen`, `agreeing_frames` | how many frames showed the vehicle and how many agreed on the read |
| `detections` | the vehicle front box and the plate box the device decided on |
| `vehicle_area`, `plate_sharpness`, `other_vehicles`, `latency_ms` | measurements for monitoring |
| `timings` | milliseconds for each step of the best frame (vehicle front, plate, reading), the backend call, and the total (frame work plus backend). A step that did not run is blank, not zero |
| `verification` | what the backend said about the read: `verified` (with match type, matched value, next action), `not_found`, `rejected`, `error` (with the reason), or `skipped` (with why) |
| `models` | the id of each model file the device ran (same ids as the hub's model list) |
| device id, gate | **given by the hub from the device's login**, never claimed by the device |

The device's read is a **hint, never a label**. When the picture is ingested the hub labels it
again with its own models, and plate text always comes from a person typing it (see document 16).

## Setting up a gate

1. **Register the device** on the dashboard, Gates page, "Add a gate device". Give an id
   (`gate-wb1-in`) and the gate name. The **token is shown once**: copy it. (A lost token is
   replaced with "New token", and the old one stops working at once.)
2. **Run the installer** on the gate machine:
   ```
   curl -fsSL https://anpr-hub-fjpq6txaga-el.a.run.app/install-edge.sh | sudo bash
   ```
   It checks for Docker and installs it if missing, then asks for: the hub address, the device id
   and token, the camera's name and RTSP address, whether it watches vehicles coming in or going
   out, how often to look at a frame, whether to check plates against the backend (and its address,
   weighbridge id and token), the software version, and a GitHub user name and token with
   `read:packages` (the image is private). It then checks the hub accepts the token **before
   changing anything**, writes the files, pulls the image, checks the configuration inside it, and
   starts the gate. Run it again at any time to change a value or move to a newer version: the
   earlier answers are offered as defaults (Enter keeps a saved secret).
3. Within a minute the **Gates page shows the device Online** and a message pops up on the
   dashboard with its gate, software version, model release and each model's id.

Files the installer writes under `/opt/anpr-edge`: `config.json`, `edge.env` (the tokens, mode
600), `compose.yml`, and `install.answers` (the saved answers, mode 600, secrets included, so a
re-run needs no retyping). Delete that file to forget them. Data lives in `/var/lib/anpr-edge`
(the queue of unsent events and the downloaded models).

On a plain computer (bench, laptop) the installer picks the CPU image (`X.Y.Z-cpu`) and skips the
GPU runtime. For scripting, set `ANPR_NONINTERACTIVE=1` and give every answer as a variable (see
the top of `apps/web/public/install-edge.sh`).

## Models: released on the hub, downloaded by the gate

The image holds **no models**. A gate asks the hub for the current **release** (a version-numbered
set of the vehicle-front finder, plate finder and plate digit reader) and downloads it with a
short-lived link per file. Every file is checked against the size and SHA-256 the hub published
before it is used. The new models are loaded next to the old ones and tried once on a blank
picture; only then does the gate switch to them, from the next frame on. No restart and no image
build.

- The hub tells the gate which release to run in every heartbeat (about every 30 s). When it
  differs, the gate downloads it in the background while it keeps working.
- A failed download, bad checksum or model that will not start leaves the **old models running**,
  is shown on the Gates page ("update to 1.2.0 failed: ... still running 1.1.0"), and is not
  retried for 30 minutes.
- A fresh device with no models waits for a release and says so in its log.
- The release on disk is used at start-up, so a gate that restarts while the hub is unreachable
  still works. The previous release is kept on disk.
- Withdrawing a release on the hub sends every gate back to the release before it.
- Every report records the release that judged it, so accuracy can be compared per release.
- Pinning: giving `models` (three file paths) in `config.json` fixes a device to those files and
  switches updating off. For bench work only.

**Releasing** (Releases page): "New release" bundles the *champion* of each task. Only champions
can be bundled, because becoming champion is what runs the promotion gate on the golden set. A
version must be higher than every earlier one; the page suggests the next. Creating makes a
draft; "Release" (with a second tap to confirm) offers it to every gate. Anyone with the
dashboard token can release or withdraw.

## Backend verification and timing

After a **confident** read (decision `read`) the device asks the backend's `vehicle-details`
endpoint about the plate and times the call. Held reads and passes with no plate are not sent;
they are recorded as `skipped` with the reason. The request id is the event id, so a retry after a
lost reply is the same request. The call never stops the gate: a timeout or an error is recorded
as `error` with the reason (5 s limit by default), and the report is still sent.

Switch it on by adding a `verification` block to `config.json` (see `config.example.json`) and
putting the backend token in `edge.env` as `ANPR_BACKEND_TOKEN`. Each camera has a `bound`
(`inbound` or `outbound`) that is sent with the plate. The installer **asks and defaults to yes**; a config with no `verification` block has it off.

**Note (decided by the client):** when the backend finds a match it writes a camera log, and
while the hardware controller also calls it (document 13, decision D25) there are two logs per
vehicle. This is accepted: the backend is used as a validator, and its result is shown on the hub.

The backend's answer is a **hint, never a label**. It is deliberately forgiving (three matching
digits count) and its plate numbers are not the truth. Only the match type, the matched value and
the next action are kept; the vehicle's gate entry (driver and so on) is dropped on the device.

On the **Gates** page, each vehicle opens a detail view: the picture with the vehicle and plate
boxes, one row per step with its time bar and what it found, the backend's verdict and the total.
Per gate, a table shows the average time of each step, the slowest total, and how many plates the
backend found, did not find, or could not answer. The models are warmed up at start, so the first
vehicle after a restart is not shown as slow.

## Video decoding

An RTSP camera is opened on the Jetson's **hardware decoder** (NVDEC, through GStreamer) when
OpenCV has GStreamer and `ffprobe` can tell the codec (H.264 or H.265). The pipeline keeps only the
newest frame, so a slow analysis never makes the stream back up. Otherwise the CPU decoder is used
and the log says so (`opened ... on the CPU decoder: slower, may lose frames`). A gate should show
`opened ... on the hardware decoder` in its log at start. FFmpeg's own per-frame messages are
silenced so the log stays readable. Passwords in camera addresses are masked in every log line.

## What happens when things go wrong

| Situation | Behaviour |
|---|---|
| The network or hub is down | Events and pictures wait in the device's disk queue (`/var/lib/anpr-edge/spool`, 2 GB by default) and are sent in order, with growing waits, when it returns. When the disk budget is exceeded the **oldest** events are dropped and counted in the log |
| A report is sent twice (a retry) | The hub ignores the second one: the event id is made by the device |
| The power goes out while saving | The event file is written last, by renaming, so a half-saved event is never sent |
| A camera stops sending | Its stream is reopened every 5 s for ever; the Gates page shows `no frames for N s` |
| A camera thread crashes | The service exits with an error and Docker restarts it |
| The token is wrong or the device is disabled | Nothing is lost; the device retries each minute. Re-enable it on the dashboard |
| The hub rejects an event as invalid | It is set aside in `spool/rejected/` with the reason, not retried for ever |
| The backend is slow, down, or refuses the login | The vehicle is still reported, with the backend step marked `error` and its time. The gate is not held up and other cameras keep being watched |
| The device clock is wrong (ahead) | The hub refuses events dated in the future, so the fault is noticed |

## How the reports are used

- **Monitoring** (Gates page): online or not, software and model versions, queue depth, camera
  status, and per gate the reads, held, no-plate, average sureness, shaky reads and speed.
- **Training**: each picture is stored at
  `gs://anpr-hub-lh-jss/images/edge/<device>/<date>/<time>_<read>_vehicle.jpg`, under the prefix the
  hub's ingest job already scans, so the usual import, labeling and review flow picks it up and
  the device read appears as the typing prefill.

## Status of this work (what is and is not verified)

Verified: all logic is unit tested (98 to 100% coverage of the edge code) with fakes for
detectors, reader, hub and network; the hub endpoints are tested; the real models were run on
real gate photos on a laptop CPU (about 60 ms a frame); the package installs and starts from
only its declared dependencies. **Against the live hub** (a bench device, since deleted): register,
heartbeat, three vehicle reports, signed picture upload and confirm all worked, the stored events
carried the gate from the device's login, and the pictures landed under `images/edge/`.

**Not yet verified**: the Jetson image build and run (needs the device or an arm64 build), a real
RTSP camera, the GPU path, and the installer on a clean machine with real Docker (it is tested
against stand-ins for docker and curl). Run the install on the bench device first.

## Known gaps

- The Gates page lists and counts events by their **capture time**, at most 14 days back. Photos
  replayed from long ago (a bench replay) are stored but do not show there.

- Letters are not read on the device (the old letter reader is only about 23% right).
- Backend verification and the hand-over to the hardware controller are not part of this service.
- A gate that processes frames slower than `gap_seconds` apart would split one vehicle into
  several passes; keep `gap_seconds` above the time between looked-at frames.


## Changing camera settings from the gate

The installer also puts the `anpr-camera` command on the gate (`/usr/local/bin/anpr-camera`, fetched from `<hub>/anpr-camera.sh`). It runs the tool inside the gate image, so it matches the gate's version.

    anpr-camera show  --camera 172.19.22.2 --camera 172.19.22.5
    anpr-camera diff  --camera 172.19.22.2 --profile night.json
    anpr-camera apply --camera 172.19.22.2 --profile night.json --only shutter
    anpr-camera undo  --camera 172.19.22.2 --file /camera-undo/<saved file>.json

The password is asked for (or taken from `ANPR_CAMERA_PASSWORD`). Old values are saved in `/var/lib/anpr-edge/camera-undo`. On a gate installed earlier, run `sudo curl -fsSL <hub>/anpr-camera.sh -o /usr/local/bin/anpr-camera && sudo chmod 755 /usr/local/bin/anpr-camera`, and update the image (version 1.0.2 or later).
