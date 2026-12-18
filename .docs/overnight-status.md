# Overnight status

Updated by whoever works on the repo last. Read `AGENTS.md` first.

## Mission

Step 1 is the **cloud training hub**: train the YOLO detector from the previous model and the existing data with **human or AI in the loop**, label in a dashboard, deploy on GCP Cloud Functions, with CI/CD.

## Decisions (from the client, 2026-12-04)

| # | Decision |
|---|---|
| U1 | Use Ultralytics YOLO and fine-tune from the previous model. This reverses D12; the AGPL question stays flagged for legal. Keep the trainer and detector behind interfaces. |
| U2 | GCP project `lh-jss`, new resources prefixed `anpr-` only, about USD 30 cap, spot GPUs, VMs delete themselves. Region `asia-south1`. |
| U3 | Push to `main` on `github.com/dharmendrashah/anpr`. CI/CD with GitHub Actions. |
| U4 | Work unattended overnight with wake-ups every 30 minutes until about 07:00 IST, then stop. |
| U6 | Urgent contact: WhatsApp via `tools/notify_human.py` (config in `.creds/notify.json`), only for blocking decisions, budget or security issues. Rules in `AGENTS.md`. |
| U5 | Engineering rules in `AGENTS.md`: SOLID, KISS, YAGNI, tests with every change, lessons-learned log. |

## Environment facts

- Laptop disk is nearly full (about 29 GB free): keep heavy data and training in the cloud.
- gcloud is logged in as the client's account on `lh-jss`. Billing is enabled. APIs enabled include Cloud Functions, Run, Build, Artifact Registry, Scheduler, Pub/Sub, Eventarc, Compute. Firestore and Secret Manager may need enabling.
- GPU quota in `asia-south1`: L4 16, T4 8, V100 8, A100 16.
- Existing, **do not touch**: backend service `jss-linqhaul`, VM `h-mdm`, Cloud SQL `jss-development-db`, buckets `tmsvideo` (read, plus the `images/` prefix the devices write to), `jss-qc`, `gcf-*`.
- Device images already uploaded to `gs://tmsvideo/images/sohar/`: wb1-right 3,039 files, wb2-right 1,084 files (still uploading; wb1-left and wb2-left not yet).
- Deep Learning VM image families: `common-cu129-ubuntu-2204-nvidia-580`, `pytorch-2-9-cu129-ubuntu-2204-nvidia-580`.
- Tools present: gcloud, docker (7.7 GB), node 25, pnpm, uv, python 3.11/3.13/3.14, gh (logged in as dharmendrashah).

## Plan

- [x] T0 Rules: `AGENTS.md`, `.docs/lessons-learned.md`, this file
- [x] T1 Python workspace + `packages/anpr-core` (pure domain with tests): boxes, YOLO label format, splits without leakage, triage, auto-accept rule, promotion gate. 80 tests, 100% coverage on core, ruff and mypy strict clean. Pushed (commit 11cbe6e); CI queued.
- [x] T2a `apps/ml` services: ingest, pre-label (auto-accept + audit), dataset export, Ultralytics adapter, registry and promotion, composite detector. 165 tests, 99% coverage, CI green. Smoke test on 22 real frames passed (CPU, 0.19 s/image): both previous models give correct boxes.
- [x] T2b Job records, `anpr-ml` CLI (register-baseline, enqueue, run-job, launch), VM launcher with zone and L4-to-T4 fallback, release script
- [x] T2c `packages/anpr-gcp`: GCS, Firestore, Compute and URL-signing adapters (fakes in CI, real-cloud contract test passed)
- [x] T3a GCP bootstrap (`infra/gcp/bootstrap.sh`, idempotent, run): bucket, Firestore db `anpr-hub`, service accounts, IAM, secrets. Images copied into the hub bucket.
- [~] T4 `apps/hub`: API, Flask adapter, static serving, Functions Framework handler. Tested (330+ Python tests). First deploy attempt failed (L15, fixed); second deploy in progress.
- [x] T5 `apps/web`: React/Vite/Tailwind dashboard: review queue with box editor (draw, move, resize, accept, unusable, golden), overview, training and models. 47 vitest tests. Types generated from the Python models (`tools/export_schema.py` + `pnpm gen:types`), staleness checked in CI.
- [x] T3b/T6 CI/CD: CI has python and web jobs; deploy workflow with Workload Identity Federation works (`infra/gcp/github_wif.sh`).
- [x] T7 Real end-to-end run: baselines registered, 2,643 frames ingested, pre-labelled, dataset built, plate model trained on a spot T4, registered as candidate. Still open: truck_front training, and a measured comparison (needs the golden set).
- [x] T8 Documentation: `.docs/15-training-hub-runbook.md` (as-built runbook), lessons L1-L18

## Running now

- Nothing. The wake-up job was removed at about 19:55 IST on 2026-12-04 because every planned task is done and the next step needs a human (see Open questions). No VMs are running.

Cloud jobs (T7):
- ingest `f2522fd80628`: succeeded (2,643 frames added, 1 unreadable image skipped), CPU VM e2-standard-4, about 4 minutes. VM deleted itself.
- prelabel attempts `7f6c43f8521f` and `6fd6b04b0591` failed in seconds on a missing OpenCV library (L13); VMs deleted themselves.
- prelabel `9cee8c9352a7`: succeeded in about 9 minutes on a spot T4 (`n1-standard-8`, `asia-south1-b`; the spot L4 had no capacity in `-a` or `-b`, see L12): 1,645 images auto-accepted (confidence >= 0.7), 998 proposed for human review, 0 failed. VM deleted itself.
- train `2369984e4472` (plate, 30 epochs, fine-tuned from the previous plate model, 1,398 train + 247 val images of AI-accepted labels): succeeded in about 9 minutes on a spot T4. Candidate model `plate-0a37db0b5c` registered. **Not promotable**: there is no human-reviewed golden set (gate says so). No metrics were measured against the previous model yet, because that needs the golden set.
- train `2acad44dae23` (truck_front, 30 epochs, batch 8, 960 px), started from the hub API: succeeded in about 19 minutes on a spot L4 (the hub SA launched it, so that permission path is proven). Candidate `truck_front-24567aa3d9`, not promotable (no golden set).
- ingest `b8126798872d` started from the hub API: 0 added, 2,643 existing (idempotent), 4 minutes on a CPU VM.
- Hub function `anpr-hub` deployed (Cloud Run URL https://anpr-hub-fjpq6txaga-el.a.run.app). Dashboard and API answer; GitHub Actions deploy workflow (WIF, no keys) now works: every green CI on `main` redeploys it (L17 and the IAM iterations are in the git log).

## Cloud resources created (ledger)

| Resource | Created | Est. cost | Delete when |
|---|---|---|---|
| Bucket `gs://anpr-hub-lh-jss` (asia-south1) | 2026-12-04 18:00 | ~USD 0.07/month (3.2 GB) | keep |
| Firestore database `anpr-hub` (asia-south1, free tier) | 2026-12-04 18:00 | ~0 | keep |
| Service accounts `anpr-hub-api`, `anpr-trainer` | 2026-12-04 18:00 | 0 | keep |
| Secrets `anpr-hub-api-token`, `anpr-ultralytics-api-key` | 2026-12-04 18:00 | ~0 | keep |
| Project IAM: conditional binding `roles/compute.instanceAdmin.v1` limited to `anpr-` instances for both service accounts. **Side effect: the project IAM policy format is now version 3.** | 2026-12-04 18:00 | 0 | remove with `gcloud projects remove-iam-policy-binding` if undone |

| Cloud Function `anpr-hub` (gen2, Cloud Run, max 2 instances, scale to zero) | 2026-12-04 18:40 | ~0 at this traffic | keep |
| WIF pool `anpr-github`, provider `anpr-github-oidc` (only `dharmendrashah/anpr` on `main`), SA `anpr-deployer`, custom role `anprFunctionUploader` | 2026-12-04 18:50 | 0 | keep |
| Worker VMs (all self-deleted): 1 x e2-standard-4 (4 min), 3 x n1-standard-8 + T4 (2 failed in seconds, 1 for about 9 min) | 2026-12-04 18:15-18:45 | about USD 0.10 | none left |

**Side effects outside the `anpr-` names (please review):** the deployer SA was given `roles/iam.serviceAccountUser` on the project's default compute service account (`835052777748-compute@developer.gserviceaccount.com`), because Cloud Functions gen2 builds run as that account. This is the only change to a pre-existing identity. Cloud Functions deploys also write build artefacts to the usual `gcf-v2-sources-*` bucket, as any function deploy does.

Estimated spend so far: about USD 1 (GPU VM time is under 1 hour in total; storage a few cents). Cap: USD 30. No VM is running. Cap: USD 30.

## Update 2026-12-05 (after the first human look at the review screen)

- **Problem found by the human:** the plate detector fired on kerb marks and lights, so most images showed several false green plate boxes. Measured on all 2,643 images: 980 plate boxes (550 images) were outside any truck front, 547 of them at 70% confidence or more, and 137 auto-accepted images carried one into the training set (L19).
- **Fix shipped:** a plate must have its centre on a truck front, otherwise it is dropped; one plate per truck is kept; an image is auto-accepted only when it has a truck and a plate on it (`front_rules.py`, `prelabel.py`). A data-only `tidy` job applied this to the stored labels (job run from the dashboard): 2,637 images checked, 962 changed, 341 auto-accepted images sent back to review, 329 queued images became clean enough to trust. Re-measured: 0 of 1,633 auto-accepted images have a plate off the truck; 2,203 images have exactly one plate.
- **Retrained:** plate model `plate-38eb6f2c05` on the cleaned labels (30 epochs, spot T4, about 9 minutes). Replaces `plate-0a37db0b5c`, which learned from the contaminated labels (kept as an old candidate; do not use). Still unmeasured and not promotable until a golden set exists. The truck_front candidate was not retrained.
- **Review screen:** each AI box shows its confidence; doubtful boxes (under 50% or a plate off the truck) are red, with a one-tap "Remove doubtful boxes".
- **Redesign:** the dashboard now uses shadcn/ui and Tailwind with a sidebar, and works on phones and laptops.
- **Speed:** the review page takes about 3 s per 20 images (was about 8 s) after giving the function a full CPU. Signing image links is still about 0.1 s each.
- Cost: about USD 1.5 in total so far. No VMs are running.

## Update 2026-12-05 evening: images without a vehicle front are rejected

Human request: reject entirely the vehicles whose front is not detected. Done in four places (L20): the pre-labeller and the tidy job set such images to `unusable` (shown in the "Rejected (no vehicle front)" queue, where a person can restore one by drawing the truck front); the API refuses to accept an image without a truck_front box (422); the review screen disables Accept and says why; the Overview shows the rejected count. Tidy run on the real data: 2,504 checked, 91 rejected (117 rejected in total with the human ones), none of the reviewed images touched. Two earlier-reviewed images without a truck front were sent back to the queue. At that moment: 1,633 auto-accepted, 736 to review, 162 reviewed, 0 golden.

## Update 2026-12-06: nearest vehicle only, and the motion-blur study

- Nearest-vehicle rule shipped (L21) in labelling, the tidy job, the API and the review screen. Tidy on the real data: 13 images changed (8 rejected as too far away, 2 recovered, 1 sent back to review). The truck_front model was not retrained for 13 changed images.
- Motion blur was measured, not fixed in software: see the runbook section "Which vehicle counts, and motion blur". Deblurring does not work; the fix is camera exposure and picking the best of several frames. No quality gate was built because the available sharpness scores are not reliable enough to reject images.
- Two slips recorded: the check script piped into `tail` hid a failure (L22), and a job launched during a deploy used the previous release.

## Update 2026-12-09: plate reader

Training from scratch does not work with this little text (all four OCR candidates read 0%); none is promoted, and a minimum score of 50% now guards the first promotion (L28). Fine-tuning the old digit reader works: digits on golden plates 71% to 80%, on never-seen plates 65% to 70% (L29). Weights stored as a candidate in the bucket; not in production. Details in document 16.

## Update 2026-12-09: the gate device (edge)

- Hub: edge endpoints are live (`apps/hub/src/anpr_hub/edge_api.py`): per-device token (only a hash is stored), heartbeat, idempotent event ingest, signed picture upload plus confirm, statistics, and the dashboard **Gates** page.
- Device: `apps/edge` (document 17). Pipeline, pass voting, disk queue, hub client with retry, service and CLI are tested; container files are `apps/edge/Dockerfile` (Jetson), `Dockerfile.cpu`, `compose.edge.yml`, `config.example.json`.
- Smoke test on 14 real gate photos with the old models on a laptop CPU: 9 vehicle passes, about 60 ms a frame. It found a real bug (L30, passes merged across a long gap), fixed with a regression test.
- Live hub check with a bench device (deleted afterwards): register, heartbeat, 3 reports, picture upload and confirm all worked.
- **Not verified**: the Jetson image build and run, a real RTSP camera, the GPU path. Models are copied onto the device by hand.
- Gaps: letters are not read on the device; backend verification and the controller hand-over are outside this service.

## Update 2026-12-09 (later): releases, auto-update, installer, CI/CD

- Releases (Releases page), device auto-update and the one-command installer (`<hub>/install-edge.sh`) are built and tested; digit readers are registered in the hub (`plate_digits-12d1aef102` old, now retired; `plate_digits-d5b45bfa1f` fine-tuned, champion after passing the gate).
- Live check with a bench device (deleted afterwards): a gate with no models downloaded release 1.0.0 from the hub, ran it, and switched to 1.1.0 about 2 s after it was released, with no restart. Releases 1.0.0 and 1.1.0 were test releases and are **withdrawn**; the next version to use is 1.2.0 or higher. Nothing is released now, so a new gate waits for the first real release.
- CI/CD: `edge-image` workflow builds and smoke-tests the CPU image on every push to `main` (this found L32). Publishing to `ghcr.io/dharmendrashah/anpr-edge` happens on a tag `edge-vX.Y.Z`; **no tag has been pushed yet**, so no image exists in the registry.
- Not verified: the Jetson (arm64) image build, a real camera, the installer on a real machine with real Docker, pulling from the private registry.

## Update 2026-12-09 (evening): the support workspace, stage 1

- Dashboard rebuilt around a route table (`apps/web/src/routes.tsx`): every page has a path, path parameters and its filters in the query string (`lib/urlState.ts`). A new page is one entry in the table.
- New pages: **Captures** (`/captures`, the work queue across all gates), **Gates** (`/gates`, one table row per gate), **Gate** (`/gates/:gateId/:tab?`: captures, performance, settings), **Capture** (`/captures/:eventId`, with previous and next that follow the filtered list), **Add a gate** (`/gates/new`). Review, Training and Releases keep their queue, job form and selected version in the address. Lists are tables, not cards.
- Hub: capture filters (view, gate, camera, decision, backend, plate, time, sort), tab counts, one-capture endpoint with neighbours, gate rename, and the "needs a look" rule in one place (`anpr_core.edge.look_reasons`: held, no plate, backend found no vehicle, vehicle far away, frames disagree).
- Decided with the client: a rear or side marked "not a front" becomes a background example for training; one person's check is enough; stages 1 and 2 first.
- **Not built yet (stage 2):** correcting a capture (boxes and plate) and adopting it into the training data. The capture page is read-only today. `CaptureReview` exists on events but nothing writes it.

## Open questions for the human

1. **Human review is the next step and only you can do it.** Open the dashboard, review the 998 "to review" images and the 159 audit images, and add about 200 varied reviewed images to the golden set. Until then no model can be promoted and the two candidates (`plate-0a37db0b5c`, `truck_front-24567aa3d9`) are unmeasured. Then re-run the two train jobs from the Training page.
2. **Ultralytics (AGPL) licence**: signed off by the owner on 11 Dec.
3. **IAM side effect to confirm**: the deployer service account has `serviceAccountUser` on the default compute service account (needed by Cloud Functions builds). Tell me if you would rather use a dedicated build account.
4. **Authentication** is one shared token for now. Do you want Google sign-in restricted to your company domain next?
5. **Camera and capture details needed for the blur problem**: camera model, current shutter/exposure time, frame rate, whether it can record a short video or a burst when a vehicle arrives, and what "frames get lost" means in practice (blurred frames, or no frame at all while the vehicle passes).
6. **Plate letters**: the production finding (letters weak, digits good) is not addressed by the detector hub; it needs the OCR work in document 04.

## Findings so far

- The previous models are two single-class detectors: plate (`oman-lp.pt`, 640 px, class `oman-license-plate`) and truck front (`truck_front_yolo26n_v1.pt`, 960 px). The OCR models are not YOLO.
- Uploaded images are full 4 MP frames (2688x1520) plus small plate crops (about 212x77). Detector training uses the frames; crops are for OCR later.
- Plate model on full frames: at 1280 px it finds a plate in 22/22 frames (21/22 at 640), median confidence 0.78 (0.71 at 640). Plates are small in a 4 MP frame. The edge model runs at 640, so a higher training size is a latency trade-off for the Jetson (decide later).
- Dashboard token: `gcloud secrets versions access latest --secret anpr-hub-api-token` (project lh-jss). The Ultralytics key is stored in Secret Manager `anpr-ultralytics-api-key`.

## Notes

- An end-to-end run tonight cannot include real human review, so the first candidate model is trained on AI-proposed labels. It is registered as a **candidate** and cannot be promoted until a human-reviewed golden set exists (the promotion gate enforces this).

## Video player (in progress)
- Done: hub finds and signs the `tmsvideo` files around a moment (`GET /api/edge/video`), per-camera video folder and clock nudge in the gate's Settings, player pages `/captures/:id/video` and `/watch/:gate/:camera?at=&nudge=`, "Watch video" in the capture list and the capture page.
- Not verified: the hub's own service account may not be allowed to read or sign `tmsvideo` (needs a real call after deploy; if refused, ask the human to approve a read-only grant). Chrome H.265 playback and the wb01 recorder clock offset (+5:30 assumed) need a check on a real capture.
- Not started: the "What went wrong?" cause field and the per-cause table on the Performance tab.

## Camera settings tool
- `anpr-camera show|diff|apply|undo` (apps/edge/src/anpr_edge/camera_settings.py) reads and changes the Uniview cameras' exposure, noise, sharpness and main-stream bitrate over LAPI. Login from `ANPR_CAMERA_USER` and `ANPR_CAMERA_PASSWORD`. Example profile: `apps/edge/camera-profile.night.example.json`.
- Verified on one real camera (172.19.22.2 through a tunnel): `show` and `diff` read correctly; a manual-mode write with shutter 250 and gain 40 was accepted, read back and restored exactly. `apply` and `undo` of the new tool itself were tested on a fake camera only.
- Not done: IR level (`/LAPI/V1.1/Channels/0/Image/LampCtrl`), camera clock (NTP path not supported on this firmware). Camera password was shared in chat and must be rotated.

## Camera control (hub-managed)
- Done and pushed: site settings (time zone and place per gate), camera setting versions on the hub, gate controller (reads every 300 s, applies with read-back and puts the old values back on failure), schedules, Cameras and camera pages (save, reset to v0, copy to other cameras, day and night templates), settings version and plate width on every capture, performance by version.
- Gate software 1.1.0 (changes) is publishing; 1.2.0 (schedules, version on captures, probe) is next. Gates need the installer re-run to update.
- Not verified on a real camera through the hub yet: apply, drift, schedules. The tool itself was verified on one camera earlier.
- Not built: zoom and focus, IR level, WDR, metering (waiting for the probe), factory image reset.

## Captures analytics
- Phase 1 (one shared capture filter, list filters for dates, version, release, backend outcomes) pushed. Phase 2 (aggregation and `GET /api/edge/analytics`) in build.
- Lifetime measurement, 10 Dec 2026: `edge_events` holds 348 captures, from 9 Dec 08:49 UTC to 10 Dec 13:02 UTC. A full read took 0.64 s. The 200,000 capture cap is about 575 times today's volume. Recheck when a gate runs all day for a month; the cap is one constant (`EVENT_CAP`).

## Friday 11 Dec build (model training plan, revision 10)
- Done and pushed: S0 tools (random sort with `seed`, exact intervals, volume reader keyed by device id); non-front pool counted (154 checked non-fronts, floor of 75 cleared); Audit view with blind typing; plates may have 1 to 7 digits (hub accepts it before any gate sends it); image fields (`event_id`, `captured_at`, `near_enough`, `not_front_kind`, `front_area`, `settings_version`, `exam`) with a backfill that has been applied to 526 images; `exam` field, `choose_exam`, `PUT /api/images/{id}/exam`, `POST /api/exam/sample`, exclusion in all four training tiers and a `leaks_exam()` guard in both exports; the plate data set now leaves out not-front images (L52).
- Nothing was sent to a gate. No exam images have been chosen yet: the sample endpoint is built but not called, because the exam is frozen at the first scorer run.
- Next (Sat 12): 20-plate dry run with a second typist, precision sample (200 passes, blind), 100-plate blind backend check, hard-cases filter, pool count at noon and 18:00. Sun 13: bulk kind, focus, far-front key, hints, exam filter, scorer first half.
- Answered by the owner: the weighbridge software's file-name times are local, and each gate's zone is its site setting on the hub. The 6-hour import window is no longer needed.
- Open: edge 1.6.0 (rear fix) and 1.7.0 (reader) are not started; the video page, wb01 time zone and camera IR/Defog mapping are still unverified.

## Friday 11 Dec, later
- Also pushed: the front scorer (`apps/ml/src/anpr_ml/front_scorer.py`, `tools/score_front.py`) and its rule `front_exam.py`; `seed` and `negative_repeat` for the front training job; bulk not-front with a kind; "Why look" filter; the not-front pool and exam size in the training tally.
- Nothing was run on a gate or on a GPU. The scorer has only been tested with fakes; its first real run needs the exam chosen (`POST /api/exam/sample`) and two weight files.
- Edge image tag not pushed: the edge changes since 1.5.0 (plate finder after front, front area in the frame log) wait for the rear fix so gates get one release.

## Fri 11 Dec, afternoon: GitHub Actions blocked (cleared by 07:53 UTC)
- Resolved: reruns passed. Edge 1.6.0 is published (`edge-v1.6.0`, 08:19 UTC). The text below is what happened.
- From about 07:36 UTC every workflow run is refused: "recent account payments have failed or your spending limit needs to be increased". Main CI, the hub deploy and the `edge-v1.6.0` image build all fail in 3 to 4 seconds. The owner was messaged on WhatsApp.
- Effect: the hub on Cloud Run stays on the last deploy (`chore: edge 1.6.0`); later commits (`dc7899e` is in it, `2b9ebec` sampler is not, and it needs no hub change) are not deployed. The edge 1.6.0 image is not published. Nothing reaches a gate without a press, so no gate is affected.
- When billing is fixed: `gh run rerun 48737662959` (the tag build), and check that the deploy runs for `main`.
- Local checks (`./scripts/check.sh`) still pass and are used before every push.
- New: `tools/sample_frames.py` (raw frames from gate video).

## Fri 11 Dec, evening: rear_side, edge 1.7.0, raw frames
- `fa42608`: `rear_side` class and veto (shared `accept_front`), rear-only review. Hub deployed.
- Edge 1.7.0 published (tag `edge-v1.7.0`, 11:41 UTC): the veto only. The 7-digit reader decoder (`digit_net`) is NOT in it: it needs the new reader weights and the parity test, so it waits. No gate has been updated; today's champion never emits `rear_side`, so the veto does nothing until a retrain.
- Raw frames: 390 random frames added (97 to 99 per gate). The pre-label job `35fbb11f80e0` (spot GPU, a few minutes, about USD 0.05) found a front in 3 of them: random moments are an empty gate (L54). Added `--near-events`, then 238 frames near gate passes (58 to 60 per gate), pre-label job `ecc18bed23ee`.
- Result of `ecc18bed23ee`: of 240 frames near passes, the champion found a front in 29 (12%), 211 none. Looking at 12 of the rejected ones, most are an empty gate or a vehicle too far to count (under 3% of the frame). So frames taken from video give about 32 candidates for `rear_side` in 630, not 300. The supply of near rears and sides is small. Other sources: the 154 reviewed not-front captures (17 marked rear, 9 side, 128 with no kind), and new gate captures with the rear kind. Open question for the owner: accept a smaller `rear_side` set (the exam non-front pool is what decides the veto, not the count of boxes), or sample many more frames.
- Training pool: 132 not-front pictures against the floor of 75 (tally on 11 Dec 16:40 Oman), 25 exam images.

## Fri 11 Dec, 19:50 Oman: first real Console diagnostics (gate-wb1-right)
- The command path works on a real gate: `nvpmodel -q` (15W), `top -b -n 1`, `docker stats --no-stream`, `docker ps` all came back done with exit 0. A refused line (`ps ...`) returned 126 "not on the allowed list" as designed.
- Heat cause: the box runs three PyTorch workloads, not one. `anpr-edge` (137% CPU, 0.9 GiB), `anpr-detections` (another app, 205% CPU, 0.9 GiB, up 2 days, 116 GB network in) and a third host process by user `itgo` (141% CPU, 1.0 GB, 4100 CPU minutes since boot). `gnome-shell` also uses 100% of a core. Load average 7.9 on 6 cores, swap 3.3 GB used, 385 MB free.
- Our container is about a third of the load. We do not touch the other apps. Heat and memory are for the owner to decide with the box's other owners (stop the desktop, move the other apps, or a fan/power mode).
- Gotcha: shell `curl | json.load` of a command result broke on control characters in the output; the helper that reads it must use a real JSON parser on the whole body (python `urllib`), as `ask.py` does.

## Review page rebuild (doc 24): build progress, 11 Dec

| Step | Commit | State |
|---|---|---|
| R0 stopwatch | `9f07e83` | Built. The baseline (30 images in `needs_plate` and 30 in `proposed`, typed by one named person) is NOT taken: needs a person on Tue 15. |
| R1a cache, rear-only golden fix | `7696ccb` | Built, deployed. |
| R1b counts, detail, filters | `488ea25` | Built, deployed. |
| R2a editor extracted | `17ede02` | Built, deployed. |
| R2b+R2c table and popup | `567d023`, `d2f6c15` | Built, pushed. Old page replaced (the old page is gone from `/review`; the table is the page). Hours were not timed. |
| R2d conflict check | `bc06e18` | Built, deployed: `expected_reviewed_at` on the save, 409 from the hub, a banner with Reload in the popup. |
| Popup guard, judge fixes | `d26e0a9`, `c69b58f`, `cfa50f6` | Built, deployed: Next, Previous and Escape do nothing while a save runs. |
| R3 plate-only layout, chip, exam read-only | `8baed56` and the judge fixes after it | Built. Judges (R3 / overall): comprehension 8.9 / 9.1, structural 8.8 / 9.0, inventive 9.1 / 9.0, design 8.8 / 9.0, codebase details 9.0 / 9.1, zoom-out 8.7 / 8.8, implementation readiness 9.0 / 9.1, style 8.0 / 8.7 (R3 average 8.8, overall 9.0). Fixed from them: layout chosen once per image, audit queue blind after a save, `e` before the plate picture loads, Ctrl/Meta in the field, hint only when Tab fills, many missing tests, plan wording. Not formatted with prettier (none in the repo). Hours not timed. Checked live later (see R5): the plate picture loaded once, then took 0 to 270 ms, which is the browser reusing it; not checked on a real phone. |
| R4 rear or side key | `58a9055` | Built, deployed. `r` and a button change a vehicle box between front and rear or side; a rear on a front is refused on the page as the hub does; a bare click no longer turns an AI box human; a rear-only save warns what it removes. Tests: `rear.test.ts`, `ReviewRear.test.tsx`, geometry, BoxEditor. The exporter and hub rules were already tested. |
| R5 phone and speed | | Checked live on 11 Dec with headless Chrome (390 and 1280 px, no horizontal scroll, plate-only popup fits a phone with Accept bar). Cold: the first plate picture took 2.7 to 4.4 s to load once, then 0 to 270 ms. After a Skip the next picture was already loaded (0 ms, 59 ms to show). List: first load 4 to 7 s cold (target 2.5 s missed, from the 25 signed links; later calls 0.15 to 0.5 s). Headless desktop Chrome on this Mac, one run each, no throttling; the 0.5 s was the first browser load including the page, the 0.15 s was the API call alone. The `PUT` review time and a real phone are NOT measured; nothing was saved during the check. Screenshots (390 px list and popup, 1280 px popup) are in `.docs/review-screens/`. |
| R5 still open | | NOT done: the timed 30 + 30 run and the pass bar (the baseline cannot be taken on the old page, it is gone; the owner decides, see the plan), the `PUT` time, a real phone, and the cold first picture (2.7 to 4.4 s) which is the largest dead time. |
| R4 and R5 judges (HEAD `8e36009`, R3 fixed / R4 / R5 / overall) | | comprehension 9.2 / 8.7 / 7.8 / 8.8, structural 9.2 / 8.5 / 6.0 / 8.9, design 9.2 / 8.7 / 6.8 / 8.9, style 9.0 / 8.6 / 6.0 / 8.8, codebase details 9.3 / 8.4 / 6.0 / 8.6, zoom-out 9.0 / 8.4 / 5.5 / 8.7, implementation readiness 9.4 / 8.9 / 6.8 / 9.1, inventive 9.2 / 8.7 / 6.8 / 8.8. Averages: R3 fixed 9.2, R4 8.6, R5 6.5, overall 8.8. R5 scores low only because the timed run is not done. Fixed after them: stale hint, armed note kept, class choice disarms, held key ignored, float drift on a zero move, chip focus only with a pointer, the info card moved last in the DOM, JSX formatted, constants and `EditableBox` defined once, many tests, lessons L61 and L62. The weekly human `rear_side` count is 0 (11 Dec); R4 hours not timed. |
| R6 bulk bar | | Not started (optional). |

Build judges (read only, all 8 reported; overall: comprehension 8.9, structural 8.9, codebase details 9.0, design 8.8, style 8.3, zoom-out 8.6, implementation readiness 9.1, inventive catalyst 8.9; average 8.8; style and zoom-out read a half-finished working tree and a later fix covers their blockers). First four: R0 / R1a / R1b / R2a / R2b+R2c): comprehension 8.9 overall (9.0 / 9.4 / 9.4 / 8.6 / 9.0), structural 8.9 (9.0 / 9.0 / 8.8 / 9.3 / 8.6), codebase details 9.0 (8.8 / 9.2 / 9.1 / 9.3 / 8.8), design 8.8 (9.0 / 8.8 / 9.0 / 9.0 / 8.6). Fixed from them: a drawn box was lost (L59), Enter on a focused button, "not found" shown for any error, stale message, `leavesQueue` for reviewed and golden, end of list, Skip and Cancel handling of the stopwatch, casts. Not fixed yet: the hub-side test gaps (every route over a seeded cache, shuffled order wrapper, 4,000 record case), `ImageQuery` in `client.ts` stays hand written (the wire form differs from the generated model), the plan text corrections.

Live timings (11 Dec). Before the link cache: list of 25 4.2 to 7.1 s (target 2.5 s missed), detail 0.6 to 3.6 s. After `CachedUrlSigner` (L60) was deployed: list of 25 cold 5.3 s (the first call in 15 minutes signs 25 links), then 0.15 s twice (target met); counts 0.13 s; detail 0.12 to 0.20 s; the same links come back on the second call (checked). Not measured: the `PUT` review time (it writes data, so it waits for a real save), the browser reuse of a picture, the cold list of a second page (the popup prefetches it). Web keeps links 10 minutes (`FRESH_MS`) so hub 15 plus web 10 stays under the 30 minute link life.

Still open from the judges: hub test gaps (every route over a seeded cache, shuffled order wrapper, 4,000 record case, exam image out of `needs_plate` through the hub), `ImageQuery` as one check for the hub, plan text corrections (prop list, `CachedUrlSigner`, helper names), the golden-background count, R2b hours, and the R0 baseline (needs a person).

## Model retrain, 11 Dec (all four, parallel)

| Model | Result | Champion | Outcome |
|---|---|---|---|
| plate (`plate-a3f4f476e5`) | mAP50-95 0.537, mAP50 0.924 on 201 golden | `plate-3fe877059f` 0.554 / 0.932 | Worse by 0.017. Gate refuses. Not promoted. |
| truck_front (`truck_front-46e4bf3ae4`, 60 epochs, 276 negative copies) | mAP50-95 0.928, mAP50 1.0 | `truck_front-34e7fa900e` 0.918 / 0.9997 | +0.009, but it has two classes and the champion one, so the gate refuses ("do not cover the same classes"). The `rear_side` number equals the `truck_front` number and is not a real measure: there are 0 human `rear_side` boxes and the golden set has none. Not promoted. |
| plate_digits (laptop fine-tune) | 76% exact on 150 golden plates | `plate_digits-d5b45bfa1f` 80% | Worse. Not registered. |
| plate_ocr (`plate_ocr-47188e9564`) | 0% exact, 10.7% digits, 9.3% letters | none | Unusable. |

Net: no model beats its champion, so accepted-read accuracy does not move from retraining alone. Not verified: nothing here ran on a gate, the exam is not decidable (0 near fronts typed), and no false-front measure exists for a two-class model. What would help is more typed plates and human `rear_side` boxes, which is what the review rebuild is for.

## Models, training and releases (plan 26), 12 Dec

Done and pushed: step 1 (model types list, per-type version numbers, `compare` verdict, `/api/model-types`, `/api/models/compare`), step 2 (`promoted_at`/`promoted_by`, put back in use, promote and put back refused while a run of that model is going), step 3 and 4 (Training page is a table of the four models plus Data jobs; `/training/<code>` model page with verdict, Promote, Put back in use, measures table and chart, Versions table, Train form; the hub refuses a `train` job for a model it does not train with a finder run).
Step 5 (Releases, pushed): a proposal banner (one click makes the draft; a stale draft is flagged and offers Rebuild draft, which sets it aside and makes the next minor version), a four-row table, and a real page at `/releases/<version>` (what changed against the release on the gates, how the gates did on it, Release with a second press, Withdraw, Discard). The hub refusal text says "only a chosen model can be released".
Step 6 (Overview, pushed): four tiles (name, version, score, Trained / Chosen / On the gates), a call-out for chosen but not released, a count on the Releases menu item; `Stats.champions` removed.
Step 7 (language pass, pushed): nav item and page title are "Models"; glossary has no champion or mAP; releases table shows "v3" not the model id; a test (`expectPlainWords`) fails on champion, retired, mAP, "in use" and raw code names on Training, model page, Releases, release page and Overview. "Put back in use" stays as the button name (the plan keeps it).
Step 8 (auto-promote, built, OFF): `TrainJobParams.auto_promote` (hub sets it only when `ANPR_AUTO_PROMOTE=1` and the model type allows it, so only the plate finder; left out of the job otherwise so an older worker still reads it). `train_handler` then calls `promote_if_better(..., by="run", config=AUTO_PROMOTE_GATE)` (twice the usual gain, at least 150 golden pictures), catches `KeyError` and `ValueError`, and writes `auto_promote: {promoted, reasons}` in the job result. The Training and model pages show it in one sentence. A person cannot set it per run. Not verified: a real run on a GPU worker. Before turning the switch on: deploy the worker image, then the owner reads one run's verdict on the model page.
Next: step 9 (re-measure on the current golden set, history chart, training curves).
Not verified: the live pages after deploy (needs `HUB_TOKEN` and a look), the CI result of the step 1 and 2 pushes.

## Todo (kept for later)
- Before any gate gets edge 1.7.0: run the champion through `tools/edge_replay.py` on a CPU and check it gives the same decisions as 1.6.0 (the class mapping in the detector setup has only unit tests). Then one canary gate (not the pilot gate, not the camera-test gate), the owner presses. Not started.
- Device agent (self-update, health, commands): plan in `.docs/23-device-agent-plan.md`. Owner said yes to all four decisions (11 Dec). Step A (hub report, health, Device tab) and step B (agent package `apps/agent`, `anpr-agent.pyz`, installer step) are built and deployed; the hub serves `/anpr-agent.pyz` and its `.sha256` (hash checked 11 Dec). 11 Dec evening: the agent was installed on `gate-wb1-right` (a Jetson; the first run found and fixed the thermal-file bug, L56) and a real update 1.5.0 to 1.6.0 went through there (real ghcr pull, real `--check`, real switch). The rollback and the daily image cleanup are still proved only on the Mac bench and by tests, not on a gate. The owner is installing the agent on the other three gates. Jetson readings (GPU load path, power mode, `throttled`) still to be recorded from a real `--print`. Step C (update state machine, Software page, `${ANPR_IMAGE}` installer change) is built and bench-tested on this Mac with real Docker and stand-in images (`tools/bench_agent_update.py`: pass, crash rollback, refused check, missing tag, no-models rollback, agent killed mid-verify; all six pass after fixing L55); not proved on a Jetson. Existing gates need one installer re-run before an update works. Allowed hours deferred. Step D (hub command queue, typed actions, read-only list, Console tab `/gates/<id>/console`) is built and tested with fakes and a real local shell, not yet run on a gate; a gate gets the new agent only when its installer is re-run (step E will make the agent update itself). Step E (agent self-update, console action `update_agent`, agent 0.2.0) is built and bench-tested with real `.pyz` builds and a restart loop (`tools/bench_agent_selfupdate.py`: good swap, failed check refused, crash loop undone, unreachable hub undone); not run on a gate or under systemd. Gates on agent 0.1.0 need the installer re-run once. Step F (signed commands, armed free shell, agent 0.3.0) is built and tested (stdlib RSA check against `cryptography`, hub signing and arming, shell masking, web arm UI) but OFF: it needs the owner to review it and run `infra/gcp/setup_command_signing.sh` after `gcloud auth login` (my login has expired), then commit the flag file. Gates get 0.3.0 through the Console "update agent" action. First real install waits until the pilot gate is stable and the owner presses it.

## Review page plan: judge scores (doc 24)

Eight judges, overall score per round, mean in the last row. Plan revision N is scored in round N.

| Judge | R1 | R2 | R3 | R4 | R5 | R6 | R7 | R8 | R9 | R10 | R11 | R12 | R13 |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| Comprehension | 7.4 | 8.6 | 9.0 | 9.3 | 9.4 | 9.6 | 9.6 | 9.7 | 9.7 | 9.7 | 9.7 | 9.7 | 9.8 |
| Inventive catalyst | 7.2 | 8.3 | 8.9 | 9.3 | 9.6 | 9.6 | 9.6 | 9.7 | 9.8 | 9.8 | 9.8 | 9.8 | 9.8 |
| Style | 6.8 | 8.2 | 8.9 | 9.3 | 9.4 | 9.4 | 9.4 | 9.5 | 9.5 | 9.6 | 9.6 | 9.7 | 9.7 |
| Codebase details | 6.4 | 8.1 | 8.7 | 9.0 | 9.3 | 9.5 | 9.4 | 9.3 | 9.5 | 9.5 | 9.6 | 9.6 | 9.5 |
| Implementation readiness | 5.8 | 7.3 | 8.6 | 9.0 | 9.1 | 9.4 | 9.4 | 9.5 | 9.5 | 9.5 | 9.5 | 9.5 | 9.5 |
| Zoom-out | 5.6 | 7.4 | 8.5 | 9.0 | 9.3 | 9.4 | 9.4 | 9.5 | 9.6 | 9.6 | 9.6 | 9.7 | 9.7 |
| Structural | 6.3 | 7.6 | 8.3 | 8.9 | 9.1 | 9.4 | 9.3 | 9.4 | 9.5 | 9.5 | 9.6 | 9.6 | 9.7 |
| Design | 5.8 | 7.6 | 8.3 | 8.8 | 9.0 | 9.1 | 9.2 | 9.4 | 9.5 | 9.6 | 9.6 | 9.7 | 9.8 |
| Mean | 6.4 | 7.9 | 8.65 | 9.1 | 9.3 | 9.4 | 9.4 | 9.5 | 9.6 | 9.6 | 9.6 | 9.7 | 9.7 |


Plan stopped at revision 13 (owner: stop at round 13). Revision 13 plus the last small fixes are on disk; no round 14 was scored. Decisions in section 0 await the owner.

## Merge and UX plan: judge scores (doc 25)

Eight judges, overall score per round. Plan revision N is scored in round N. Live figures in the plan could not be checked by the judges.

| Judge | R1 | R2 | R3 | R4 | R5 |
|---|---|---|---|---|---|
| Comprehension | 6.2 | 7.8 | 8.6 | 8.8 | 9.3 |
| Zoom-out | 6.0 | 7.8 | 8.3 | 8.7 | 9.0 |
| Codebase details | 6.4 | 7.8 | 8.2 | 8.8 | 9.3 |
| Style | 6.4 | 7.6 | 8.2 | 8.6 | 8.9 |
| Design | 5.5 | 7.0 | 8.2 | 8.7 | 9.1 |
| Structural | 5.8 | 7.3 | 8.3 | 8.8 | 9.0 |
| Implementation readiness | 6.4 | 7.3 | 8.0 | 8.5 | 8.8 |
| Inventive catalyst | 5.4 | 7.3 | 7.9 | 8.7 | 9.1 |
| Mean | 6.0 | 7.5 | 8.2 | 8.7 | 9.1 |

Revision 5 answers round 3 (D10 and gate mistakes, D9 re-score mechanism, the `_apply_review` split and write order, exam guard list, file list, hours 73, Replaced wording). Round 4 (mean 8.7): comprehension 8.8, zoom-out 8.7, inventive 8.7, design 8.7, style 8.6, code details 8.8, implementation readiness 8.5, structural 8.8. Revision 6 answers it.

Revision 7 answers round 5: the exam paired-test reasoning and `since`, the exam guard before any write, `ExamLocked` mapped at each call site, `CaptureReview.via` for the gate speed bar, the corrected-or-not-a-front count, the golden 409 while a reader champion exists, 76 hours.

Round 6 (revision 7): comprehension 9.5, zoom-out 9.3, code details 9.4, style 9.2, design 9.2, structural 9.2, implementation readiness 9.0, inventive 9.3, mean 9.3. The owner accepted the plan on Fri 11 Dec and stopped the rounds. Building in D1 order: P0 and P1a first. The round-6 corrections are listed in the status line of doc 25.

Build of doc 25 (Fri 11 Dec): P0 done (`58154a2`: glossary, job outcome sentences, Advanced group, plain model status). P1a done (`89b3b2d`: exam guard on all four routes, L63). P1b part 1 done (`bad97de`: `newest_training_job`, sample routes take only checks no run is known to have seen and skip pictures that touch the other set, golden top-up and golden toggle return 409 while a `plate_ocr` champion exists, tally uses the newest running or succeeded run's start). Next in P1b: `check_promotion` with findings and the reason beside Promote, corrected-or-not-a-front count, waiting from image records, `ModelView`; then P2 (Releases). Nothing deployed to a gate; the hub redeploys on each green push.

Build of doc 25, later on Sat 12 Dec: P1b done (`9e452f5`: `check_promotion` and the reason beside Promote, `corrected`/`checked_read` counts, waiting from image records, pool warning beside Start). P2 done except the track strip (`bf675e1`: "Pilot on one gate" form on fixtures, "To all gates" with its disabled reason, status words, gates running a release, `corrected`/`not_front`/`unreadable` and per-gate counts, hub refuses a pilot pin for an unknown gate, L64). P2 strip added (`next-step` line). The live pilot still cannot run until the exam can pass. Not verified on a real gate or phone. P3 to P5 wait for the Tue 15 baseline.

## Merge and UX plan: build state, 12 Dec

Built and pushed (each green): P0, P1a, P1b, P2 (Releases), P3 (the `/check` tab and the switch), P4 hub (`8876289`, one set of review rules for both doors; deployed, CI green), P4 web (`58093e5`).

P4 web as built: a training picture that has a gate capture now opens with the gate questions (front or not, rear/side/no vehicle, close enough), pre-answered only from a decision a person already made, starting from the device's boxes when no person drew any. Reject is hidden for such a picture (D10). A "The gate said" panel (device read, backend, plate width, timings, release, Gemini) is shown unless the view is blind or an exam picture. Keys Y N C F R S V K, left and right arrows. The golden warning asks before a change on either side. If the capture cannot be read, Save is off with a retry (L65). On the gate popup: exam pictures are read-only, keys 1 and 2 pick the box to draw, a key line is shown.

Not built, and said plainly:
- The two popups are not one component. `CaptureCheck` (gate side) and `ReviewEditor` (pictures side) share `CheckQuestions` and the rules in `lib/captureReview.ts`, but they remain two files. P5 did not delete `CaptureCheck`, `ReviewDialog` or `ReviewEditor`, because their tests are not moved to a replacement.
- The `b` key (history of 30 pictures) on the gate popup. The gate popup has left and right arrows only.
- The optional bulk Send back and Reject bar (R6), and P6 (a joined list).
- Doc names `/captures` and `/review` in older plans (20, 24); they redirect to `/check`, and the old plan documents were left as written.

Not verified:
- No before-and-after review time: the Tue 15 baseline was not taken, the owner chose to build first.
- Nothing was tried on a real phone or on a real gate. The hub behaviour after the P1b to P4 deploys was checked by tests and the CI run, not by hand on the live site.
- Suspected, not confirmed: on the gate popup, Enter pressed while the "Check this capture" toggle still has focus may also click the toggle. Existing tests pass, so a real browser should be tried once.

## Golden on the gate popup and automatic training, 12 Dec

- Gate popup: a checked capture has "Add to golden set" / "Remove from golden set" (`b2dc0a8`). It calls the same route as the pictures popup, so the same refusals apply (409 while a `plate_ocr` champion exists, not on an exam picture, a not-front has no button). Golden and exam pictures are never trained on.
- Automatic training: after a saved check (`PUT /api/images/{id}/review`, `PUT /api/edge/events/{id}/review`, `POST /api/edge/review-bulk`) the hub counts checked, non-golden, non-exam pictures that no run has seen. At 100 or more, and at least 24 hours after the last training start (a failed start counts), it starts one `train` job each for `plate` and `truck_front`. It looks at most every 5 minutes, so there is no timer and no Cloud Scheduler job. The readers (`plate_ocr`, `plate_digits`) are not started automatically.
- Defaults are mine; the owner gave no numbers. Change them with env vars `ANPR_AUTO_TRAIN_MIN` (0 switches it off) and `ANPR_AUTO_TRAIN_COOLDOWN_HOURS`. The Training page states the rule in use.
- It never promotes. A candidate still has to pass the gates and a person presses release. Spot GPUs only. One run costs cents, at most two runs a day, so the USD 30 cap is not at risk; the ledger will show it.
- Not verified: a live automatic start (needs 100 waiting checks and a deploy); the gate-popup path through the regex (only the pictures route is tested end to end through the hub).
- One joined list (P6) is NOT built. It needs a hub list that merges gate captures with the pictures that have no capture (about 3,700), with one filter set, one sort and one paging order over both stores. That is a new hub route and a new table, not a restyle, so it is its own phase (about 12 h). The Gate / Training pictures switch stays until then. Nothing was removed.

## One joined list, 12 Dec (P6 started)
- Hub: `GET /api/edge/check` (`check_api.py`, `anpr_core/check_list.py`, `1758bd1` and the commit after it). One row type for gate captures and for pictures that have no capture (a picture made from a capture is shown through the capture, not twice). One view set (needs a look, checked, corrected, audit, all), device, time, plate search, newest or oldest, one paging order over both. Gate-only filters or the random and least-sure orders leave pictures out; the picture-only `queue` and `rear` leave captures out; mixing them is a 422. Exam and audit plates are never returned or searched (tested).
- Web: the Check page default is now the joined table (`CheckAll.tsx`). A gate row opens the gate popup over the list. A picture row opens the picture list in its queue with the popup open. The "From the gate" and "Older pictures" tools (bulk bar, all gate filters, queues, pace stats, the 30-step history) are still there as the other two options of the same control, because they could not be joined without losing them.
- So the owner's "remove the Training pictures mode" is only partly done: the training pictures no longer need a separate visit to be seen, but the picture popup still opens in its own list. Prev and next inside a gate popup walk gate captures only.
- Not verified: the joined list against the real hub (about 4,000 pictures, speed of one read of both stores); a real phone.

## Digit reader trained in the hub, 12 Dec
- Job `train_digits`: `anpr_ml/handlers.py` (`train_digits_handler`), `digit_engine.py`, `torch_digits.py`; hub accepts it; the Training and model pages have a Train form for the Digit reader. Details are at the end of doc 26.
- `digit_net.py` moved into `anpr_ml`. The edge image is only built on a tag, so no gate changes. The next edge tag needs the Jetson load check first.
- Not verified: a real GPU run (the trainer was only run through a fake in CI), the match with the laptop numbers (80% / 70% unseen), the new reader on a Jetson.
- The worker VM installs `anpr-ml` from the release wheels; `deploy_hub.sh` builds and uploads them, so a run only works after the hub deploy of this commit.

## Digit and letter reader left as a trial, 12 Dec
- Owner's decision: leave `plate_ocr` as a trial and rely on the Digit reader. Reason and numbers are at the end of doc 26. The trial note on the pages now says the gates read plates with the Digit reader. Nothing else changed; no run was started.

## Rule from the owner (12 Dec): model quality only

No new hub features. Work only on what blocks or improves model quality: labelling, reviewing, deployment, training. Anything else waits.

## Front finder plan, 12 Dec (doc 28, v3 after five reviewers)

- Edge 1.8.0 (10% size rule, digit reader moved) is tagged and published; on no gate. Not verified on a Jetson.
- All 877 captures: 270 of 682 checked are "not a front"; no rear/side box exists. New: a pass seen in fewer than 5 frames is almost always a rear or side (5 frames keeps 40 of 270 not-fronts and 326 of 340 confirmed; the 10% rule keeps 69 and 287). Held on both halves of the data.
- Open for the owner: replace the 10% rule with 5 frames plus a 5% front (edge 1.9.0, trial on `gate-wb1-right`); judge the finder by the front exam plus a golden not-worse check; build the box tool and its fixes. Plan: `.docs/28-ignore-rear-and-side-plan.md`.
- Timing (12 Dec, all 877 captures): the three models take a median 213 ms per frame (90th percentile 327, 99.5% under 500 ms); backend median 860 ms. The answer for a pass comes after a 2 s wait for the vehicle to leave, so end to end it is about 5 s. Camera decode, save and upload time are not measured. See doc 28.
- Step 3 of doc 28 built (box tool, guards, review screen). Tool dry run: 159 pictures would get a proposed rear/side box. Not applied until the hub deploy is live and the screen is checked by eye on one picture. Owner approved: judge the finder by the front exam plus a golden not-worse check on shared classes (later code change).
- Edge 1.9.0 built (min_pass_frames 5, front minimum 5%); owner said yes to a trial on `gate-wb1-right` only. Not tagged or on any gate yet; 1.8.0 on none. Per frame the gate still runs plate finder and reader on a frame that has a vehicle (it cannot know the pass is short until it ends); only the event and the backend call are skipped.
- 12 Dec: `edge-v1.9.0` tagged after the hub deploy (image build running; not on any gate). Owner's time budget: 500 ms; read as work per frame (median 213 ms, 99.5% under 500 ms, met today). Ran `tools/propose_rear_boxes.py --apply`: 162 pictures now wait in `/review?queue=proposed` with a rear or side box (second run changed nothing). Not checked by eye on the review screen, only by tests.
- 12 Dec: front finder promotion rule built (`decide_front`): front exam passed against the chosen model, plus shared kinds not worse on golden. Not run on a real trained model; no two-class front finder exists yet. Owner started 1.9.0 update on a gate (confirmation of the gate state pending).
- 12 Dec 12:49 UTC: gates report 1.9.0 on gate-wb1-left, gate-wb1-right, gate-wb2-left (all online, cameras ok, queues 0); gate-wb2-right still 1.5.0. The trial is on three gates, not one, so the comparison is each gate before and after (updates finished about 12:40 to 12:49 UTC), plus gate-wb2-right as the untouched gate. Not yet measured: false-front share and backend-confirmed count per day after the update.
- 12 Dec: fair front exam, measured not applied. Added `splits.choose_front_exam` (picks by what the chosen finder keeps; one picture per truck; reviewed gate captures only; nothing near golden). Chosen finder run over all 280 not-front pictures and the 198 close-enough fronts (5% rule): keeps 176 of 280 not-fronts and 193 of 198 close fronts. Today it could fill: false fronts 27 (13 already in exam, 14 to add), rejected 33 (22 to add), near fronts only 72 of 160 (71 to add). The near-front shortage is the blocker: 1430 of 1739 reviewed fronts have no close-enough answer, and 71 of the 154 free ones are the same truck as a golden picture. Nothing was flagged as exam yet (the list freezes once and cannot grow). 66 of 162 proposed rear/side boxes were confirmed unedited by people; 97 non-front pictures still wait for a check and cannot enter the exam.
- 12 Dec: owner allowed the front exam and golden to share a truck. `choose_front_exam` no longer skips trucks near golden, and `place_records` keeps a golden picture golden when its truck is in the exam (before, it would have been pushed out of golden). With this the exam can reach false fronts 27, rejected 33, near fronts 128 of 160 (127 to add); about 32 more close-enough answers are needed. Cost: flagging them excludes about 526 checked fronts from training (they touch an exam truck); the negative pool stays at 141 (floor 75). Nothing flagged yet.

## 12 Dec: `/check` simplify, R1 shipped (07a101d)
- Plan v5 in `.docs/29-check-page-simplify-plan.md` (five review rounds, scores 7.5 at round 4, no hub change). R1 is live after the hub deploy: counts line "Fronts with no close-or-far answer: N" (about 132, 21 of them reference pictures), a "Close or far?" marker on rows, bulk button renamed. Lesson L73.
- Why the exam count did not move: the owner's 32 checks were mostly "not a front"; the fronts missing a close-or-far answer sat behind an unlinked filter. About 111 can be answered, about 70 expected "yes", 32 needed.
- Next: R2 runner for that queue (one tap per picture). Not verified: R1 in a browser by eye.

## 12 Dec: `/check` one-by-one pages, R2 and R3 built
- R2 `/check/run` (queue "missing": checked fronts with no close-or-far answer) pushed as `92bfa1a`. R3 `/check/run?run=new` (new gate captures: five answers, then the plate when close) built next. The old page has a "Check one by one" button and the "Fronts with no close-or-far answer" count opens R2.
- Both share one session (`useCheckSession` with a flow per queue in `checkFlows.ts`). A queue switch shows only when the other queue has work.
- Deviations from plan v5: no `item=` in the address (a reload resumes from the hub list); no "Ask the AI" button in the plate step (the gate read is offered, AI suggestion left to the full editor); audit (blind) captures are left out of the new queue; R4 (runner as the default for `/check`) is held until the owner has used R2 and R3.
- Not verified: any save against the live hub by writing (the browser pass used a read-only proxy, so only reads and layout were seen at 1280 and 360 px); undo of `near_enough` on the live hub (the hub code accepts null).
- Ask the owner to try `/check/run` and `/check/run?run=new`, answer the fronts list, and report how it feels.

## 12 Dec, evening: front finder run started
- Owner labelled many close or far pictures (near yes 259, no 197 in image records). Train job `57465719d832` (task `truck_front`, 50 epochs, spot GPU on `g2-standard-4`, asia-south1-b) started 17:26 UTC. A job cannot promote the model by itself; `truck_front` auto_promote is off.
- Exam count now (sim2): near fronts 127 of 160 the chosen model keeps (61 more not yet run through it), false fronts 14 of 25, rejected 22 of 30. The exam is not frozen yet. This run is judged by the golden "not worse" check only and cannot pass the front gate until the exam is frozen and passed.
- Not verified: how a two-class finder trains from the one-class chosen weights.

## 12 Dec, night: backend-confirmed pictures
- The "needs a look" view and its count leave out standalone pictures the backend confirmed and nobody checked (owner's yes). They show under "All" and in the Older pictures queues. Gate captures are unchanged on purpose: the new-captures runner (`/check/run?run=new`) needs them to collect close-or-far answers for the front exam.
- Update (owner's next instruction): gate captures the backend confirmed also leave "needs a look" (`look_reasons` returns nothing for them), so the view, its count and the new-captures runner (`/check/run?run=new`) show only captures the backend did not verify. Effect to watch: the runner no longer offers verified captures, which are mostly close fronts, so close-or-far answers for the front exam now come from the "no close-or-far answer" runner (`/check/run`) and from older checked fronts. Not verified on the live hub after deploy.

## 13 Dec: plan for "Passed by backend" on `/check`
- Owner asked for a page on `/check` listing captures the backend passed, with timings per capture and totals per model. Plan v2 in `.docs/30-passed-by-backend-plan.md`, reviewed by six EGM reviewers (scores 5.5 to 7). Nothing built; waiting for the owner's choice of size.
- This is an exception to the "no new hub functionality" rule, because the owner asked for it. No gate, training or release change; hub redeploy only.
- Not verified: the page on the live hub; hub read time near the 200 000 event cap; that `backend=found` and the popup query parser agree; the split of exact matches by plate finder release.
- Built (13 Dec): `anpr_core.passed` (summary logic), `GET /api/edge/passed` (admin, summary over every capture in the period, default 7 days like the list), and the "Passed by backend" side at `/check?side=passed`: totals over the whole period (models table with plate finder v7 style names, backend check, whole pass, partial and no-answer counts), then a captures table with step times, bold above the slowest 1 in 20. Hub redeploy only; no gate, edge, release or tag change.
- The popup on this page reads the one capture only (`neighbours=0`) and walks the rows on screen, so it does not scan the list on the hub.
- Still not verified live: the page itself, read time near the 200 000 event cap, the split of exact matches by plate finder release, and 360 px width (columns hide below the large breakpoint by class; no browser check).

## 13 Dec: why the plate finder score is 0.637 (read-only check, nothing changed)
- 0.637 is mAP50-95 of plate finder v7 on 282 golden pictures. Its mAP50 is 0.962: it finds the plate; the low number is box tightness.
- Plate finder training set (latest split): 747 person-drawn boxes, 196 not-a-front pictures with no box, 32 backend-confirmed boxes from the gate. The backend-confirmed boxes are a small part, so model-made labels are not the cause.
- On 193 golden pictures with 3 to 5 typed digits: finder found a plate on all 193. The digit reader gets 0.850 exact on the finder's box and 0.824 on the person's box. The finder is not what limits reading.
- In 50 of 193 (26%) the person's box is about 1.5 times the area of the finder's (8 to 12% further out on each edge); elsewhere the two match (median area ratio 0.99). Those 50 were mostly reviewed on 5 and 6 Dec, 34 of them drawn by hand with no proposal kept. On the IoU 0.5 to 0.75 pictures the person's box reads worse (0.64) than the finder's (0.79). So part of the low score is the golden set's own loose boxes from the first labelling days.
- Not done: how many TRAINING boxes are loose in the same way; whether the 29 misread plates are blur or reader errors. Fixing golden boxes changes the golden version, so old scores stop being comparable; needs the owner's yes.
- Caveat: the check ran the finder on the full stored frame (conf 0.25, imgsz 640, top box), not through the gate's front crop and best-frame choice.
- Follow-up (13 Dec): loose training boxes, the misreads, and the list to correct.
  - Training boxes: of 841 training and validation pictures with one person-drawn plate box, 131 (16%) are loose by the same test (person box at least 1.25 times the finder's area, overlap under 75%); 116 of those are in training. Measured with v7 on pictures it trained on, so this probably undercounts. Hand-drawn boxes are loose 28% of the time, boxes that started from an AI proposal 4%. By review day: 5 Dec 14%, 6 Dec 23%, 11 Dec 4%, 12 Dec 14%.
  - Misreads: the golden has 193 pictures with 3 to 5 typed digits. With the finder's box the reader is right on 164. One plate, 1575, is 9 of the 193 and the reader gets 0 of 9 (it reads 1375). Without it exact is 0.891. Plate 5543 is 21 of the 193 (read right 20). The golden has 109 different plates for 193 pictures, so it is lopsided.
  - Of the 29 misreads (my reading of the pictures, not exact): 2 have a typed plate that looks wrong (733 for a plate showing 713; 3423 for 3422), 1 has a finder box that cuts the plate, about 10 are blurred, dark or very small, and about 16 are clear and misread (5 of them the 1575 plate).
  - List for people to correct: `.docs/31-golden-boxes-to-correct.md` (53 loose boxes, 23 where person and finder disagree, 2 typed plates to recheck, 2 pictures with two plate boxes). Nothing was changed on the hub. Not tried: that an edited golden picture stays golden on the live hub.

## 13 Dec: golden plate boxes replaced with the finder's box (owner's decision)
- The owner chose to replace oversized golden plate boxes with plate finder v7's box (not drawn by a person, so this golden version is partly model-made; read scores on it with that in mind). 45 of the 53 loose golden pictures were saved through the hub review API (`PUT /api/images/<id>/review`), with plate text, plate-unreadable and the front box unchanged. All 283 stay golden; none is an exam picture. Old and new boxes: `.docs/31-golden-boxes-before.json` (to undo, write the `old` box back).
- Left for a person: 4 where v7's box was much narrower than the person's (425bb820, 6b683d34, cda59c3c, e4028a4c), 4 with no usable finder box, plus lists B, C, D in `.docs/31-golden-boxes-to-correct.md`.
- Several of v7's boxes stop after the digits and cut off the Arabic half. I did not check each one by eye.
- Re-scored on this golden version `3bf841ae45cb` (283 pictures), run locally on CPU, stored scores on the hub NOT updated (the next train job re-measures the chosen model): v7 mAP50-95 0.754 (was 0.637), v5 0.749 (was 0.554), v9 0.730, v8 0.699, v10 0.691. v7's gain over the other models is small, so the model-made boxes did not give it a big edge.
- Update (13 Dec): the owner was editing 23 other golden pictures in the check page at the same time (19:25 to 19:31 UTC), so the golden version moved from `3bf841ae45cb` to `0ff264266aea`. All 7 plate finder records were re-measured on `0ff264266aea` (local CPU) and the scores saved to the hub so the Models page is current: v7 0.760, v5 0.753, v9 0.734, v6 0.717, v8 0.704, v10 0.695, v1 0.305. Any further golden edit changes the version again; the next plate training job re-measures the chosen model. The digit reader's stored score is on its own golden version and was not re-measured.

## 13 Dec: why the digit reader is not 100% (read-only check)
- Chosen digit reader `plate_digits-d5b45bfa1f`, measured locally on the current golden (193 plates with 3 to 5 typed digits): exact 0.850 (the hub's stored 0.82 is on an older golden version). Validation 0.932 (103), training 0.894 (518). It does not fit its own training plates.
- 29 golden errors: 24 same length (18 with one wrong digit), 5 wrong length. 9 are 5 read as 3, mostly plate 1575 (9 pictures, 0 right). Blurriest third of golden 0.74 exact, the rest 0.89 to 0.92. 5-digit plates: 0 of 5 on golden, 0.51 on training (only 45 in training). 3-digit 0.78. 23 of the 29 errors are plates not in training; 68 of 193 golden pictures have a plate also in training.
- Typed text is sometimes wrong: of 18 confident disagreements I looked at, about 5 typed texts look wrong and about 11 are reader errors (my reading). List: `.docs/32-digit-labels-to-recheck.md`. Nothing changed.
- The golden set is lopsided (108 plates for 193 pictures; 5543 is 21) and harder than live traffic.

## 13 Dec: digit reader starts runs by itself (owner request)
- `plate_digits` now has `auto_train` true. When the finders' rule fires (100 waiting checked pictures or backend-confirmed captures, 24 h apart) the hub also starts a digit reader run with the default settings. It never chooses itself (no `auto_promote` in its job, `auto_promote` false in the model type). A person promotes and releases.
- Per-plate cap for backend-confirmed passes raised from 3 to 8. Measured on the live records: 30 usable at cap 3, 31 at cap 8, so the cap was not the limit. The limit is the rule that leaves out passes whose digits match a golden or validation plate; without it there would be 71. Not changed: removing it would let a new reader score higher on golden for plates it has seen, so the gate could not be trusted. Needs a separate live test set first (decision for the owner).
- "Prefer hard passes" not built: the backend confirms a pass only when it matches the gate's own read exactly, so no record holds a read the backend corrected.

## 13 Dec: hold-out relaxed, live test added (owner decision)
- A backend-confirmed pass is now used for digit reader training even when its digits match a golden or validation plate. Pictures that are golden, exam, typed or unreadable are still left out. The device-read pretraining pool (`weak`) keeps its golden-digits rule.
- Live test: the newest fifth of the untyped confirmed passes (at most 60, by capture time) are never trained on. The run scores the candidate and the chosen reader on them (`live_exact`; `chosen_live_exact` in the job result, `live_*` fields on the reader's score). The gate for the digit reader needs at least 30 such passes, the same passes for both readers, and a live score no lower than the chosen one. The pool today is 71 passes, so the set is about 14: no digit candidate can be promoted until about 150 untyped confirmed passes exist.
- Measured: the chosen reader reads 71 of 71 of those passes exactly, so the live test only guards against a reader that got worse. The backend confirms a pass only when it equals the gate's read (L80).
- Not verified: a real digit run on the new data set (no GPU run yet).

## 13 Dec: hold-out relaxed for the vehicle front finder and the plate finder (owner decision)
- `place_records` no longer leaves out a picture that only touches a golden picture. Only golden pictures stay out, and the exam keeps its full hold-out. Before this, 733 of 4286 pictures were left out for touching golden. Of those, only the checked ones (plate finder) or all with labels (front finder) now join training or validation. Validation is still split by vehicle.
- Golden is now partly seen by training for these two finders (L81). Plate finder auto-promote relies on golden and has no exam; the front finder is also judged by the front exam.
- Not verified: no training run on the new data yet; the effect on scores is unmeasured.

## 13 Dec: edge 1.10.0 asks the backend about every read (built, not tagged)
- Every pass with digits is a read and is sent to the backend, whatever its confidence (the confidence is in the request). A pass with no digits is still not asked. A back or side (fewer than 5 frames) still gets no event and no call.
- The config keys `read_confidence`, `min_agreeing_frames`, `blurry_below`, `blurry_confidence` still load but no longer hold a read back. `contested_share` still caps a split vote's confidence.
- Plan: tag `edge-v1.10.0` only after the hub deploy and the owner's yes, and install on `gate-wb1-left` only. After a day compare that gate's backend pass share and not-found share with the other 1.9.0 gates.
- Not verified: how the backend treats a 50% read (a wrong match to another truck is not counted as confirmed, because the digits must equal ours). Nothing runs on a gate yet.

## 13 Dec (later): baseline, night settings, loose plate boxes, training batch results
- Plate finder: 116 training pictures with a plate box far bigger than the plate are marked `plate_box_loose` on the hub (new `ImageRecord` field, commit `28a0888`, CI and deploy green). The plate finder leaves them out (`left_out["loose_plate_box"]`); the front finder and the digit reader still use them. A review save clears the mark. Ids: `.docs/35-loose-plate-box-ids.json`. Not yet seen in a real training run: the next plate run should show `loose_plate_box: 116` in its left-out counts. Golden and exam pictures are never left out by this.
- Baseline pass share and night camera settings: `.docs/35-baseline-and-night-settings.md` (read-only). 1138 passes since 9 Dec, 58% of passes with digits passed by backend. Night plate sharpness rises with every camera settings family (0.46, 0.63, 0.76, 1.17, 1.55); family E (day/night fixed to day) has only one night of data.
- Edge 1.10.0 is running on three gates (wb1-left from 10:54 Oman, wb1-right 11:07, wb02-left 12:30), not one as planned. Only gate-wb2-right is on 1.5.0. Who or what moved the other two is not known. 1.10.0 has 12 passes so far, all daytime; too few to judge.
- 13 Dec training batch: plate run `53ea5a7d0a82` 0.7495 against 0.760, refused. Front run `2b6e0c052d38` candidate `truck_front-b2115ca0df` 0.8809 on golden `4a94f58eb8bb`, not promoted. Digit run `3d08b460c790` candidate v5 refused: live set 27 passes, rule needs 30. Live set is 29 now (149 confirmed untyped passes); the next digit run needs one more pass.
- Not verified: the new left-out count in a real run, whether a gate keeps behaving with 1.10.0 over days, what the camera `day_night` setting does.

## 14 Dec: controller handover built (edge 1.11.0, not tagged)
- New: per-gate hardware controller setting on the hub (address, token, side, on/off), pulled by the gate; after a backend confirmation the gate calls the controller. Details and limits: `.docs/36-controller-handover.md`.
- Not tagged. Plan: push, wait for the hub deploy, then tag `edge-v1.11.0` only after the owner's yes; install on ONE gate first. The setting is off until someone saves it on the hub, so a gate on 1.11.0 does nothing new until then.
- Not verified: any real call to the controller (it answers 409 for every call, S3 fault), `handover` thread on a Jetson.
- Night shutter schedule on all four cameras (doc 35 section 6): compare after about 16 Dec.


## 14 Dec (later): controller retries until the truck leaves, per-pass record (edge 1.12.0, not tagged)
- Owner request after vehicle 155 on `gate-wb1-left` got 30 s of 409. The gate now sends again every 2 s while the vehicle is still detected, until 202 (400/401 still stop). Each pass records sent / refused / not sent with the reason. Details: `.docs/36-controller-handover.md`.
- Not verified: against the real controller; the Jetson; the per-pass answer reaching the hub after a gate restart (it is lost).
- Seen: a pass closes only when the truck leaves (2 s gap) or after 10 s in view, so a truck that stops for under 10 s is handed over after it has gone and gets one try. Worth deciding whether to hand over earlier.
- Not tagged. Hub first, then ask the owner, then ONE gate (`gate-wb1-right`). 1.11.0 is on all four gates (it was marked stable by someone else).

## 14 Dec: OCR by plate colour

Analysis in `.docs/37-ocr-by-plate-colour.md`. Green plates pass the backend 12% of the time (33 passes); washed-out plates at night about 36%. No change shipped yet. Waiting on the owner's yes for the plan (colour and polarity augmentation, balanced sampling of rare plates, typed green and night plates, per-group gate check).

## 14 Dec (later): early hand-over and OCR training changes

- Edge 1.13.0: on a gate with the controller on, a pass still open is asked of the backend once two frames agree, and a confirmed plate goes to the controller then (doc 36). Not verified live; the controller still answered 409 earlier. Tag `edge-v1.13.0` only after the hub deploy, one gate first, owner's yes.
- Digit reader: rare plate kinds get more training turns, colour channel swap and light/dark swap augmentation, per-colour scores and a per-colour release rule (doc 37). Nothing trained yet with the new settings. Waiting for the live set to reach 30 passes, then one run.
- Owner will add typed plates (step 2), which is what makes green measurable.
- 14 Dec 15:10 UTC: digit run `fe238a5526c1` started on a spot `g2-standard-4` (asia-south1-b), live set 60 plates. Estimated cost under USD 1; deletes itself. Check on finish: the candidate has `by_group` scores (proves the new code ran), whether it clears the digit gate, and which live passes it misses. Not promoted by the job. Edge `edge-v1.13.0` tag pushed after the hub deploy; no gate runs it yet (stable is still 1.12.0).

## 14 Dec (evening): golden page and golden range

- `/golden` page built (`4c8ea2e`): scores per model and per part, list, popup, remove, top-up. Not checked on live data. Per-picture scores per model do not exist; they need saved answers per run.
- Range of the golden set counted in `.docs/38-golden-range.md`: 61% red, 93% four digits, green 3, blurry 5. Proposal of 29 plates to add, NOT applied. At least two of the 29 have a typed text that looks wrong in the picture, so a second person must type them blind first.
- 26 typed plates (no blurry) added to the golden set on the owner's yes. Older scores no longer compare; the next run rescoring the chosen model on the new set is the real comparison. Typed text of existing golden plates with no letters may be missing letters (see doc 38).

## 14 Dec (night): per-version "Measure again" and "Choose" on the model page

- Owner request. Each row of the Versions table (`/training/:task`) has two buttons, plus one "Measure all versions again" button.
- Measure again: new job `rescore` (spot GPU, one at a time like data jobs). It loads each asked version, scores it on the golden set as it is now (digit reader: also the live set and the colours), and writes the score on the record. It changes no choice and trains nothing. A finder with fewer kinds than the golden set holds is left as it was. The trial reader (`plate_ocr`) is not offered.
- Choose: `POST /api/models/{id}/choose`, a person's choice with no gate (`promoted_by` person). The page asks first and warns when the golden sets differ. Refused while a run or a measure of the same model is going. The old chosen version stays in the table as Replaced and can be put back.
- Not verified: a real `rescore` run on a GPU (fakes only), the buttons on live data. Cost of one measure of all versions is a few minutes of a spot GPU, under USD 1.

## 15 Dec: local digit reader work (nothing shipped)

- Release 1.4.0 already exists (14 Dec) and all four gates run it, with digit reader v7 (`plate_digits-dd106a672c`), plate `plate-ea6a449a39`, front `truck_front-8f7ca86585`. Earlier notes saying the gates ran v2 were wrong.
- Local training on the Apple GPU works: `PYTORCH_ENABLE_MPS_FALLBACK=1`, device `mps`, 10 epochs in about 90 s (CPU is too slow). The real job can be run with `anpr-ml enqueue` then `run-job` using `.creds/gcp.json`.
- Local fine-tunes from v7 (seeds 0 to 2, 10 to 30 epochs): val 94 to 96 of 108 (v7 93), golden 187 to 194 of 218 (v7 189, v6 192). Noise level. The real job `local-digits-1457` made candidate `plate_digits-bac746fd58` (v8): golden 85.3% against 86.7% for v7, live 60/60 for both. Gate said no (gain -0.014). It is a candidate only, not chosen.
- Errors of v7 on golden (29 plates): many are sharp, large plates (51376 read 51766, 6655 as 6855, 5543 as 9543), so resolution is not the only cause. Plate 1575 is in the golden set about six times. A few golden texts look wrong or unreadable. Colour grouping by the picture is rough.
- Conclusion: more training on the same data does not help. The lever is more typed green and white plates (step 2) and a golden set rechecked by a second person. No 1.5.0 drafted: it would hold the same reader.
- Not verified: a real GPU `rescore` run, `by_group` on records is stale until measured again.

## 15 Dec (later): public Omani plates tried, no gain

- Source: `DRAGON20-3/Plate_Reading` (IEEE Access 2025), 782 plate crops with 3 to 5 digits, mostly yellow plates, no licence stated. Added to digit reader training only, local on the Apple GPU, same start (v7), 10 epochs, seeds 0 to 2, with and without. Never in val, live or golden.
- Mean without / with: val 95.0 / 96.7 of 108, live 59.0 / 59.7 of 60, golden 192.0 / 191.0 of 218. Val up, golden down: noise. Dropped. Nothing was asked of the authors; the data was not committed or sent anywhere.
- Next idea if more data is wanted: synthetic white and green plates in the gate style (needs the plate fonts). Not started.

- 16 Dec, rare plate trial (local, Apple GPU, nothing released): public sets found were unusable (UAE Kaggle set is drawn plates without text, licence unknown; Roboflow needs a login and has boxes only; HF UAE sets are CC BY-NC-ND). Synthetic green, white-and-green, UAE and yellow plates (1,200 drawn and degraded, training only) tested with 3-fold cross-validation by plate text, 2 seeds, 10 epochs from the v7 digit reader. Result is within noise: rare real plates 61/72 both ways (held-out 12 plates: 50/72 base, 53/72 synthetic), golden 87.5% to 88.6%, val 87.7% to 86.7%, live 99.7% to 99.4%. Only 48 real rare plates are typed, so the test cannot separate a real gain. Script: `loc/rare_cv.py`, `loc/synth.py` (outside the repo).

- 16 Dec, search for more rare plates (local only, nothing sent or committed). Pictures held in the hub (4,844 records): the 2,218 without a plate crop were run through the chosen plate finder. Result: about 26 green or white-and-green crops, of which most were typed already (as other photos of golden plates, so excluded from training on purpose) or marked "cannot be read" by a person (528 of the reviewed pictures). Almost no new readable rare plate. 459 typed pictures sit outside the training set only because their plate number is a golden plate; they must stay out. The 13 "yellow plates" of the recount were kerb stones, see L85. `tmsvideo/images` holds 5,288 files = the 2,644 pairs already in the hub. `tmsvideo/recordings`: 15,705 videos, 2.6 TB. Pilot on 4 videos (1,559 seconds): 1 truck passed, 10 plate frames, 300 kerb false hits at wb2. Doc 12 says only 495 detections fall in the whole footage window, so the video holds about 500 trucks and the hub has most of them. Full scan not worth the cost (a GPU VM for about a day for perhaps 10 rare passes). Scripts: `loc/dig.py`, `loc/vidscan.py`.

## 16 Dec: rare plates found by the hub itself

- The hub names the plate colour (red, green, green with white body, white, other) when a gate picture arrives (`apps/hub/src/anpr_hub/plate_kind.py`, same colour test as the recount). A green, strip or white plate the backend did not confirm gets the look reason "Rare plate colour" and comes first in the checking list. Nothing is run by hand; the owner's people type them in the normal list and the reviewed pictures train as usual.
- History: `POST /api/edge/plate-kinds` names the colour of the last 14 days of captures, 150 per call, newest first; call until `left` is 0 (once after the deploy).
- NOT verified: the colour test on live gate pictures (checked on 600 held plate crops by eye; the numbers are a heuristic), how many rare plates per day it flags (expected about 10 a day over four gates), kerb stones at wb2-right (the gate's plate box can sit on a kerb; the yellow test sends most to "other").
- 16 Dec live: deployed, history pass named all 299 gate captures with a plate box from the last 14 days. 2 came out green (same truck, 23981, backend matched only the first 3 digits) and show as "Rare plate colour" in the checking list. 2 of 299 is about 0.7%, as the recount said. The other kinds were not seen in these 299, so the strip and white tests are still only checked on held crops.
- 16 Dec: colour test checked by eye on all 4,897 hub pictures (doc 40). Green and green-strip hold up; "white" was half kerb stones in grey night pictures and washed-out red plates. Fixed (grey picture gives "other", yellow band not a strip); label now "Unusual plate colour". Fixed test not rerun on live gate pictures (only the 299 of the history pass, which had 2 green and no white).

## 16 Dec: speed of the Check list and the capture list

- Cause (measured on the live hub): every page read all gate captures of 7 days (about 1,850) and all picture records (about 5,100) from Firestore and filtered in Python, signed each picture link with a call to Google, and ran on 1 CPU. Check list 17 to 23 s, capture list 13 s.
- Changes: (1) picture links of captures and cameras use the 15-minute link cache; (2) picture records and the last 9 days of captures are kept in memory and refreshed by asking only for records changed since the last read (`_updated` stamp written on every save, read back out); a full read every 30 minutes; the hub reads both once at start-up; (3) NOT done as asked: Firestore cannot return just the rows of a page, because counts, twin captures, audit units and the look reasons need every capture of the window. The in-memory copy gives the same answers (checked: same total, counts and first 50 ids as the live hub); (4) deploy settings 2 CPU, concurrency 8, 1 minimum instance.
- Local result (Mac, real data): Check list 0.04 s inside the 10 s, 0.24 s when the copy refreshes, first call after start-up about 3 s (link signing).
- Cost: a minimum instance with 2 CPU and 1 GB is billed all month; estimate USD 15 to 25 a month (not verified, check the bill). 
- NOT verified: the numbers on the live hub after deploy, concurrency 8 under real load, a second instance (each instance has its own copy, up to 10 s apart), records saved by old ML job code (no stamp) show up within 30 minutes, not 10 s.

- 16 Dec, after the deploy of f095d18 the hub hung (gRPC fork crash, cause was the start-up read thread). The thread is removed (L89). The start-up read is gone, so the first page after a deploy takes about 3 to 5 s once.

## 16 Dec: pictures cached by the browser
- Pictures were never sent through the hub (it only hands out signed bucket links). The real gap was that links changed on every call and files had no cache header (L90).
- Done: capture picture links are the same all day (signed from midnight UTC, valid 1 to 2 days, was 30 minutes); the hub sets the cache header when a picture is confirmed; `tools/set_picture_cache.py --apply` set it on the existing pictures under `gs://anpr-hub-lh-jss/images/`.
- Security note: a capture picture link now works for 1 to 2 days instead of 30 minutes. Anyone holding the link can open that one picture.
- Uses a private function of google-cloud-storage (`_signing.generate_signed_url_v4`, `_request_timestamp`), pinned by `uv.lock`; the signing tests run the real library so an upgrade that breaks it fails CI.
- NOT verified until the deploy: that the live hub returns the day-stable link, that a browser really keeps the picture (check Network tab: second load shows "disk cache" or "memory cache"), and that confirming a new picture sets the header.
- 16 Dec, deploy of 0332ed2 broke picture links (`iamcredentials.none`, L91). Fixed by `universe_domain="googleapis.com"`; tried against the real IAM service before the push (same link twice, 200, cache header).
- 16 Dec 15:10 UTC, after `e221e90`: events list 0.6 s then 0.14 s, check list 2.7 s then 0.29 s; the same picture link came back on two calls (signed 00:00 UTC, 172800 s); the bucket answers it with `cache-control: private, max-age=86400`; no warnings or 429s on revision 00277. Pictures confirmed at 15:04 (after the bulk run) carry the header, so the hub sets it on new ones. All four gates report 1.13.0. Still NOT verified: that a browser shows memory/disk cache on the second load (needs a look in the Network tab); capture loss during the two outages was not counted.

## 16 Dec: backend record sent to the weighbridge controller (edge 1.14.0)
- Request from the controller side: `POST /api/v1/vehicles` also carries optional `backendId` (`data.id`) and `backendVehicleNumber` (`data.vehicle_no`) of the backend record the gate matched, so the controller can compare it with the kiosk's. Built in `apps/edge` (`BackendRecord`, `handover.py`), doc 36. Tests use fakes; both fields appear together or not at all and every retry sends the same values.
- NOT verified: a real controller call; a live backend answer's `data.id` / `data.vehicle_no` shape (taken from the request); the Jetson.
- 16 Dec 17:10 UTC: edge 1.14.0 published, marked stable, running on all four gates (done, queue 0, cameras ok). Hub revision 00279 has no warnings or 429s; the one 404 on a hand-over report was a pass not yet on the hub, retried to 200 11 s later. One events call took 5.1 s, then 0.2 s. `gate-wb1-left` handed over 1871 (accepted) on 1.14.0, but whether the new fields were in that request is NOT verified (no controller-side log seen). Still NOT verified: the real controller reading `backendId` / `backendVehicleNumber`, and the live backend `data` shape.

## 18 Dec: partial backend matches go to the controller too (edge 1.15.0)
- Owner request: the controller gets what the backend returns, nothing held. The gate now hands over on any found vehicle record (3 or 4 digit matches too), sending the camera plate and the record fields. Early hand-over still waits for an exact match; a partial one goes when the pass closes. Rule and risk (D19) in doc 36.
- Training: a partial match is not a training example and not "Passed by backend". It shows in Needs a look as "Backend matched only part" (`backend_partial`). A person fixes the plate, then it can train.
- Not verified: the real controller with partial matches; how many live passes are partial (count from Needs a look after the hub update). Safety risk accepted by the owner: a 3 digit match can open for a different vehicle.

## 18 Dec: unconfirmed reads go to the controller (edge 1.16.0)
- Owner request: the controller's daily report should show trucks the backend did not find as their own group, not as "Missed". The gate now posts `POST /api/v1/unconfirmed` (`not_found` or `error`) for a read the backend did not confirm. Controller 0.22.0 has the endpoint. Doc 36.
- Not verified: against the real controller; how many reads there are per day. Publish the edge only after controller 0.22.0 is on the hosts (older ones answer 404, ignored).
- 18 Dec 10:20 UTC: edge 1.15.0 published, marked stable, running on all four gates (done, queue 0, cameras ok). Hub update live: 29 recent passes already list under "Backend matched only part". Hub logs: only the normal 404 on a hand-over report for a pass not yet on the hub. Not verified: a live partial match reaching the real controller. Edge 1.16.0 (unconfirmed reads) is in `main` but not tagged or published.
