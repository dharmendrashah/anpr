# 14. Docker and deployment

> **Scope status (see document 00):** Docker applies to the apps that exist now: the edge service, the evaluation tool, the trainer, the two mocks and the footage job. `web`, `api`, Postgres and MinIO are parked.

Every app in the monorepo, and every supporting service, runs in a container. This document describes the images, the Compose files, the volumes, the secrets and the build pipeline. It is documentation only: the Dockerfiles and Compose files are written in phase 0 of the roadmap (document 10), after these documents are approved.

## Principles

1. **One image per app,** built from that app's own `Dockerfile` in `apps/<app>/`, with a `.dockerignore` next to it.
2. **Code is in the image. Data is not.** Model weights, datasets, footage, databases, logs and configuration live in volumes or object storage, never in an image (this is what lets models update without a software release, document 06).
3. **No secret in any image or in version control.** Secrets arrive at run time as environment variables or mounted secret files. The `.creds/` folder is never copied into a build context.
4. **Non-root, minimal, pinned.** Containers run as a non-root user, base images are pinned by version and digest, and dependencies come from lock files (pnpm and uv).
5. **Reproducible.** The same commit builds the same image. Images are tagged with the git commit and a release version.
6. **Healthy or restarted.** Every long-running service has a health check, a restart policy, and log rotation.
7. **The same Compose layout everywhere,** with small override files for development, central production, the edge and the bench.

## Image inventory

| Image | App or service | Platform | Base | Notes |
|---|---|---|---|---|
| `web` | `apps/web` (React) | amd64 and arm64 | Build on Node, serve with nginx | Multi-stage. Static files only; runtime settings are loaded from a small config file at start so one image works in every environment. |
| `api` | `apps/api` (Node, TypeScript) | amd64 and arm64 | Node LTS slim | Multi-stage with pruned production dependencies. A separate one-shot command runs database migrations. |
| `central-worker` | `apps/central-worker` (Python) | amd64 | Python slim, with a CUDA variant for teacher and replay jobs | Jobs come from the Postgres queue. |
| `trainer` | `apps/trainer` (Python) | amd64 with NVIDIA GPU | A CUDA and PyTorch image | Needs the NVIDIA container toolkit on the host. Reads datasets and writes model artifacts through volumes and object storage. |
| `edge-runtime` | `apps/edge-runtime` (Python) | **arm64, Jetson** | NVIDIA L4T JetPack image (see the JetPack note below) | Details below. The same image runs on the bench device. |
| `hardware-controller` | The existing controller, adapted for gates (separate project) | **arm64, Jetson** | Plain Python slim, no CUDA | A separate container next to the edge runtime at every gate (decision D22). It needs the audio device and network access to the ADAM module and LED signs, and runs with detection switched off. |
| `postgres` | Database | amd64 | Official image, pinned | Data in a named volume, with scheduled backups. |
| `minio` | Object store | amd64 | Official image, pinned | Data in a named volume or on the data disk. |
| `proxy` | TLS and routing | amd64 | nginx or Caddy | Routes `web` and `api`. |
| `mock-backend` | Test double for `vehicle-details` | any | Small Node or Python image | Development and CI only. Reproduces the real contract, including the match types, 404, and **the first answer returned for a repeated `id`**. |
| `mock-controller` | Test double for the hardware controller | any | Small Python image | Development and CI only. Always answers 200 and can simulate soft refusals. |
| `footage-sync` | One-off job that copies footage from the bucket | amd64 | A cloud storage command-line tool image | Run on demand with the footage profile (document 12). Mounts read-only credentials at run time. |

## The edge image in detail

It builds on what `anpr-detections` already does, with these requirements:

- **Base:** see the JetPack note below.
- **Python 3.10** (the version on JetPack 6).
- **Packages:** a virtual environment that can see the system OpenCV (the JetPack build with GStreamer), the NVIDIA PyTorch wheel for Jetson, and NumPy below version 2 so it stays compatible with that OpenCV. Installing the generic `opencv-python` wheel is forbidden because it replaces the GStreamer build.
- **Hardware decode:** GStreamer plugins and tools, with FFmpeg as a fallback.
- **No models inside.** Weights and TensorRT engines come from the models volume, placed by the updater. A first-boot model may be copied in by the provisioning script, not baked into the image.
- **No build or training on the device.** TensorRT engines are built on the bench device and shipped.
- **Runtime:** NVIDIA runtime, a non-root user, membership of the `video` group for the GPU device nodes, and a read-only root file system with writable volumes only for data, models and logs.
- **Volumes:** the models volume (read-only to the pipeline, written by the updater), the data volume (local database, queue and crops), the logs volume, and the configuration file (read-only).
- **Memory:** a memory limit that matches the target budget (the existing plan proposes at most about 3 GB for the service on an 8 GB device, with no swap in steady state). The limit is set after the benchmark spike. The hardware controller container shares the same 8 GB, so its own limit is set too, and the **combined** use of both containers must stay inside the budget (the existing full app, with its own detection, was recorded at 81% memory with swap in use, which is exactly what the split avoids).
- **Health check:** the existing `doctor` command (config, database, disk, queue, cameras, models, device).
- **Logs:** JSON file driver with rotation (10 MB by five files, as the existing Compose file does).
- **Network:** a normal bridge network is enough: the container only makes outgoing connections (RTSP, backend, hardware controller, central API).

### JetPack note: the devices run Jetson Linux R36.5.2

`cat /etc/nv_tegra_release` on a gate device reports **R36, revision 5.2** (L4T 36.5.2, built July 2026), a JetPack 6.2 release. What I found:

- NVIDIA states that the 6.2.2 release (L4T 36.5) carries the **same libraries as 6.2.1**: CUDA 12.6, TensorRT 10.3, cuDNN 9.3. Python stays at 3.10.
- NVIDIA has **not published an `l4t-jetpack` image for r36.5**. The newest tag is `r36.4.0`. Developers report that the `r36.4.0` image runs on 36.5 hosts, and it is the base the existing Dockerfile already uses. The GPU libraries inside the container come from the host through the NVIDIA runtime.
- Sources also warn that a container for an older release can show library mismatches on a newer host. So the image is **not assumed to work: the benchmark spike tests it** on a real device (CUDA, TensorRT, GStreamer hardware decode, PyTorch).
- The existing PyTorch wheel in the Dockerfile is the JetPack 6.1 build (CUDA 12.6), the same CUDA series as 6.2. It must be checked in the same test.
- **TensorRT engines are built on the bench device, which must run the same L4T release and TensorRT version as the gates**, because an engine only runs on the version that built it. All 11 gates and the bench device should be kept on R36.5.2 (or updated together).
- The device software version is recorded by the health reporter, and the updater refuses an engine built for a different version.

### Things a container cannot do for the device

These stay in a short **provisioning script run on the host** (and are documented, not hidden in the image):

- Set the power mode and lock the clocks (the existing plan uses the 15 W mode; this must be revisited after the heat and latency tests).
- Check time synchronisation (NTP). The audit trail needs a trusted clock.
- Create the data and log directories with the right owner, and install the Docker NVIDIA runtime.

## Compose files

The Compose files live in `infra/compose/`.

| File | Used for | Contains |
|---|---|---|
| `compose.dev.yml` | Developer machine (CPU only, any architecture) | Everything central, plus the two mocks, with a small CPU-only edge for tests. No GPU. |
| `compose.central.yml` | The NVIDIA server | `proxy`, `web`, `api`, `api-migrate` (one-shot), `central-worker`, `postgres`, `minio`, and `trainer` under a GPU profile |
| `compose.edge.yml` | One gate (11 copies of the same file with a different configuration) | `edge-runtime` and `hardware-controller`, on one internal network. The edge hands plates to the controller by its service name. Each has its own memory limit. |
| `compose.bench.yml` | The bench Orin Nano | `edge-runtime` with the engine-building and replay commands, never connected to a barrier |
| Profiles | Optional parts | `gpu` (trainer and the CUDA worker), `data` (`footage-sync`), `dev` (the two mocks), `maintenance` (pruning and backups) |

Behaviour common to all of them:

- Services start in dependency order using health checks (for example the API waits for the database and runs migrations first).
- Restart policy `unless-stopped`.
- Two internal networks on the central server: one for the public-facing services and one for the data services, so the database and the object store are not reachable from outside.
- Only the proxy publishes ports.
- Named volumes for `postgres`, `minio`, datasets, and model artifacts, plus a documented backup of the first two (risk R14).

## Secrets and configuration

| Kind | How it reaches a container |
|---|---|
| Backend bearer token, hardware controller token, database password, object store keys, signing keys | Docker secrets or environment variables from a file that is not in version control, one set per environment |
| Camera addresses and credentials | The per-gate configuration file (mounted read-only), never the image |
| The backend `wb` value, backend address and token | The device's own configuration, **entered by hand and saved on the device** (the token as a secret, file mode 0600) |
| ADAM, LED sign and audio settings for the controller | The controller's per-gate configuration file |
| Cloud service account key for the footage job | Mounted at run time for the one-off job only, read-only, with a dedicated read-only account |
| Non-secret settings (thresholds, timeouts, gate ids, URLs) | Configuration files validated at start with the strict schemas from document 03; an invalid file stops the container with a clear message |

Staging and production never share a token.

## Build, registry and release

- **Registry:** the existing Bitbucket container registry used by `anpr-detections` stays the target for now.
- **Pipeline:** every image is built in CI on every change to its app, with the Compose stack and the mocks used for smoke tests.
- **Multi-architecture:** central images are built for amd64 (and arm64 for Mac development). The edge image is built for **arm64**.
- **Building the arm64 edge image:** the existing pipeline builds it with QEMU on an x86 runner, and its own notes record the risks: the build is slow, the 120-minute step limit, a registry upload timeout for very large layers (the PyTorch wheel layer), and a large base image. If that proves too slow, build natively on an arm64 machine (the bench Orin Nano can act as a runner). Layer order keeps the heavy, rarely changing layers first and the code last, so a code change never reruns an emulated step.
- **Tags:** each image gets the git commit and, for a software release, a version number. `latest` is never used by a deployed Compose file; each deployment names an exact tag.
- **Supply chain:** pinned base images, lock files, a vulnerability scan and a bill of materials produced in CI.
- **Software release versus model release:** a new image is a **software release** and goes through the normal pipeline. A new model is **not** an image; it is a registry entry pulled by the updater (document 06).

### Updating and rolling back a software release

- **Central:** pull the new tags, run the migrations, restart the services; roll back by redeploying the previous tags (migrations must be backward compatible for one release).
- **Edge:** a gate is updated one at a time, starting with the bench device and then one live gate, using the same canary approach as for models. The previous image stays on the device so a rollback is a single command.

## Running during development (Mac)

- The whole central stack runs on the Mac, on arm64, with no GPU.
- The edge code has a CPU mode with mock capture, mock detector and mock OCR, as the existing service already does for its tests, so the contract, the decision logic and the verification client can be tested without a Jetson or a camera.
- The two mocks stand in for the backend and the hardware controller so the full gate flow (read, verify, hand over, 200) runs locally.

## Testing the containers

- Each image builds in CI and starts with its health check passing.
- Smoke tests run the central stack with the mocks and check the main paths: login, event upload, review action, training request, model promotion.
- The edge image runs a start-up check (the existing `device` and `doctor` commands) on the bench device in CI-like conditions before any release.

## Status of the existing projects

| Project | Docker today | What this plan does |
|---|---|---|
| `anpr-detections` | Dockerfile and Compose file for the Jetson, plus a pipeline that builds the arm64 image | Becomes `apps/edge-runtime`. Keep the structure; fix the unbuffered-output typo; move the models out of the image; add the updater, the verification client and the strict typing. |
| `anpr` (hardware controller) | Not containerised; runs under systemd | **Containerised for the gates** (decision D22): a small arm64 Python image with the audio device and network access, detection off, plus the gate-mode and pre-verified hand-over changes in document 13. The weighbridges can keep running it under systemd until they are moved. |
| `backend` | Has a Dockerfile and Compose file | Unchanged by this plan. Any change to `vehicle-details` is a request to that project. |
| Everything new (`web`, `api`, `central-worker`, `trainer`, mocks, footage job) | Not yet written | Each gets a Dockerfile and a `.dockerignore` in phase 0, built to the rules above. |
