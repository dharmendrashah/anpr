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
| 2 | **Releases.** A named bundle `{truck_front, plate, plate_digits}` with a version, notes and a status `draft` / `released` / `withdrawn`, made and released from the dashboard (Releases page). Only champions can be bundled | One thing to roll out and roll back | **Done** |
| 3 | **Auto-update on the device.** Heartbeat names the release; the device downloads, checks SHA-256, tries the models, switches without a restart; a failure keeps the old models and is reported | No image rebuild for a model change | **Done** |
| 4 | **Installer.** `curl -fsSL <hub>/install-edge.sh \| sudo bash`: Docker check and install, interactive questions with saved defaults, hub and token check, registry login, pull, config check, start | One command per gate | **Done**, tested against stand-ins; not yet run on a real device |
| 5 | **CI/CD.** `edge-image` workflow: every push to `main` builds the CPU image and smoke-tests it; a tag `edge-vX.Y.Z` (after the version in code and installer match, on a commit that passed `ci`) publishes `ghcr.io/dharmendrashah/anpr-edge:X.Y.Z` (Jetson) and `:X.Y.Z-cpu`. The hub still deploys itself on every green push | Image and hub always match the code | **Written**; first run is the next push; publishing happens on the first tag |
| 6 | **Human validation.** On the vehicle detail view a person marks: plate found right or wrong, read right or wrong (typing the plate), backend verdict right or wrong. Checked vehicles feed the existing review, golden-set and training flow | The learning loop | Next |
| 7 | **Learning from errors.** Report per release: exact-read rate on checked vehicles, the confidence at which reads are right, how often the backend agrees. Use it to choose what to train next and to set the read threshold | The rate improves, measurably | After 6 |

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

## Decisions made

1. **Registry:** GitHub's container registry (`ghcr.io/dharmendrashah/anpr-edge`). The repository
   is private, so the image is private too: each gate pulls with a GitHub user name and a token
   with `read:packages`, which the installer asks for. Prefer a token that belongs to a machine
   user, not a person.
2. **Who may release:** anyone with the dashboard token. The safety is in the rules: only
   champions, higher versions only, and a draft goes stale if a model it contains is replaced.
3. **Digit reader:** it has its own hub task (`plate_digits`). The reader the gates ran before is
   the first champion; the fine-tuned reader passed the promotion gate (80% against 71% of digits
   exact on the same 150 golden plates) and is now champion.

## Still open

- Backend double logging (document 17): whether verification is switched on while the hardware
  controller also calls the backend.
- The plate finder candidate `plate-3fe877059f` (mAP50-95 0.537 against 0.256) is not promoted.

## Verification limits, stated up front

A Jetson image build, a real RTSP camera, the GPU path and the Docker installer on a clean machine
cannot be verified from this laptop. Each stage says what was verified and what was not.
