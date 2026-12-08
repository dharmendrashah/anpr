# 18. Releases, rollout and the learning loop: plan

The goal: the highest possible plate recognition rate, reached by a loop that runs on real
traffic: devices judge every vehicle, people check the judgements, the checked data trains better
models, the hub releases them, and devices switch to them without a new Docker image.

```
gate device ──► report per vehicle (picture, boxes, read, timings, backend verdict)
     ▲                         │
     │ new released models     ▼
  hub release ◄── training ◄── people check: right or wrong, type the plate
```

## Stages (each is tested and pushed on its own)

| # | Stage | Result | Status |
|---|---|---|---|
| 1 | Per-vehicle report with step timings and the backend verdict; hub shows each vehicle and per-gate figures | The measurements the later stages need | **Done** (document 17) |
| 2 | **Releases.** A release is a named bundle `{truck_front, plate, plate_digits}` with a version (see below), release notes and a status `draft` / `released` / `withdrawn`. Created and released from the dashboard. Only trained models that pass the promotion gate can be bundled | One thing to roll out and roll back | Next |
| 3 | **Auto-update on the device.** The device asks the hub for the released bundle (with its heartbeat), downloads each file by a signed link, checks the SHA-256, loads the new models next to the old ones, runs a self-test, then switches between two passes of vehicles. A failed download or self-test keeps the old models and reports why | No image rebuild for a model change | After 2 |
| 4 | **Installer.** One script: checks for Docker and installs it if missing, asks for the hub address, the device token, the gate, the cameras and (optionally) the backend; writes `config.json` and `edge.env` (mode 600); pulls the image; starts it. Re-runnable (it shows the current values as defaults) | One command per gate | After 3 |
| 5 | **CI/CD.** On every green push to `main`: build the multi-architecture edge image, push it to the registry, tag it with the software version. A tag `edge-v1.2.3` makes a release of the software. The hub still deploys itself as today | Image and hub always match the code | With 4 |
| 6 | **Human validation.** On the vehicle detail view a person marks: plate found right or wrong, read right or wrong (typing the plate), backend verdict right or wrong. Checked vehicles feed the existing review, golden-set and training flow | The learning loop | After 3 |
| 7 | **Learning from errors.** Report per model version: exact-read rate on checked vehicles, the confidence at which reads are right, how often the backend agrees. Use it to choose what to train next and to raise or lower the read threshold | The rate improves, measurably | After 6 |

## Version naming

- **Software** (the container image): `MAJOR.MINOR.PATCH`, for example `1.4.2`. The image tag is the
  version; `latest` is never used by devices. Changes to the report format raise MINOR and keep
  older devices working until the hub says otherwise.
- **Model bundle (release)**: the same form, `1.4.0`, **independent of the software**. A new model
  set is a MINOR step; a re-release of the same models with a changed threshold is a PATCH; a
  change of the bundle's shape (a new task) is a MAJOR.
- **Each model** keeps its content id (`plate-3fe877059f`: the task and the first 10 characters of
  the file's SHA-1). A release lists the three ids, so any report can be traced to exact weights.
- A device reports `software 1.4.2 · models 1.4.0 · truck_front-… plate-… plate_digits-…`; the
  Gates page shows these and flags a device that is behind the released bundle.

## Decisions I need from you before stage 2 to 4

1. **Image registry.** The old project pushed to `crg.apkg.io/linqhaul/…`. Use that, GitHub's
   container registry (free, tied to this repository), or Google Artifact Registry in `lh-jss`? I
   recommend Artifact Registry in `lh-jss` (same cloud, `anpr-` naming, no new accounts), pulled
   with a per-device key, but a registry key for the devices is something you must hand out.
2. **Who may release.** Anyone with the dashboard token, or a second confirmation?
3. **Backend double-logging.** Whether to keep backend verification on in the gate service while the
   hardware controller also logs (see document 17).
4. **Digit reader in the hub.** The fine-tuned digit reader (80% against 71% on typed golden
   plates) needs a hub model slot (`plate_digits`) before it can be part of a release.

## Verification limits, stated up front

A Jetson image build, a real RTSP camera, the GPU path and the Docker installer on a clean machine
cannot be verified from this laptop. Each stage says what was verified and what was not.
