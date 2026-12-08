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
| `models` | the id of each model file the device ran (same ids as the hub's model list) |
| device id, gate | **given by the hub from the device's login**, never claimed by the device |

The device's read is a **hint, never a label**. When the picture is ingested the hub labels it
again with its own models, and plate text always comes from a person typing it (see document 16).

## Setting up a gate

1. **Register the device** on the dashboard, Gates page, "Add a gate device". Give an id
   (`gate-wb1-in`) and the gate name. The **token is shown once**: copy it. (A lost token is
   replaced with "New token", and the old one stops working at once.)
2. **Models.** Copy three files onto the device into `apps/edge/models/`:
   - `truck_front.pt`: from `gs://anpr-hub-lh-jss/models/truck_front/<champion id>/best.pt`
   - `plate.pt`: from `gs://anpr-hub-lh-jss/models/plate/<champion id>/best.pt`
   - `oman-lp-ocr-digit.pt`: the production digit reader from the old gate project
   The champion ids are on the dashboard's Training page. The device reports the id of the files
   it runs, so the Gates page shows which model each gate has.
3. **Config.** Copy `apps/edge/config.example.json` to `apps/edge/config.json` and set the device
   id, the hub URL and each camera's RTSP address. The token is **not** in this file.
4. **Secret.** Copy `apps/edge/edge.env.example` to `apps/edge/edge.env` (mode 600), paste the token.
5. **Image.** On a Jetson (arm64) copy `torchvision-0.20.0a0+afc54f7-cp310-cp310-linux_aarch64.whl`
   from the old project's `wheels/` folder into `apps/edge/wheels/`, then from `apps/edge/`:
   ```
   sudo mkdir -p /var/lib/anpr-edge && sudo chown 999:994 /var/lib/anpr-edge
   docker compose --env-file edge.env -f compose.edge.yml build edge
   docker compose --env-file edge.env -f compose.edge.yml run --rm edge --config /etc/anpr-edge/config.json --check
   docker compose --env-file edge.env -f compose.edge.yml up -d edge
   ```
   The `--check` step validates the config and the token without touching the camera.
6. Within a minute the Gates page shows the device **Online**, its models and each camera's status.

On a plain computer (bench, laptop) use the CPU image: `docker compose --profile cpu up edge-cpu`.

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
RTSP camera, and the GPU path. Run steps 1 to 6 on the bench device first. Models are copied by hand; the device does not yet download champions itself.

## Known gaps

- The Gates page lists and counts events by their **capture time**, at most 14 days back. Photos
  replayed from long ago (a bench replay) are stored but do not show there.

- Letters are not read on the device (the old letter reader is only about 23% right).
- Backend verification and the hand-over to the hardware controller are not part of this service.
- A gate that processes frames slower than `gap_seconds` apart would split one vehicle into
  several passes; keep `gap_seconds` above the time between looked-at frames.
